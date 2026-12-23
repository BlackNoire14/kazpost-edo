"""Уведомления пользователям и контроль сроков исполнения."""
import time

import click
from flask import (Blueprint, abort, current_app, g, redirect, render_template, request,
                   url_for)

from .auth import login_required
from .db import execute, get_db, query_all, query_one, query_value
from .security import is_safe_url

bp = Blueprint("notifications", __name__)

_last_check = {"ts": 0.0}


def notify(user_id, kind, document_id=None, message=None, commit=True):
    """Создаёт уведомление. kind: new_task, comment, due_soon, overdue, approved, returned, rejected, info."""
    if user_id is None:
        return None
    return execute(
        "INSERT INTO notifications (user_id, kind, document_id, message) VALUES (?, ?, ?, ?)",
        (user_id, kind, document_id, (message or "")[:300] or None), commit=commit)


def unread_count(user_id):
    return query_value("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                       (user_id,), 0)


def check_deadlines():
    """Напоминает согласующим о сроке: «скоро срок» и «срок истёк». Повторно не присылает.

    Возвращает число созданных уведомлений.
    """
    soon = current_app.config["DUE_SOON_DAYS"]
    created = 0
    rules = (
        ("overdue", "s.due_date < date('now','localtime')"),
        ("due_soon", "s.due_date >= date('now','localtime')"
                     " AND s.due_date <= date('now','localtime', :soon)"),
    )
    for kind, cond in rules:
        rows = query_all(
            "SELECT s.approver_id, s.document_id, s.due_date FROM approval_steps s"
            " WHERE s.status = 'pending' AND s.due_date IS NOT NULL AND " + cond +
            " AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.user_id = s.approver_id"
            "   AND n.document_id = s.document_id AND n.kind = :kind"
            "   AND n.created_at >= s.assigned_at)",
            {"soon": f"+{soon} day", "kind": kind})
        for r in rows:
            notify(r["approver_id"], kind, r["document_id"], r["due_date"], commit=False)
            created += 1
    get_db().commit()
    return created


@bp.before_app_request
def periodic_deadline_check():
    """Проверка сроков не чаще одного раза в N секунд (без отдельного планировщика)."""
    interval = current_app.config.get("DEADLINE_CHECK_SECONDS", 300)
    if g.get("user") is None or request.endpoint == "static":
        return
    now = time.time()
    if now - _last_check["ts"] >= interval:
        _last_check["ts"] = now
        check_deadlines()


@bp.app_context_processor
def inject_unread():
    if not g.get("user"):
        return {}
    return {"unread_notifications": unread_count(g.user["id"])}


@bp.route("/notifications")
@login_required
def index():
    only_unread = request.args.get("unread") == "1"
    sql = ("SELECT n.*, d.title AS doc_title, d.reg_number FROM notifications n"
           " LEFT JOIN documents d ON d.id = n.document_id WHERE n.user_id = ?")
    if only_unread:
        sql += " AND n.is_read = 0"
    items = query_all(sql + " ORDER BY n.id DESC LIMIT 200", (g.user["id"],))
    return render_template("notifications.html", items=items, only_unread=only_unread)


@bp.route("/notifications/<int:nid>/open", methods=("POST",))
@login_required
def open_one(nid):
    n = query_one("SELECT * FROM notifications WHERE id = ? AND user_id = ?", (nid, g.user["id"]))
    if n is None:
        abort(404)
    execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (nid,))
    if n["document_id"]:
        return redirect(url_for("documents.view", doc_id=n["document_id"]))
    return redirect(url_for("notifications.index"))


@bp.route("/notifications/read-all", methods=("POST",))
@login_required
def read_all():
    execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (g.user["id"],))
    target = request.form.get("next")
    return redirect(target if is_safe_url(target) else url_for("notifications.index"))


@click.command("check-deadlines")
def check_deadlines_command():
    """flask --app run check-deadlines — разослать напоминания о сроках (для планировщика)."""
    click.echo(f"Создано уведомлений: {check_deadlines()}")


def init_app(app):
    app.cli.add_command(check_deadlines_command)
