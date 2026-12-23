"""Экспорт документа в PDF (ReportLab + шрифт DejaVu Sans с поддержкой казахских букв)."""
import io
import os
from datetime import datetime
from xml.sax.saxutils import escape

from flask import Blueprint, current_app, g, send_file
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .audit import log_action
from .auth import login_required
from .db import query_all
from .documents import get_document_or_404
from .i18n import loc, t

bp = Blueprint("pdf", __name__)

_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    folder = os.path.join(current_app.static_folder, "fonts")
    pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(folder, "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(folder, "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold")
    _fonts_ready = True


def _styles():
    base = ParagraphStyle("base", fontName="DejaVu", fontSize=11, leading=15)
    return {
        "base": base,
        "small": ParagraphStyle("small", parent=base, fontSize=8.5, leading=11, textColor=colors.grey),
        "head": ParagraphStyle("head", parent=base, fontName="DejaVu-Bold", fontSize=13, leading=17,
                               alignment=TA_CENTER, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=base, fontName="DejaVu-Bold", fontSize=11.5, spaceBefore=10,
                             spaceAfter=6),
        "cell": ParagraphStyle("cell", parent=base, fontSize=9, leading=12),
    }


def _p(text, style):
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def build_pdf(doc):
    """Формирует PDF и возвращает байты."""
    _register_fonts()
    st = _styles()
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=25 * mm, rightMargin=15 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=doc["title"], author=doc["author_name"])
    story = []

    # Шапка: организация и реквизиты
    story.append(_p(t("company").upper(), st["head"]))
    story.append(_p(loc(doc, "dep_name"), ParagraphStyle("c", parent=st["base"], alignment=TA_CENTER)))
    story.append(Spacer(1, 6 * mm))
    meta = [
        [_p(t("doc_type"), st["cell"]), _p(t(f"type_{doc['doc_type']}"), st["cell"]),
         _p(t("reg_number"), st["cell"]), _p(doc["reg_number"] or "—", st["cell"])],
        [_p(t("author"), st["cell"]), _p(doc["author_name"], st["cell"]),
         _p(t("doc_status"), st["cell"]), _p(t(f"status_{doc['status']}"), st["cell"])],
        [_p(t("created_at"), st["cell"]), _p(doc["created_at"][:16], st["cell"]),
         _p(t("due_date"), st["cell"]),
         _p(_ddmm(doc["due_date"]) if doc["due_date"] else "—", st["cell"])],
    ]
    table = Table(meta, colWidths=[30 * mm, 55 * mm, 30 * mm, 55 * mm])
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c2cc")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef2f7")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#eef2f7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story += [table, Spacer(1, 8 * mm)]

    # Текст документа
    story.append(_p(doc["title"], st["h2"]))
    for block in (doc["content"] or "").split("\n\n"):
        story.append(_p(block, st["base"]))
        story.append(Spacer(1, 3 * mm))

    # Лист согласования
    steps = query_all(
        "SELECT s.*, u.full_name, u.position FROM approval_steps s JOIN users u ON u.id = s.approver_id"
        " WHERE s.document_id = ? AND s.status <> 'cancelled' ORDER BY s.round, s.step_order", (doc["id"],))
    if steps:
        story.append(_p(t("approval_sheet"), st["h2"]))
        rows = [[_p(x, st["cell"]) for x in ("№", t("approver"), t("doc_status"), t("decision_date"), t("comment"))]]
        for i, s in enumerate(steps, 1):
            rows.append([_p(str(i), st["cell"]),
                         _p(f"{s['full_name']}\n{s['position'] or ''}", st["cell"]),
                         _p(t(f"step_{s['status']}"), st["cell"]),
                         _p((s["decided_at"] or "")[:16], st["cell"]),
                         _p(s["comment"] or "", st["cell"])])
        tbl = Table(rows, colWidths=[8 * mm, 52 * mm, 30 * mm, 28 * mm, 52 * mm], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c2cc")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dfe7f2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(tbl)

    # Приложения
    files = query_all("SELECT original_name FROM attachments WHERE document_id = ? ORDER BY id", (doc["id"],))
    if files:
        story.append(_p(t("attachments"), st["h2"]))
        for i, f in enumerate(files, 1):
            story.append(_p(f"{i}. {f['original_name']}", st["base"]))

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("DejaVu", 7.5)
        canvas.setFillColor(colors.grey)
        line1 = f"{t('app_name')} · {doc['reg_number'] or ''}"
        line2 = (f"{t('printed')}: {datetime.now():%d.%m.%Y %H:%M} · {g.user['full_name']}"
                 f" · {t('demo_note')}")
        canvas.drawString(25 * mm, 12 * mm, line1[:110])
        canvas.drawString(25 * mm, 8.5 * mm, line2[:120])
        canvas.drawRightString(A4[0] - 15 * mm, 12 * mm, str(canvas.getPageNumber()))
        canvas.restoreState()

    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _ddmm(v):
    y, m, d = v.split("-")
    return f"{d}.{m}.{y}"


@bp.route("/documents/<int:doc_id>/pdf")
@login_required
def export(doc_id):
    doc = get_document_or_404(doc_id)
    data = build_pdf(doc)
    log_action("doc_pdf", "document", doc_id)
    name = (doc["reg_number"] or f"doc-{doc_id}").replace("/", "-") + ".pdf"
    return send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=False, download_name=name)
