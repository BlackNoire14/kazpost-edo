"""Тесты этапа 4: поиск, архив, PDF, администрирование, журнал, JSON-API."""
import json

from conftest import login

from app.db import query_all, query_one


def doc_id_by_reg(app, prefix):
    with app.app_context():
        return query_one("SELECT id FROM documents WHERE reg_number LIKE ?", (prefix + "%",))["id"]


def relogin(client, username):
    client.post("/logout")
    login(client, username)


# ---------- Поиск ----------

def test_search_by_text_case_insensitive(client):
    login(client, "admin")
    text = client.get("/search?q=ЗАЯВЛЕНИЕ НА ОТПУСК").get_data(as_text=True)
    assert "Заявление на отпуск" in text


def test_search_filters(client):
    login(client, "admin")
    text = client.get("/search?doc_type=report").get_data(as_text=True)
    assert "Қараша айындағы" in text and "Заявление на отпуск" not in text
    text = client.get("/search?status=rejected").get_data(as_text=True)
    assert "кассового аппарата" in text and "Қараша айындағы" not in text
    text = client.get("/search?reg_number=пр-2026").get_data(as_text=True)
    assert "О премировании" in text or "премировании" in text


def test_search_respects_access_rights(client):
    login(client, "daniyar")                              # сотрудник ОПС №1 видит только своё
    text = client.get("/search").get_data(as_text=True)
    assert "Қараша айындағы" in text and "Заявление на отпуск" not in text


def test_search_ignores_bad_params(client):
    login(client, "admin")
    assert client.get("/search?date_from=xyz&doc_type=hack&sort=drop").status_code == 200


# ---------- Архив ----------

def test_archive_flow(client, app):
    doc_id = doc_id_by_reg(app, "ОТЧ-")                    # согласованный отчёт Данияра
    login(client, "denis")
    assert client.post(f"/documents/{doc_id}/archive").status_code == 403    # чужой
    relogin(client, "daniyar")
    assert client.post(f"/documents/{doc_id}/archive").status_code == 302
    with app.app_context():
        assert query_one("SELECT status FROM documents WHERE id = ?", (doc_id,))["status"] == "archived"
    assert "Қараша айындағы" in client.get("/archive").get_data(as_text=True)
    assert "Қараша айындағы" not in client.get("/search?status=approved").get_data(as_text=True)
    assert client.post(f"/documents/{doc_id}/unarchive").status_code == 403  # только админ
    relogin(client, "admin")
    client.post(f"/documents/{doc_id}/unarchive")
    with app.app_context():
        assert query_one("SELECT status FROM documents WHERE id = ?", (doc_id,))["status"] == "approved"


def test_cannot_archive_unfinished(client, app):
    doc_id = doc_id_by_reg(app, "З-")                      # на согласовании
    login(client, "admin")
    assert client.post(f"/documents/{doc_id}/archive").status_code == 403


# ---------- PDF ----------

def test_pdf_export(client, app):
    doc_id = doc_id_by_reg(app, "ОТЧ-")
    login(client, "daniyar")
    resp = client.get(f"/documents/{doc_id}/pdf")
    assert resp.status_code == 200 and resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF") and len(resp.data) > 3000
    relogin(client, "denis")
    assert client.get(f"/documents/{doc_id}/pdf").status_code == 403


# ---------- Администрирование ----------

def test_admin_pages_forbidden_for_others(client):
    login(client, "denis")
    for url in ("/admin/users", "/admin/departments", "/admin/templates", "/admin/audit"):
        assert client.get(url).status_code == 403
    relogin(client, "admin")
    for url in ("/admin/users", "/admin/departments", "/admin/templates", "/admin/audit"):
        assert client.get(url).status_code == 200


def test_admin_changes_role_and_blocks(client, app):
    login(client, "admin")
    with app.app_context():
        u = query_one("SELECT * FROM users WHERE username = 'daniyar'")
    client.post(f"/admin/users/{u['id']}", data={
        "full_name": u["full_name"], "role": "manager", "department_id": u["department_id"]})  # is_active не отмечен
    with app.app_context():
        u2 = query_one("SELECT * FROM users WHERE id = ?", (u["id"],))
    assert u2["role"] == "manager" and u2["is_active"] == 0
    relogin(client, "daniyar")
    assert client.get("/dashboard").status_code == 302    # заблокирован — не вошёл


def test_admin_cannot_lock_himself(client, app):
    login(client, "admin")
    with app.app_context():
        me = query_one("SELECT * FROM users WHERE username = 'admin'")
    client.post(f"/admin/users/{me['id']}", data={"full_name": me["full_name"], "role": "employee",
                                                  "is_active": "1"})
    with app.app_context():
        assert query_one("SELECT role FROM users WHERE id = ?", (me["id"],))["role"] == "admin"


def test_admin_resets_password(client, app):
    login(client, "admin")
    with app.app_context():
        u = query_one("SELECT * FROM users WHERE username = 'denis'")
    client.post(f"/admin/users/{u['id']}", data={"full_name": u["full_name"], "role": "employee",
                                                 "department_id": u["department_id"], "is_active": "1",
                                                 "new_password": "NewPass9"})
    relogin(client, "denis")
    client.post("/logout")
    resp = login(client, "denis", "NewPass9")
    assert "Ким Денис" in resp.get_data(as_text=True)


def test_department_create_and_edit(client, app):
    login(client, "admin")
    client.post("/admin/departments", data={"code": "log", "name_kk": "Логистика бөлімі",
                                            "name_ru": "Отдел логистики"})
    with app.app_context():
        d = query_one("SELECT * FROM departments WHERE code = 'LOG'")
    assert d is not None
    client.post("/admin/departments", data={"id": d["id"], "code": "LOG", "name_kk": "Логистика",
                                            "name_ru": "Логистика", "is_active": "1"})
    with app.app_context():
        assert query_one("SELECT name_ru FROM departments WHERE id = ?", (d["id"],))["name_ru"] == "Логистика"
    client.post("/admin/departments", data={"code": "IT", "name_kk": "x", "name_ru": "x"})  # дубль кода
    with app.app_context():
        assert query_one("SELECT COUNT(*) c FROM departments WHERE code = 'IT'")["c"] == 1


def test_template_create_with_validation(client, app):
    login(client, "admin")
    fields = json.dumps([{"name": "reason", "label_kk": "Себебі", "label_ru": "Причина",
                          "type": "textarea", "required": True}])
    # неизвестная подстановка {{oops}} — отказ
    client.post("/admin/templates/new", data={"code": "statement_trip", "doc_type": "statement",
                "name_kk": "Іссапар", "name_ru": "Командировка", "fields_json": fields,
                "body_kk": "", "body_ru": "Прошу {{oops}}", "is_active": "1"})
    with app.app_context():
        assert query_one("SELECT id FROM doc_templates WHERE code = 'statement_trip'") is None
    client.post("/admin/templates/new", data={"code": "statement_trip", "doc_type": "statement",
                "name_kk": "Іссапар", "name_ru": "Командировка", "fields_json": fields,
                "body_kk": "{{reason}}", "body_ru": "Прошу командировку. {{reason}}\n{{author}}", "is_active": "1"})
    with app.app_context():
        tpl = query_one("SELECT * FROM doc_templates WHERE code = 'statement_trip'")
    assert tpl is not None
    relogin(client, "denis")
    page = client.get("/documents/new").get_data(as_text=True)
    assert "Іссапар" in page or "Командировка" in page


def test_template_bad_json(client, app):
    login(client, "admin")
    client.post("/admin/templates/new", data={"code": "bad_one", "doc_type": "memo", "name_kk": "x",
                "name_ru": "x", "fields_json": "[{bad json", "body_ru": "x"})
    with app.app_context():
        assert query_one("SELECT id FROM doc_templates WHERE code = 'bad_one'") is None


# ---------- Журнал ----------

def test_audit_log_admin_and_manager_scope(client, app):
    login(client, "denis")
    relogin(client, "daniyar")
    relogin(client, "admin")
    text = client.get("/admin/audit").get_data(as_text=True)
    assert "Ким Денис Олегович" in text and "Нұрланов Данияр" in text
    relogin(client, "buh.head")                            # руководитель бухгалтерии
    text = client.get("/admin/audit").get_data(as_text=True)
    assert "Ким Денис Олегович" in text and "Нұрланов Данияр" not in text


def test_audit_filter_by_action(client):
    login(client, "nobody", "x")
    login(client, "admin")
    text = client.get("/admin/audit?action=login_failed").get_data(as_text=True)
    assert "nobody" in text


# ---------- JSON-API ----------

def test_api_requires_login(client):
    assert client.get("/api/me").status_code == 401


def test_api_endpoints(client, app):
    login(client, "buh.head")
    assert client.get("/api/me").get_json()["username"] == "buh.head"
    unread = client.get("/api/notifications/unread").get_json()
    assert unread["count"] >= 1
    docs = client.get("/api/documents?doc_type=statement").get_json()
    assert docs["total"] >= 1 and all(d["doc_type"] == "statement" for d in docs["items"])
    doc_id = docs["items"][0]["id"]
    one = client.get(f"/api/documents/{doc_id}").get_json()
    assert one["route"] and "content" in one
    tpl_id = query_tpl(app)
    assert client.get(f"/api/templates/{tpl_id}").get_json()["fields"]


def test_api_document_forbidden(client, app):
    doc_id = doc_id_by_reg(app, "ОТЧ-")
    login(client, "denis")
    assert client.get(f"/api/documents/{doc_id}").status_code == 403


def query_tpl(app):
    with app.app_context():
        return query_all("SELECT id FROM doc_templates")[0]["id"]
