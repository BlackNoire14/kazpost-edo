"""Администрирование: пользователи и роли, подразделения, шаблоны, журнал действий."""
import json
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .audit import log_action
from .auth import roles_required
from .constants import DOC_TYPES, ROLES
from .db import execute, query_all, query_one, query_value
from .doc_service import PLACEHOLDER_RE, SYSTEM_FIELDS
from .i18n import t

bp = Blueprint("admin", __name__, url_prefix="/admin")

FIELD_TYPES = ("text", "textarea", "date", "number")


# ---------- Пользователи ----------

@bp.route("/users")
@roles_required("admin")
def users():
    q = (request.args.get("q") or "").strip()
    sql = ("SELECT u.*, d.name_kk AS dep_name_kk, d.name_ru AS dep_name_ru FROM users u"
           " LEFT JOIN departments d ON d.id = u.department_id")
    args = ()
    if q:
        sql += " WHERE ulower(u.full_name) LIKE ? OR ulower(u.username) LIKE ?"
        args = (f"%{q.lower()}%",) * 2
    return render_template("admin/users.html", users=query_all(sql + " ORDER BY u.full_name", args), q=q)


@bp.route("/users/<int:user_id>", methods=("GET", "POST"))
@roles_required("admin")
def user_edit(user_id):
    user = query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if user is None:
        abort(404)
    departments = query_all("SELECT * FROM departments ORDER BY id")

    if request.method == "POST":
        f = request.form
        full_name = (f.get("full_name") or "").strip()
        role = f.get("role")
        dep = f.get("department_id", type=int)
        active = 1 if f.get("is_active") else 0
        errors = []
        if not full_name or role not in ROLES:
            errors.append(t("err_required"))
        if user_id == g.user["id"] and (role != "admin" or not active):
            errors.append(t("err_self_lockout"))
        if (user["role"] == "admin" and (role != "admin" or not active)
                and query_value("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1") <= 1):
            errors.append(t("err_last_admin"))
        new_pw = f.get("new_password") or ""
        if new_pw and len(new_pw) < 6:
            errors.append(t("err_password_short"))
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/user_edit.html", user=user, departments=departments, roles=ROLES)

        execute("UPDATE users SET full_name = ?, email = ?, position = ?, department_id = ?, role = ?,"
                " is_active = ? WHERE id = ?",
                (full_name, (f.get("email") or "").strip() or None, (f.get("position") or "").strip() or None,
                 dep, role, active, user_id))
        changes = [k for k, v in (("role", role), ("department_id", dep), ("is_active", active))
                   if user[k] != v]
        if new_pw:
            execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_pw), user_id))
            changes.append("password")
        log_action("user_update", "user", user_id, ", ".join(changes) or None)
        flash(t("msg_saved"), "success")
        return redirect(url_for("admin.users"))

    return render_template("admin/user_edit.html", user=user, departments=departments, roles=ROLES)


# ---------- Подразделения ----------

@bp.route("/departments", methods=("GET", "POST"))
@roles_required("admin")
def departments():
    if request.method == "POST":
        f = request.form
        dep_id = f.get("id", type=int)
        code = (f.get("code") or "").strip().upper()
        name_kk, name_ru = (f.get("name_kk") or "").strip(), (f.get("name_ru") or "").strip()
        head = f.get("head_id", type=int)
        active = 1 if f.get("is_active") else 0
        if not (code and name_kk and name_ru) or not re.fullmatch(r"[A-Z0-9_-]{1,12}", code):
            flash(t("err_dep_fields"), "error")
        elif query_value("SELECT id FROM departments WHERE code = ? AND id <> ?", (code, dep_id or 0)):
            flash(t("err_code_taken"), "error")
        elif dep_id:
            execute("UPDATE departments SET code=?, name_kk=?, name_ru=?, head_id=?, is_active=? WHERE id=?",
                    (code, name_kk, name_ru, head, active, dep_id))
            log_action("department_update", "department", dep_id, code)
            flash(t("msg_saved"), "success")
        else:
            new_id = execute("INSERT INTO departments (code, name_kk, name_ru, head_id, is_active)"
                             " VALUES (?, ?, ?, ?, ?)", (code, name_kk, name_ru, head, 1))
            log_action("department_create", "department", new_id, code)
            flash(t("msg_created"), "success")
        return redirect(url_for("admin.departments"))

    deps = query_all(
        "SELECT d.*, u.full_name AS head_name,"
        " (SELECT COUNT(*) FROM users WHERE department_id = d.id) AS users_count,"
        " (SELECT COUNT(*) FROM documents WHERE department_id = d.id) AS docs_count"
        " FROM departments d LEFT JOIN users u ON u.id = d.head_id ORDER BY d.id")
    managers = query_all("SELECT id, full_name FROM users WHERE role IN ('manager','admin') AND is_active = 1"
                         " ORDER BY full_name")
    edit_id = request.args.get("edit", type=int)
    return render_template("admin/departments.html", deps=deps, managers=managers, edit_id=edit_id)


# ---------- Шаблоны ----------

def parse_fields(raw):
    """Проверяет описание полей шаблона (JSON). Возвращает (список, ошибка)."""
    try:
        fields = json.loads(raw or "[]")
    except ValueError as e:
        return None, f"JSON: {e}"
    if not isinstance(fields, list):
        return None, t("err_fields_list")
    names = set()
    for f in fields:
        if not isinstance(f, dict) or not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", str(f.get("name", ""))):
            return None, t("err_field_name")
        if f["name"] in names or f["name"] in SYSTEM_FIELDS:
            return None, t("err_field_dup", name=f["name"])
        names.add(f["name"])
        f.setdefault("type", "text")
        if f["type"] not in FIELD_TYPES:
            return None, t("err_field_type", name=f["name"])
        f.setdefault("label_kk", f["name"])
        f.setdefault("label_ru", f["name"])
        f["required"] = bool(f.get("required", False))
    return fields, None


@bp.route("/templates")
@roles_required("admin")
def templates():
    rows = query_all("SELECT t.*, (SELECT COUNT(*) FROM documents WHERE template_id = t.id) AS used"
                     " FROM doc_templates t ORDER BY t.doc_type, t.id")
    return render_template("admin/templates.html", rows=rows)


@bp.route("/templates/new", methods=("GET", "POST"), defaults={"tpl_id": None})
@bp.route("/templates/<int:tpl_id>", methods=("GET", "POST"))
@roles_required("admin")
def template_edit(tpl_id):
    tpl = query_one("SELECT * FROM doc_templates WHERE id = ?", (tpl_id,)) if tpl_id else None
    if tpl_id and tpl is None:
        abort(404)
    form = request.form if request.method == "POST" else None

    if request.method == "POST":
        code = (form.get("code") or "").strip()
        doc_type = form.get("doc_type")
        name_kk, name_ru = (form.get("name_kk") or "").strip(), (form.get("name_ru") or "").strip()
        body_kk, body_ru = form.get("body_kk") or "", form.get("body_ru") or ""
        fields, err = parse_fields(form.get("fields_json"))
        errors = [err] if err else []
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", code):
            errors.append(t("err_tpl_code"))
        elif query_value("SELECT id FROM doc_templates WHERE code = ? AND id <> ?", (code, tpl_id or 0)):
            errors.append(t("err_code_taken"))
        if doc_type not in DOC_TYPES or not name_kk or not name_ru or not body_ru.strip():
            errors.append(t("err_required"))
        if fields is not None:
            allowed = {f["name"] for f in fields} | set(SYSTEM_FIELDS)
            unknown = sorted({m for b in (body_kk, body_ru) for m in PLACEHOLDER_RE.findall(b)} - allowed)
            if unknown:
                errors.append(t("err_unknown_placeholders", names=", ".join(unknown)))
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/template_edit.html", tpl=tpl, form=form, doc_types=DOC_TYPES,
                                   system_fields=SYSTEM_FIELDS)

        values = (code, doc_type, name_kk, name_ru, json.dumps(fields, ensure_ascii=False, indent=1),
                  body_kk, body_ru, 1 if form.get("is_active") else 0)
        if tpl:
            execute("UPDATE doc_templates SET code=?, doc_type=?, name_kk=?, name_ru=?, fields_json=?,"
                    " body_kk=?, body_ru=?, is_active=?, updated_at=datetime('now','localtime') WHERE id=?",
                    values + (tpl_id,))
            log_action("template_update", "template", tpl_id, code)
        else:
            tpl_id = execute("INSERT INTO doc_templates (code, doc_type, name_kk, name_ru, fields_json,"
                             " body_kk, body_ru, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)
            log_action("template_create", "template", tpl_id, code)
        flash(t("msg_saved"), "success")
        return redirect(url_for("admin.templates"))

    return render_template("admin/template_edit.html", tpl=tpl, form=form, doc_types=DOC_TYPES,
                           system_fields=SYSTEM_FIELDS)


# ---------- Журнал действий ----------

AUDIT_PER_PAGE = 50


@bp.route("/audit")
@roles_required("admin", "manager")
def audit():
    """Администратор видит весь журнал, руководитель — действия сотрудников своего подразделения."""
    a = request.args
    conds, params = [], {}
    if g.user["role"] == "manager":
        conds.append("u.department_id = :mydep")
        params["mydep"] = g.user["department_id"]
    if a.get("user", type=int):
        conds.append("l.user_id = :user")
        params["user"] = a.get("user", type=int)
    if a.get("action"):
        conds.append("l.action = :action")
        params["action"] = a.get("action")
    for key, op in (("date_from", ">="), ("date_to", "<=")):
        if a.get(key):
            conds.append(f"date(l.created_at) {op} :{key}")
            params[key] = a.get(key)
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    page = max(a.get("page", 1, type=int), 1)
    base = " FROM audit_log l LEFT JOIN users u ON u.id = l.user_id" + where
    total = query_value("SELECT COUNT(*)" + base, params, 0)
    rows = query_all("SELECT l.*, u.full_name, u.username" + base +
                     f" ORDER BY l.id DESC LIMIT {AUDIT_PER_PAGE} OFFSET {(page - 1) * AUDIT_PER_PAGE}", params)
    user_sql = "SELECT id, full_name FROM users"
    user_args = ()
    if g.user["role"] == "manager":
        user_sql += " WHERE department_id = ?"
        user_args = (g.user["department_id"],)
    return render_template(
        "admin/audit.html", rows=rows, total=total, page=page, per_page=AUDIT_PER_PAGE,
        users=query_all(user_sql + " ORDER BY full_name", user_args),
        actions=[r["action"] for r in query_all("SELECT DISTINCT action FROM audit_log ORDER BY action")],
        f=a)
