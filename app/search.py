"""Поиск и фильтрация документов, архив."""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import doc_service as ds
from .audit import log_action
from .auth import login_required
from .constants import DOC_STATUSES, DOC_TYPES
from .db import get_db, query_all, query_one, query_value
from .documents import DOC_SELECT, get_document_or_404
from .i18n import t

bp = Blueprint("search", __name__)

PER_PAGE = 25


def visibility_clause(user):
    """SQL-условие «документы, которые пользователь имеет право видеть» (как doc_service.can_view)."""
    if user["role"] == "admin":
        return "1 = 1", {}
    clause = ("(d.author_id = :vuid"
              " OR EXISTS (SELECT 1 FROM approval_steps s WHERE s.document_id = d.id AND s.approver_id = :vuid)")
    if user["role"] == "manager":
        clause += (" OR d.department_id = :vdep"
                   " OR d.department_id IN (SELECT id FROM departments WHERE head_id = :vuid)")
    return clause + ")", {"vuid": user["id"], "vdep": user["department_id"]}


def _valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() if value else None
    except ValueError:
        return None


def read_filters(args):
    """Читает фильтры из адресной строки и отбрасывает неверные значения."""
    f = {
        "q": (args.get("q") or "").strip()[:100],
        "reg_number": (args.get("reg_number") or "").strip()[:30],
        "doc_type": args.get("doc_type") if args.get("doc_type") in DOC_TYPES else "",
        "status": args.get("status") if args.get("status") in DOC_STATUSES else "",
        "author": args.get("author", type=int) or "",
        "department": args.get("department", type=int) or "",
        "date_from": _valid_date(args.get("date_from")) or "",
        "date_to": _valid_date(args.get("date_to")) or "",
        "sort": args.get("sort") if args.get("sort") in ("new", "old", "number", "due") else "new",
    }
    return f


ORDER = {
    "new": "d.created_at DESC",
    "old": "d.created_at ASC",
    "number": "d.reg_number IS NULL, d.reg_number",
    "due": "d.due_date IS NULL, d.due_date",
}


def search_documents(user, f, archived=None, limit=PER_PAGE, offset=0):
    """Возвращает (строки, общее количество) по фильтрам с учётом прав доступа."""
    where, params = visibility_clause(user)
    conds = [where]
    if f.get("q"):
        conds.append("(ulower(d.title) LIKE :q OR ulower(d.content) LIKE :q"
                     " OR ulower(d.reg_number) LIKE :q)")
        params["q"] = f"%{f['q'].lower()}%"
    if f.get("reg_number"):
        conds.append("ulower(d.reg_number) LIKE :reg")
        params["reg"] = f"%{f['reg_number'].lower()}%"
    for key, col in (("doc_type", "d.doc_type"), ("status", "d.status"),
                     ("author", "d.author_id"), ("department", "d.department_id")):
        if f.get(key):
            conds.append(f"{col} = :{key}")
            params[key] = f[key]
    if f.get("date_from"):
        conds.append("date(d.created_at) >= :date_from")
        params["date_from"] = f["date_from"]
    if f.get("date_to"):
        conds.append("date(d.created_at) <= :date_to")
        params["date_to"] = f["date_to"]
    if archived is True:
        conds.append("d.status = 'archived'")
    elif archived is False:
        conds.append("d.status <> 'archived'")

    where_sql = " WHERE " + " AND ".join(conds)
    total = query_value("SELECT COUNT(*) FROM documents d" + where_sql, params, 0)
    rows = query_all(DOC_SELECT + where_sql + f" ORDER BY {ORDER[f.get('sort', 'new')]}"
                     f" LIMIT {int(limit)} OFFSET {int(offset)}", params)
    return rows, total


def _page_args():
    page = max(request.args.get("page", 1, type=int), 1)
    return page, (page - 1) * PER_PAGE


def _filter_options():
    return dict(
        doc_types=DOC_TYPES, statuses=DOC_STATUSES,
        authors=query_all("SELECT id, full_name FROM users ORDER BY full_name"),
        departments=query_all("SELECT * FROM departments ORDER BY id"))


@bp.route("/search")
@login_required
def search():
    f = read_filters(request.args)
    page, offset = _page_args()
    rows, total = search_documents(g.user, f, archived=None, offset=offset)
    return render_template("search.html", rows=rows, total=total, f=f, page=page, per_page=PER_PAGE,
                           mode="search", **_filter_options())


@bp.route("/archive")
@login_required
def archive():
    f = read_filters(request.args)
    page, offset = _page_args()
    rows, total = search_documents(g.user, f, archived=True, offset=offset)
    return render_template("search.html", rows=rows, total=total, f=f, page=page, per_page=PER_PAGE,
                           mode="archive", **_filter_options())


def can_archive(user, doc):
    """В архив: завершённый документ (согласован/отклонён). Автор, руководитель подразделения, администратор."""
    if doc["status"] not in ("approved", "rejected"):
        return False
    if user["role"] == "admin" or doc["author_id"] == user["id"]:
        return True
    return user["role"] == "manager" and ds.can_view(user, doc) and (
        doc["department_id"] == user["department_id"]
        or query_value("SELECT 1 FROM departments WHERE id = ? AND head_id = ?",
                       (doc["department_id"], user["id"])))


@bp.route("/documents/<int:doc_id>/archive", methods=("POST",))
@login_required
def to_archive(doc_id):
    doc = get_document_or_404(doc_id)
    if not can_archive(g.user, doc):
        abort(403)
    db = get_db()
    db.execute("UPDATE documents SET status = 'archived', archived_at = datetime('now','localtime'),"
               " updated_at = datetime('now','localtime') WHERE id = ?", (doc_id,))
    ds.add_history(doc_id, g.user["id"], "archived", t(f"status_{doc['status']}"), commit=False)
    db.commit()
    log_action("doc_archive", "document", doc_id)
    flash(t("msg_archived"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


@bp.route("/documents/<int:doc_id>/unarchive", methods=("POST",))
@login_required
def from_archive(doc_id):
    """Только администратор может вернуть документ из архива (в статус «Согласован»)."""
    if g.user["role"] != "admin":
        abort(403)
    doc = get_document_or_404(doc_id)
    if doc["status"] != "archived":
        abort(400)
    last = query_one("SELECT status FROM approval_steps WHERE document_id = ? AND status IN"
                     " ('approved', 'rejected') ORDER BY round DESC, step_order DESC LIMIT 1", (doc_id,))
    status = "rejected" if last and last["status"] == "rejected" else "approved"
    db = get_db()
    db.execute("UPDATE documents SET status = ?, archived_at = NULL, updated_at = datetime('now','localtime')"
               " WHERE id = ?", (status, doc_id))
    ds.add_history(doc_id, g.user["id"], "unarchived", None, commit=False)
    db.commit()
    log_action("doc_unarchive", "document", doc_id)
    flash(t("msg_unarchived"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id))
