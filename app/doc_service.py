"""Бизнес-логика документов: шаблоны, рег. номера, версии, история, права доступа.

Функции не зависят от страниц, поэтому их используют и веб-маршруты, и демо-данные, и тесты.
"""
import json
import re
from datetime import date, datetime

from .constants import DOC_TYPES
from .db import execute, get_db, query_one, query_value

PLACEHOLDER_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")
REG_MARK = "[№]"   # метка места номера, заменяется при регистрации
SYSTEM_FIELDS = ("author", "position", "department", "today", "reg_number")


# ---------- Шаблоны ----------

def template_fields(template):
    """Список полей шаблона: [{'name', 'label_kk', 'label_ru', 'type', 'required'}]."""
    if template is None:
        return []
    try:
        return json.loads(template["fields_json"] or "[]")
    except (ValueError, TypeError):
        return []


def format_date(value):
    """2026-11-24 -> 24.11.2026 (остальные значения возвращаются без изменений)."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        y, m, d = value.split("-")
        return f"{d}.{m}.{y}"
    return value


def render_body(body, values, system):
    """Подставляет значения в текст шаблона вместо {{поле}}."""
    def repl(m):
        key = m.group(1)
        if key in values and values[key] not in (None, ""):
            return str(format_date(values[key]))
        if key in system and system[key]:
            return str(system[key])
        if key == "reg_number":
            return REG_MARK
        return ""
    text = PLACEHOLDER_RE.sub(repl, body or "")
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def system_values(author, lang, reg_number=None, department=None):
    """Системные подстановки: автор, должность, подразделение, дата, номер."""
    dep_name = ""
    if department is not None:
        dep_name = department[f"name_{lang}"] or department["name_ru"]
    return {
        "author": author["full_name"],
        "position": author["position"] or "",
        "department": dep_name,
        "today": date.today().strftime("%d.%m.%Y"),
        "reg_number": reg_number or "",
    }


def build_content(template, values, author, lang, reg_number=None):
    department = None
    if author["department_id"]:
        department = query_one("SELECT * FROM departments WHERE id = ?", (author["department_id"],))
    body = template[f"body_{lang}"] or template["body_ru"]
    return render_body(body, values, system_values(author, lang, reg_number, department))


def validate_values(template, form, lang_ui):
    """Берёт значения полей из формы и проверяет обязательные. Возвращает (values, errors)."""
    values, missing = {}, []
    for f in template_fields(template):
        v = (form.get(f"f_{f['name']}") or "").strip()
        values[f["name"]] = v
        if f.get("required") and not v:
            missing.append(f.get(f"label_{lang_ui}") or f["name"])
        if v and f.get("type") == "number" and not v.isdigit():
            missing.append(f.get(f"label_{lang_ui}") or f["name"])
    return values, missing


# ---------- Регистрационный номер ----------

def next_reg_number(doc_type, year=None, commit=False):
    """Выдаёт следующий номер вида СЗ-2026/0001. Счётчик свой для каждого типа и года."""
    year = year or date.today().year
    db = get_db()
    db.execute("INSERT OR IGNORE INTO reg_counters (doc_type, year, last_number) VALUES (?, ?, 0)",
               (doc_type, year))
    db.execute("UPDATE reg_counters SET last_number = last_number + 1 WHERE doc_type = ? AND year = ?",
               (doc_type, year))
    n = query_value("SELECT last_number FROM reg_counters WHERE doc_type = ? AND year = ?",
                    (doc_type, year))
    if commit:
        db.commit()
    return f"{DOC_TYPES[doc_type]}-{year}/{n:04d}"


def register_document(doc_id, user_id, commit=True):
    """Присваивает документу рег. номер, если его ещё нет. Возвращает номер."""
    doc = query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))
    if doc["reg_number"]:
        return doc["reg_number"]
    number = next_reg_number(doc["doc_type"])
    content = doc["content"].replace(REG_MARK, number)
    execute("UPDATE documents SET reg_number = ?, content = ?, registered_at = datetime('now','localtime')"
            " WHERE id = ?", (number, content, doc_id), commit=False)
    add_history(doc_id, user_id, "registered", number, commit=False)
    if commit:
        get_db().commit()
    return number


# ---------- История и версии ----------

def add_history(doc_id, user_id, action, details=None, commit=True):
    execute("INSERT INTO document_history (document_id, user_id, action, details) VALUES (?, ?, ?, ?)",
            (doc_id, user_id, action, details), commit=commit)


def save_version(doc_id, user_id, commit=True):
    """Сохраняет текущее состояние документа как версию."""
    d = query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))
    execute("INSERT INTO document_versions (document_id, version, title, content, field_values, changed_by)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (doc_id, d["version"], d["title"], d["content"], d["field_values"], user_id), commit=commit)


def create_document(author, doc_type, title, content, template_id=None, values=None,
                    lang="ru", due_date=None, status="draft", commit=True):
    """Создаёт документ, первую версию и запись в истории. Возвращает id."""
    doc_id = execute(
        "INSERT INTO documents (doc_type, template_id, title, content, field_values, lang, author_id,"
        " department_id, status, due_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (doc_type, template_id, title, content, json.dumps(values or {}, ensure_ascii=False), lang,
         author["id"], author["department_id"], status, due_date or None), commit=False)
    save_version(doc_id, author["id"], commit=False)
    add_history(doc_id, author["id"], "created", None, commit=False)
    if commit:
        get_db().commit()
    return doc_id


def update_document(doc_id, user_id, title, content, values, due_date, lang, changed_fields):
    execute("UPDATE documents SET title = ?, content = ?, field_values = ?, due_date = ?, lang = ?,"
            " version = version + 1, updated_at = datetime('now','localtime') WHERE id = ?",
            (title, content, json.dumps(values or {}, ensure_ascii=False), due_date or None, lang, doc_id),
            commit=False)
    save_version(doc_id, user_id, commit=False)
    add_history(doc_id, user_id, "edited", ", ".join(changed_fields) or None, commit=False)
    get_db().commit()


def doc_values(doc):
    try:
        return json.loads(doc["field_values"] or "{}")
    except (ValueError, TypeError):
        return {}


# ---------- Права доступа ----------

def can_view(user, doc):
    """Видят документ: автор, администратор, участники маршрута, руководитель подразделения."""
    if user is None or doc is None:
        return False
    if user["role"] == "admin" or doc["author_id"] == user["id"]:
        return True
    if query_value("SELECT 1 FROM approval_steps WHERE document_id = ? AND approver_id = ?",
                   (doc["id"], user["id"])):
        return True
    if user["role"] == "manager":
        if doc["department_id"] == user["department_id"]:
            return True
        if query_value("SELECT 1 FROM departments WHERE id = ? AND head_id = ?",
                       (doc["department_id"], user["id"])):
            return True
    return False


def can_edit(user, doc):
    """Изменять можно только свой черновик или возвращённый на доработку документ."""
    return (user is not None and doc is not None and doc["author_id"] == user["id"]
            and doc["status"] in ("draft", "returned"))


def can_delete(user, doc):
    return can_edit(user, doc) and doc["status"] == "draft" and not doc["reg_number"]


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
