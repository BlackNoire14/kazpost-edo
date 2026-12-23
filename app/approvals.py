"""Маршрут согласования: отправка, решения, отзыв, комментарии, задачи.

Согласование последовательное: шаги идут по порядку. Активен всегда один шаг (status='pending'),
остальные ждут очереди ('waiting'). Решение «Вернуть» или «Отклонить» останавливает маршрут.
"""
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import doc_service as ds
from .audit import log_action
from .auth import login_required
from .db import execute, get_db, query_all, query_one, query_value
from .documents import get_document_or_404
from .i18n import t
from .notifications import notify

bp = Blueprint("approvals", __name__)

MAX_STEPS = 5
DEFAULT_STEP_DAYS = 3


def current_step(doc_id):
    """Активный шаг документа или None."""
    return query_one("SELECT * FROM approval_steps WHERE document_id = ? AND status = 'pending'"
                     " ORDER BY round DESC, step_order LIMIT 1", (doc_id,))


def can_send(user, doc):
    return ds.can_edit(user, doc)


def can_withdraw(user, doc):
    return user is not None and doc["author_id"] == user["id"] and doc["status"] == "on_approval"


def possible_approvers(exclude_id):
    """Согласующими могут быть руководители и администраторы (кроме самого автора)."""
    return query_all(
        "SELECT u.id, u.full_name, u.position, u.role, d.name_kk AS dep_name_kk, d.name_ru AS dep_name_ru"
        " FROM users u LEFT JOIN departments d ON d.id = u.department_id"
        " WHERE u.is_active = 1 AND u.role IN ('manager', 'admin') AND u.id <> ?"
        " ORDER BY CASE u.role WHEN 'manager' THEN 0 ELSE 1 END, u.full_name", (exclude_id,))


def suggested_route(doc):
    """Предлагаемый маршрут: руководитель подразделения автора."""
    head = query_value("SELECT head_id FROM departments WHERE id = ?", (doc["department_id"],))
    return [head] if head and head != doc["author_id"] else []


# ---------- Отправка ----------

@bp.route("/documents/<int:doc_id>/send", methods=("GET", "POST"))
@login_required
def send(doc_id):
    doc = get_document_or_404(doc_id)
    if not can_send(g.user, doc):
        abort(403)
    approvers = possible_approvers(g.user["id"])
    allowed = {a["id"] for a in approvers}
    default_due = doc["due_date"] or (date.today() + timedelta(days=DEFAULT_STEP_DAYS)).isoformat()

    if request.method == "POST":
        ids, seen = [], set()
        for raw in request.form.getlist("approver"):
            if raw.isdigit() and int(raw) in allowed and int(raw) not in seen:
                ids.append(int(raw))
                seen.add(int(raw))
        step_due = request.form.get("step_due") or default_due
        errors = []
        if not ids:
            errors.append(t("err_no_approvers"))
        if len(ids) > MAX_STEPS:
            errors.append(t("err_too_many_steps", n=MAX_STEPS))
        try:
            if date.fromisoformat(step_due) < date.today():
                errors.append(t("err_due_past"))
        except ValueError:
            errors.append(t("due_date"))
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("approvals/send.html", doc=doc, approvers=approvers,
                                   route=ids or suggested_route(doc), step_due=step_due,
                                   max_steps=MAX_STEPS)

        number = ds.register_document(doc_id, g.user["id"], commit=False)
        rnd = (query_value("SELECT MAX(round) FROM approval_steps WHERE document_id = ?",
                           (doc_id,), 0)) + 1
        db = get_db()
        for order, uid in enumerate(ids, start=1):
            db.execute(
                "INSERT INTO approval_steps (document_id, round, step_order, approver_id, status,"
                " due_date, assigned_at) VALUES (?, ?, ?, ?, ?, ?, "
                + ("datetime('now','localtime')" if order == 1 else "NULL") + ")",
                (doc_id, rnd, order, uid, "pending" if order == 1 else "waiting", step_due))
        db.execute("UPDATE documents SET status = 'on_approval', updated_at = datetime('now','localtime')"
                   " WHERE id = ?", (doc_id,))
        names = ", ".join(a["full_name"] for uid in ids for a in approvers if a["id"] == uid)
        ds.add_history(doc_id, g.user["id"], "sent", names, commit=False)
        notify(ids[0], "new_task", doc_id, step_due, commit=False)
        db.commit()
        log_action("doc_send", "document", doc_id, f"{number}; {names}")
        flash(t("msg_sent", number=number), "success")
        return redirect(url_for("documents.view", doc_id=doc_id))

    return render_template("approvals/send.html", doc=doc, approvers=approvers,
                           route=suggested_route(doc), step_due=default_due, max_steps=MAX_STEPS)


# ---------- Решение согласующего ----------

@bp.route("/documents/<int:doc_id>/decision", methods=("POST",))
@login_required
def decision(doc_id):
    doc = get_document_or_404(doc_id)
    step = current_step(doc_id)
    if doc["status"] != "on_approval" or step is None or step["approver_id"] != g.user["id"]:
        abort(403)

    action = request.form.get("action")
    comment = (request.form.get("comment") or "").strip()[:1000]
    if action not in ("approve", "return", "reject"):
        abort(400)
    if action in ("return", "reject") and not comment:
        flash(t("err_comment_required"), "error")
        return redirect(url_for("documents.view", doc_id=doc_id) + "#decision")

    db = get_db()
    step_status = {"approve": "approved", "return": "returned", "reject": "rejected"}[action]
    db.execute("UPDATE approval_steps SET status = ?, comment = ?, decided_at = datetime('now','localtime')"
               " WHERE id = ?", (step_status, comment or None, step["id"]))
    ds.add_history(doc_id, g.user["id"], step_status, comment or None, commit=False)

    if action == "approve":
        nxt = query_one("SELECT * FROM approval_steps WHERE document_id = ? AND round = ? AND status = 'waiting'"
                        " ORDER BY step_order LIMIT 1", (doc_id, step["round"]))
        if nxt:
            db.execute("UPDATE approval_steps SET status = 'pending', assigned_at = datetime('now','localtime')"
                       " WHERE id = ?", (nxt["id"],))
            notify(nxt["approver_id"], "new_task", doc_id, nxt["due_date"], commit=False)
            new_status = "on_approval"
        else:
            new_status = "approved"
            notify(doc["author_id"], "approved", doc_id, comment, commit=False)
    else:
        db.execute("UPDATE approval_steps SET status = 'cancelled' WHERE document_id = ? AND round = ?"
                   " AND status = 'waiting'", (doc_id, step["round"]))
        new_status = "returned" if action == "return" else "rejected"
        notify(doc["author_id"], new_status, doc_id, comment, commit=False)

    db.execute("UPDATE documents SET status = ?, updated_at = datetime('now','localtime') WHERE id = ?",
               (new_status, doc_id))
    db.commit()
    log_action(f"doc_{action}", "document", doc_id, comment[:200] or None)
    flash(t(f"msg_decision_{action}"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


@bp.route("/documents/<int:doc_id>/withdraw", methods=("POST",))
@login_required
def withdraw(doc_id):
    """Автор отзывает документ с согласования — он снова становится черновиком."""
    doc = get_document_or_404(doc_id)
    if not can_withdraw(g.user, doc):
        abort(403)
    db = get_db()
    pending = current_step(doc_id)
    db.execute("UPDATE approval_steps SET status = 'cancelled' WHERE document_id = ?"
               " AND status IN ('pending', 'waiting')", (doc_id,))
    db.execute("UPDATE documents SET status = 'draft', updated_at = datetime('now','localtime')"
               " WHERE id = ?", (doc_id,))
    ds.add_history(doc_id, g.user["id"], "withdrawn", None, commit=False)
    if pending:
        notify(pending["approver_id"], "info", doc_id, None, commit=False)
    db.commit()
    log_action("doc_withdraw", "document", doc_id)
    flash(t("msg_withdrawn"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


# ---------- Комментарии ----------

@bp.route("/documents/<int:doc_id>/comments", methods=("POST",))
@login_required
def add_comment(doc_id):
    doc = get_document_or_404(doc_id)
    text = (request.form.get("text") or "").strip()[:2000]
    if not text:
        flash(t("err_empty_comment"), "error")
        return redirect(url_for("documents.view", doc_id=doc_id) + "#comments")
    execute("INSERT INTO comments (document_id, user_id, text) VALUES (?, ?, ?)",
            (doc_id, g.user["id"], text), commit=False)
    ds.add_history(doc_id, g.user["id"], "comment", text[:100], commit=False)
    # уведомляем автора и всех участников маршрута, кроме себя
    recipients = {doc["author_id"]}
    recipients.update(r["approver_id"] for r in query_all(
        "SELECT DISTINCT approver_id FROM approval_steps WHERE document_id = ?"
        " AND status <> 'cancelled'", (doc_id,)))
    recipients.discard(g.user["id"])
    for uid in recipients:
        notify(uid, "comment", doc_id, f"{g.user['full_name']}: {text}", commit=False)
    get_db().commit()
    log_action("comment_add", "document", doc_id)
    flash(t("msg_comment_added"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id) + "#comments")


# ---------- Задачи ----------

@bp.route("/tasks")
@login_required
def tasks():
    uid = g.user["id"]
    to_approve = query_all(
        "SELECT s.id AS step_id, s.due_date AS step_due, s.assigned_at, d.*, u.full_name AS author_name"
        " FROM approval_steps s JOIN documents d ON d.id = s.document_id"
        " JOIN users u ON u.id = d.author_id"
        " WHERE s.approver_id = ? AND s.status = 'pending'"
        " ORDER BY s.due_date IS NULL, s.due_date, s.assigned_at", (uid,))
    to_rework = query_all(
        "SELECT d.*, (SELECT comment FROM approval_steps WHERE document_id = d.id AND status = 'returned'"
        "   ORDER BY decided_at DESC LIMIT 1) AS return_comment"
        " FROM documents d WHERE d.author_id = ? AND d.status = 'returned' ORDER BY d.updated_at DESC",
        (uid,))
    return render_template("approvals/tasks.html", to_approve=to_approve, to_rework=to_rework,
                           today=date.today().isoformat(),
                           soon=(date.today() + timedelta(days=2)).isoformat())
