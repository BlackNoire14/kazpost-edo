"""Главная страница, личный кабинет и переключение языка."""
from datetime import date, datetime, timedelta

from flask import Blueprint, current_app, g, redirect, request, session, url_for, render_template

from .auth import login_required
from .db import execute, query_all, query_value
from .security import is_safe_url

bp = Blueprint("main", __name__)


@bp.app_context_processor
def inject_nav_counts():
    if not g.get("user"):
        return {}
    c = dashboard_counters(g.user["id"])
    rework = query_value("SELECT COUNT(*) FROM documents WHERE author_id = ? AND status = 'returned'",
                         (g.user["id"],), 0)
    return {"nav_counts": {"incoming": c["incoming"], "drafts": c["drafts"], "outgoing": 0,
                           "tasks": c["incoming"] + rework}}


@bp.route("/")
def index():
    return redirect(url_for("main.dashboard") if g.user else url_for("auth.login"))


@bp.route("/lang/<code>")
def set_lang(code):
    if code in current_app.config["LANGUAGES"]:
        session["lang"] = code
        if g.user:
            execute("UPDATE users SET lang = ? WHERE id = ?", (code, g.user["id"]))
    target = request.args.get("next")
    return redirect(target if is_safe_url(target) else url_for("main.index"))


def dashboard_counters(user_id):
    """Цифры для карточек личного кабинета."""
    soon = current_app.config["DUE_SOON_DAYS"]
    return {
        "incoming": query_value(
            "SELECT COUNT(*) FROM approval_steps WHERE approver_id = ? AND status = 'pending'",
            (user_id,), 0),
        "outgoing": query_value(
            "SELECT COUNT(*) FROM documents WHERE author_id = ? AND status NOT IN ('draft')",
            (user_id,), 0),
        "drafts": query_value(
            "SELECT COUNT(*) FROM documents WHERE author_id = ? AND status IN ('draft', 'returned')",
            (user_id,), 0),
        "tasks": query_value(
            "SELECT COUNT(*) FROM approval_steps WHERE approver_id = ? AND status = 'pending'"
            " AND due_date IS NOT NULL AND due_date <= date('now', 'localtime', ?)",
            (user_id, f"+{soon} day"), 0),
        "notifications": query_value(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
            (user_id,), 0),
    }


@bp.route("/dashboard")
@login_required
def dashboard():
    uid = g.user["id"]
    recent = query_all(
        "SELECT d.*, u.full_name AS author_name FROM documents d"
        " JOIN users u ON u.id = d.author_id"
        " WHERE d.author_id = ?"
        "    OR d.id IN (SELECT document_id FROM approval_steps WHERE approver_id = ?)"
        " ORDER BY d.updated_at DESC LIMIT 8",
        (uid, uid))
    # Блок «Требует вашего внимания»: документы на решение и возвращённые на доработку
    to_approve = query_all(
        "SELECT s.due_date AS step_due, d.id, d.title, d.reg_number, d.doc_type, u.full_name AS author_name"
        " FROM approval_steps s JOIN documents d ON d.id = s.document_id"
        " JOIN users u ON u.id = d.author_id"
        " WHERE s.approver_id = ? AND s.status = 'pending'"
        " ORDER BY s.due_date IS NULL, s.due_date LIMIT 6", (uid,))
    to_rework = query_all(
        "SELECT d.id, d.title, d.reg_number, d.doc_type, d.due_date,"
        " (SELECT comment FROM approval_steps WHERE document_id = d.id AND status = 'returned'"
        "   ORDER BY decided_at DESC LIMIT 1) AS return_comment"
        " FROM documents d WHERE d.author_id = ? AND d.status = 'returned'"
        " ORDER BY d.updated_at DESC LIMIT 6", (uid,))
    hour = datetime.now().hour
    greeting = "greet_morning" if 5 <= hour < 12 else ("greet_day" if hour < 18 else "greet_evening")
    return render_template("dashboard.html", counters=dashboard_counters(uid), recent=recent,
                           to_approve=to_approve, to_rework=to_rework, greeting=greeting,
                           today=date.today().isoformat(),
                           soon=(date.today() + timedelta(days=current_app.config["DUE_SOON_DAYS"])).isoformat())
