"""Страницы документов: списки, создание по шаблону, просмотр, правка, файлы, версии."""
import mimetypes
import os
import uuid
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, send_from_directory, url_for)

from . import doc_service as ds
from .audit import log_action
from .auth import login_required
from .constants import DOC_TYPES
from .db import execute, get_db, query_all, query_one
from .i18n import get_lang, t

bp = Blueprint("documents", __name__, url_prefix="/documents")

DOC_SELECT = (
    "SELECT d.*, u.full_name AS author_name, dep.name_kk AS dep_name_kk, dep.name_ru AS dep_name_ru"
    " FROM documents d JOIN users u ON u.id = d.author_id"
    " LEFT JOIN departments dep ON dep.id = d.department_id ")


def get_document_or_404(doc_id, check_view=True):
    doc = query_one(DOC_SELECT + "WHERE d.id = ?", (doc_id,))
    if doc is None:
        abort(404)
    if check_view and not ds.can_view(g.user, doc):
        log_action("access_denied", "document", doc_id)
        abort(403)
    return doc


# ---------- Списки ----------

LISTS = {
    "incoming": (
        "WHERE d.id IN (SELECT document_id FROM approval_steps WHERE approver_id = :uid"
        " AND status = 'pending')"),
    "outgoing": "WHERE d.author_id = :uid AND d.status NOT IN ('draft')",
    "drafts": "WHERE d.author_id = :uid AND d.status IN ('draft', 'returned')",
}


@bp.route("/<any(incoming, outgoing, drafts):kind>")
@login_required
def doc_list(kind):
    docs = query_all(DOC_SELECT + LISTS[kind] + " ORDER BY d.updated_at DESC LIMIT 300",
                     {"uid": g.user["id"]})
    return render_template("documents/list.html", docs=docs, kind=kind)


# ---------- Создание ----------

def _template_or_404(template_id):
    tpl = query_one("SELECT * FROM doc_templates WHERE id = ? AND is_active = 1", (template_id,))
    if tpl is None:
        abort(404)
    return tpl


def _form_context(tpl, doc=None, values=None, preview=None):
    return dict(tpl=tpl, fields=ds.template_fields(tpl), doc=doc, values=values or {},
                preview=preview, doc_types=DOC_TYPES, today=date.today().isoformat())


def _read_common(form):
    """Общие поля формы: заголовок, срок, язык документа, тип (для документа без шаблона)."""
    title = (form.get("title") or "").strip()
    due = (form.get("due_date") or "").strip() or None
    lang = form.get("doc_lang") if form.get("doc_lang") in ("kk", "ru") else get_lang()
    errors = []
    if not title:
        errors.append(t("doc_title"))
    if due:
        try:
            if date.fromisoformat(due) < date.today():
                errors.append(t("err_due_past"))
        except ValueError:
            errors.append(t("due_date"))
    return title, due, lang, errors


@bp.route("/new")
@login_required
def new_choose():
    templates = query_all("SELECT * FROM doc_templates WHERE is_active = 1 ORDER BY doc_type, id")
    return render_template("documents/new_choose.html", templates=templates)


@bp.route("/new/<int:template_id>", methods=("GET", "POST"))
@bp.route("/new/free", methods=("GET", "POST"), defaults={"template_id": None})
@login_required
def new(template_id):
    tpl = _template_or_404(template_id) if template_id else None
    form = request.form

    if request.method == "POST":
        title, due, lang, errors = _read_common(form)
        if tpl:
            values, missing = ds.validate_values(tpl, form, get_lang())
            errors += missing
            doc_type = tpl["doc_type"]
            content = ds.build_content(tpl, values, g.user, lang)
        else:
            values = {}
            doc_type = form.get("doc_type")
            content = (form.get("content") or "").strip()
            if doc_type not in DOC_TYPES:
                errors.append(t("doc_type"))
            if not content:
                errors.append(t("doc_text"))

        if form.get("action") == "preview" and not errors:
            return render_template("documents/form.html",
                                   **_form_context(tpl, values=values, preview=content))
        if errors:
            flash(t("err_fill_fields") + ": " + ", ".join(dict.fromkeys(errors)), "error")
            return render_template("documents/form.html", **_form_context(tpl, values=values))

        doc_id = ds.create_document(g.user, doc_type, title, content,
                                    template_id=tpl["id"] if tpl else None, values=values,
                                    lang=lang, due_date=due)
        log_action("doc_create", "document", doc_id, title[:100])
        flash(t("msg_doc_created"), "success")
        return redirect(url_for("documents.view", doc_id=doc_id))

    defaults = {"title": loc_name(tpl) if tpl else ""}
    return render_template("documents/form.html", **_form_context(tpl, values=defaults))


def loc_name(tpl):
    return tpl[f"name_{get_lang()}"] or tpl["name_ru"]


# ---------- Просмотр ----------

@bp.route("/<int:doc_id>")
@login_required
def view(doc_id):
    doc = get_document_or_404(doc_id)
    attachments = query_all(
        "SELECT a.*, u.full_name AS uploader FROM attachments a"
        " LEFT JOIN users u ON u.id = a.uploaded_by WHERE a.document_id = ? ORDER BY a.id", (doc_id,))
    history = query_all(
        "SELECT h.*, u.full_name AS user_name FROM document_history h"
        " LEFT JOIN users u ON u.id = h.user_id WHERE h.document_id = ? ORDER BY h.id DESC", (doc_id,))
    versions = query_all(
        "SELECT v.version, v.created_at, u.full_name AS user_name FROM document_versions v"
        " LEFT JOIN users u ON u.id = v.changed_by WHERE v.document_id = ? ORDER BY v.version DESC",
        (doc_id,))
    steps = query_all(
        "SELECT s.*, u.full_name AS approver_name, u.position AS approver_position"
        " FROM approval_steps s JOIN users u ON u.id = s.approver_id"
        " WHERE s.document_id = ? ORDER BY s.round, s.step_order", (doc_id,))
    tpl = query_one("SELECT * FROM doc_templates WHERE id = ?", (doc["template_id"],)) \
        if doc["template_id"] else None
    from .approvals import can_send, can_withdraw, current_step
    comments = query_all(
        "SELECT c.*, u.full_name AS user_name FROM comments c LEFT JOIN users u ON u.id = c.user_id"
        " WHERE c.document_id = ? ORDER BY c.id", (doc_id,))
    step = current_step(doc_id) if doc["status"] == "on_approval" else None
    labels = {"title": t("doc_title"), "due_date": t("due_date"), "content": t("doc_text")}
    for f in ds.template_fields(tpl):
        labels[f["name"]] = f.get(f"label_{get_lang()}") or f["name"]
    return render_template(
        "documents/view.html", doc=doc, attachments=attachments, history=history,
        versions=versions, steps=steps, tpl=tpl, labels=labels,
        values=ds.doc_values(doc), fields=ds.template_fields(tpl),
        can_edit=ds.can_edit(g.user, doc), can_delete=ds.can_delete(g.user, doc),
        can_send=can_send(g.user, doc), can_withdraw=can_withdraw(g.user, doc),
        can_archive=_can_archive(g.user, doc),
        my_step=step if step and step["approver_id"] == g.user["id"] else None,
        comments=comments,
        allowed_ext=", ".join(sorted(current_app.config["ALLOWED_EXTENSIONS"])))


def _can_archive(user, doc):
    from .search import can_archive
    return can_archive(user, doc)


@bp.route("/<int:doc_id>/versions/<int:version>")
@login_required
def version(doc_id, version):
    doc = get_document_or_404(doc_id)
    ver = query_one(
        "SELECT v.*, u.full_name AS user_name FROM document_versions v"
        " LEFT JOIN users u ON u.id = v.changed_by WHERE v.document_id = ? AND v.version = ?",
        (doc_id, version))
    if ver is None:
        abort(404)
    return render_template("documents/version.html", doc=doc, ver=ver)


# ---------- Редактирование и удаление ----------

@bp.route("/<int:doc_id>/edit", methods=("GET", "POST"))
@login_required
def edit(doc_id):
    doc = get_document_or_404(doc_id)
    if not ds.can_edit(g.user, doc):
        abort(403)
    tpl = query_one("SELECT * FROM doc_templates WHERE id = ?", (doc["template_id"],)) \
        if doc["template_id"] else None
    old_values = ds.doc_values(doc)

    if request.method == "POST":
        form = request.form
        title, due, lang, errors = _read_common(form)
        if tpl:
            values, missing = ds.validate_values(tpl, form, get_lang())
            errors += missing
            content = ds.build_content(tpl, values, g.user, lang, doc["reg_number"])
        else:
            values = {}
            content = (form.get("content") or "").strip()
            if not content:
                errors.append(t("doc_text"))

        if form.get("action") == "preview" and not errors:
            return render_template("documents/form.html",
                                   **_form_context(tpl, doc=doc, values=dict(values, title=title,
                                                   due_date=due, doc_lang=lang, content=content),
                                                   preview=content))
        if errors:
            flash(t("err_fill_fields") + ": " + ", ".join(dict.fromkeys(errors)), "error")
            return render_template("documents/form.html",
                                   **_form_context(tpl, doc=doc, values=dict(values, title=title)))

        changed = [k for k in values if values.get(k) != old_values.get(k)]
        if title != doc["title"]:
            changed.insert(0, "title")
        if (due or None) != doc["due_date"]:
            changed.append("due_date")
        if content != doc["content"] and not tpl:
            changed.append("content")
        if not changed and lang == doc["lang"]:
            flash(t("msg_no_changes"), "info")
            return redirect(url_for("documents.view", doc_id=doc_id))

        ds.update_document(doc_id, g.user["id"], title, content, values, due, lang, changed)
        log_action("doc_edit", "document", doc_id, ", ".join(changed))
        flash(t("msg_doc_saved"), "success")
        return redirect(url_for("documents.view", doc_id=doc_id))

    values = dict(old_values, title=doc["title"], due_date=doc["due_date"] or "",
                  doc_lang=doc["lang"], content=doc["content"])
    return render_template("documents/form.html", **_form_context(tpl, doc=doc, values=values))


@bp.route("/<int:doc_id>/delete", methods=("POST",))
@login_required
def delete(doc_id):
    doc = get_document_or_404(doc_id)
    if not ds.can_delete(g.user, doc):
        abort(403)
    files = query_all("SELECT stored_name FROM attachments WHERE document_id = ?", (doc_id,))
    execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    for f in files:
        _remove_file(f["stored_name"])
    log_action("doc_delete", "document", doc_id, doc["title"][:100])
    flash(t("msg_doc_deleted"), "success")
    return redirect(url_for("documents.doc_list", kind="drafts"))


# ---------- Файлы ----------

def _upload_path(stored_name):
    return os.path.join(current_app.config["UPLOAD_FOLDER"], stored_name)


def _remove_file(stored_name):
    try:
        os.remove(_upload_path(stored_name))
    except OSError:
        pass


def _clean_name(name):
    """Оставляет только имя файла (без папок), кириллица сохраняется."""
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*')
    return name[:150] or "file"


@bp.route("/<int:doc_id>/attachments", methods=("POST",))
@login_required
def upload(doc_id):
    doc = get_document_or_404(doc_id)
    if not ds.can_edit(g.user, doc):
        abort(403)
    file = request.files.get("file")
    if file is None or not file.filename:
        flash(t("err_no_file"), "error")
        return redirect(url_for("documents.view", doc_id=doc_id))

    original = _clean_name(file.filename)
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in current_app.config["ALLOWED_EXTENSIONS"]:
        flash(t("err_file_type"), "error")
        return redirect(url_for("documents.view", doc_id=doc_id))

    stored = f"{uuid.uuid4().hex}.{ext}"
    path = _upload_path(stored)
    file.save(path)
    size = os.path.getsize(path)
    mime = mimetypes.guess_type(original)[0] or "application/octet-stream"
    att_id = execute(
        "INSERT INTO attachments (document_id, original_name, stored_name, mime_type, size_bytes,"
        " uploaded_by) VALUES (?, ?, ?, ?, ?, ?)",
        (doc_id, original, stored, mime, size, g.user["id"]), commit=False)
    ds.add_history(doc_id, g.user["id"], "attachment_added", original, commit=False)
    execute("UPDATE documents SET updated_at = datetime('now','localtime') WHERE id = ?", (doc_id,),
            commit=False)
    get_db().commit()
    log_action("attachment_add", "attachment", att_id, original)
    flash(t("msg_file_uploaded"), "success")
    return redirect(url_for("documents.view", doc_id=doc_id) + "#files")


def _attachment_or_404(att_id):
    att = query_one("SELECT * FROM attachments WHERE id = ?", (att_id,))
    if att is None:
        abort(404)
    return att


@bp.route("/attachments/<int:att_id>")
@login_required
def download(att_id):
    att = _attachment_or_404(att_id)
    get_document_or_404(att["document_id"])          # проверка права просмотра документа
    log_action("attachment_download", "attachment", att_id)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], att["stored_name"],
                               as_attachment=True, download_name=att["original_name"],
                               mimetype=att["mime_type"])


@bp.route("/attachments/<int:att_id>/delete", methods=("POST",))
@login_required
def delete_attachment(att_id):
    att = _attachment_or_404(att_id)
    doc = get_document_or_404(att["document_id"])
    if not ds.can_edit(g.user, doc):
        abort(403)
    execute("DELETE FROM attachments WHERE id = ?", (att_id,), commit=False)
    ds.add_history(doc["id"], g.user["id"], "attachment_deleted", att["original_name"], commit=False)
    get_db().commit()
    _remove_file(att["stored_name"])
    log_action("attachment_delete", "attachment", att_id, att["original_name"])
    flash(t("msg_file_deleted"), "success")
    return redirect(url_for("documents.view", doc_id=doc["id"]) + "#files")
