"""JSON-API: для обновления счётчика уведомлений на странице и для интеграции с другими системами.

Доступ — по той же сессии, что и сайт. Без входа возвращается 401.
"""
import functools

from flask import Blueprint, g, jsonify, request

from . import doc_service as ds
from .db import query_all, query_one
from .notifications import unread_count
from .search import read_filters, search_documents

bp = Blueprint("api", __name__, url_prefix="/api")


def api_login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return jsonify(error="unauthorized"), 401
        return view(**kwargs)
    return wrapped


def doc_json(d):
    return {
        "id": d["id"], "reg_number": d["reg_number"], "doc_type": d["doc_type"], "title": d["title"],
        "status": d["status"], "author": d["author_name"], "author_id": d["author_id"],
        "department_id": d["department_id"], "due_date": d["due_date"],
        "created_at": d["created_at"], "updated_at": d["updated_at"], "version": d["version"],
    }


@bp.route("/me")
@api_login_required
def me():
    u = g.user
    return jsonify(id=u["id"], username=u["username"], full_name=u["full_name"], role=u["role"],
                   department_id=u["department_id"], lang=u["lang"])


@bp.route("/notifications/unread")
@api_login_required
def notifications_unread():
    items = query_all(
        "SELECT n.id, n.kind, n.document_id, n.message, n.created_at, d.title FROM notifications n"
        " LEFT JOIN documents d ON d.id = n.document_id WHERE n.user_id = ? AND n.is_read = 0"
        " ORDER BY n.id DESC LIMIT 10", (g.user["id"],))
    return jsonify(count=unread_count(g.user["id"]), items=[dict(r) for r in items])


@bp.route("/documents")
@api_login_required
def documents():
    f = read_filters(request.args)
    limit = min(max(request.args.get("limit", 50, type=int), 1), 200)
    offset = max(request.args.get("offset", 0, type=int), 0)
    rows, total = search_documents(g.user, f, limit=limit, offset=offset)
    return jsonify(total=total, items=[doc_json(r) for r in rows])


@bp.route("/documents/<int:doc_id>")
@api_login_required
def document(doc_id):
    from .documents import DOC_SELECT
    d = query_one(DOC_SELECT + "WHERE d.id = ?", (doc_id,))
    if d is None:
        return jsonify(error="not_found"), 404
    if not ds.can_view(g.user, d):
        return jsonify(error="forbidden"), 403
    data = doc_json(d)
    data["content"] = d["content"]
    data["fields"] = ds.doc_values(d)
    data["route"] = [dict(r) for r in query_all(
        "SELECT s.round, s.step_order, s.status, s.comment, s.due_date, s.decided_at, u.full_name AS approver"
        " FROM approval_steps s JOIN users u ON u.id = s.approver_id WHERE s.document_id = ?"
        " ORDER BY s.round, s.step_order", (doc_id,))]
    data["attachments"] = [dict(r) for r in query_all(
        "SELECT id, original_name, size_bytes, uploaded_at FROM attachments WHERE document_id = ?", (doc_id,))]
    return jsonify(data)


@bp.route("/templates/<int:tpl_id>")
@api_login_required
def template(tpl_id):
    tpl = query_one("SELECT * FROM doc_templates WHERE id = ? AND is_active = 1", (tpl_id,))
    if tpl is None:
        return jsonify(error="not_found"), 404
    return jsonify(id=tpl["id"], code=tpl["code"], doc_type=tpl["doc_type"], name_kk=tpl["name_kk"],
                   name_ru=tpl["name_ru"], fields=ds.template_fields(tpl))
