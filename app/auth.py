"""Регистрация, вход, выход и проверка прав доступа."""
import functools
import re

from flask import (Blueprint, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .audit import log_action
from .db import execute, query_all, query_one
from .i18n import t
from .security import is_safe_url
from .seed import DEMO_PASSWORD

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.before_app_request
def load_logged_in_user():
    """Перед каждым запросом загружает текущего пользователя в g.user."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = query_one(
        "SELECT u.*, d.name_kk AS dep_name_kk, d.name_ru AS dep_name_ru"
        " FROM users u LEFT JOIN departments d ON d.id = u.department_id WHERE u.id = ?",
        (user_id,))
    if user is None or not user["is_active"]:
        session.pop("user_id", None)  # пользователь удалён или заблокирован
        return
    g.user = user


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            flash(t("msg_login_required"), "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        return view(**kwargs)
    return wrapped


def roles_required(*roles):
    """Пускает только пользователей с указанными ролями, иначе ошибка 403."""
    def decorator(view):
        @functools.wraps(view)
        @login_required
        def wrapped(**kwargs):
            if g.user["role"] not in roles:
                log_action("access_denied", details=request.path)
                abort(403)
            return view(**kwargs)
        return wrapped
    return decorator


@bp.route("/login", methods=("GET", "POST"))
def login():
    if g.user:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = query_one("SELECT * FROM users WHERE username = ?", (username,))

        if user is None or not check_password_hash(user["password_hash"], password):
            log_action("login_failed", details=username[:64])
            flash(t("err_credentials"), "error")
        elif not user["is_active"]:
            log_action("login_blocked", "user", user["id"], user_id=user["id"])
            flash(t("err_disabled"), "error")
        else:
            lang = session.get("lang")
            session.clear()                # новая сессия после входа
            session.permanent = True
            session["user_id"] = user["id"]
            session["lang"] = lang or user["lang"]
            execute("UPDATE users SET last_login_at = datetime('now','localtime') WHERE id = ?",
                    (user["id"],))
            log_action("login", "user", user["id"], user_id=user["id"])
            g.user = user
            flash(t("msg_login_ok", name=user["full_name"]), "success")
            target = request.args.get("next")
            return redirect(target if is_safe_url(target) else url_for("main.dashboard"))

    return render_template("auth/login.html", demo_password=DEMO_PASSWORD,
                           demo_users=query_all(
                               "SELECT username, full_name, role FROM users"
                               " WHERE is_active = 1 ORDER BY id LIMIT 7"))


@bp.route("/logout", methods=("POST",))
def logout():
    if g.user:
        log_action("logout", "user", g.user["id"])
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    flash(t("msg_logout"), "info")
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=("GET", "POST"))
def register():
    if g.user:
        return redirect(url_for("main.dashboard"))

    departments = query_all("SELECT * FROM departments WHERE is_active = 1 ORDER BY id")
    form = request.form

    if request.method == "POST":
        username = form.get("username", "").strip()
        full_name = form.get("full_name", "").strip()
        email = form.get("email", "").strip()
        position = form.get("position", "").strip()
        department_id = form.get("department_id", type=int)
        password = form.get("password", "")
        password2 = form.get("password2", "")

        errors = []
        if not (username and full_name and password and department_id):
            errors.append(t("err_required"))
        if username and not USERNAME_RE.match(username):
            errors.append(t("err_username_format"))
        if email and not EMAIL_RE.match(email):
            errors.append(t("err_email"))
        if password and len(password) < 6:
            errors.append(t("err_password_short"))
        if password != password2:
            errors.append(t("err_password_mismatch"))
        if department_id and not any(d["id"] == department_id for d in departments):
            errors.append(t("err_required"))
        if username and query_one("SELECT id FROM users WHERE username = ?", (username,)):
            errors.append(t("err_username_taken"))

        if errors:
            for e in dict.fromkeys(errors):  # без повторов
                flash(e, "error")
        else:
            user_id = execute(
                "INSERT INTO users (username, password_hash, full_name, email, position,"
                " department_id, role, lang) VALUES (?, ?, ?, ?, ?, ?, 'employee', ?)",
                (username, generate_password_hash(password), full_name, email or None,
                 position or None, department_id, session.get("lang", "kk")))
            log_action("register", "user", user_id, user_id=user_id)
            flash(t("msg_registered"), "success")
            return redirect(url_for("auth.login"))

    return render_template("auth/register.html", departments=departments, form=form)
