"""Тесты этапа 2: шаблоны, черновики, правка, версии, файлы, номера, права доступа."""
import io

from conftest import login

from app.db import query_all, query_one


def _memo_tpl_id(app):
    with app.app_context():
        return query_one("SELECT id FROM doc_templates WHERE code = 'memo_general'")["id"]


def _create_memo(client, app, title="Тестовая записка"):
    tid = _memo_tpl_id(app)
    resp = client.post(f"/documents/new/{tid}", data={
        "title": title, "doc_lang": "ru", "action": "save",
        "f_addressee": "Директору", "f_subject": "Проверка", "f_text": "Текст записки",
    })
    assert resp.status_code == 302
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def test_choose_template_page(client):
    login(client, "aigerim")
    text = client.get("/documents/new").get_data(as_text=True)
    assert "Қызметтік жазба" in text and "Еңбек демалысы туралы өтініш" in text


def test_create_from_template_fills_text(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    with app.app_context():
        doc = query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))
        assert doc["status"] == "draft" and doc["reg_number"] is None
        assert "СЛУЖЕБНАЯ ЗАПИСКА" in doc["content"] and "Текст записки" in doc["content"]
        assert "Ким Денис Олегович" in doc["content"]           # системная подстановка {{author}}
        assert query_one("SELECT COUNT(*) c FROM document_versions WHERE document_id = ?",
                         (doc_id,))["c"] == 1
        actions = [r["action"] for r in query_all("SELECT action FROM audit_log")]
        assert "doc_create" in actions


def test_required_fields_checked(client, app):
    login(client, "denis")
    tid = _memo_tpl_id(app)
    resp = client.post(f"/documents/new/{tid}", data={"title": "X", "action": "save", "f_addressee": "A"})
    assert resp.status_code == 200
    assert "Проверьте поля" in resp.get_data(as_text=True) or "Өрістерді" in resp.get_data(as_text=True)


def test_preview_does_not_save(client, app):
    login(client, "denis")
    tid = _memo_tpl_id(app)
    with app.app_context():
        before = query_one("SELECT COUNT(*) c FROM documents")["c"]
    resp = client.post(f"/documents/new/{tid}", data={
        "title": "Пред", "doc_lang": "ru", "action": "preview",
        "f_addressee": "Кому-то", "f_subject": "Тема", "f_text": "Абзац предпросмотра"})
    assert "Абзац предпросмотра" in resp.get_data(as_text=True)
    with app.app_context():
        assert query_one("SELECT COUNT(*) c FROM documents")["c"] == before


def test_free_document(client, app):
    login(client, "aigerim")
    resp = client.post("/documents/new/free", data={
        "title": "Свободный", "doc_type": "letter", "content": "Произвольный текст", "action": "save"})
    assert resp.status_code == 302


def test_edit_creates_version_and_history(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    resp = client.post(f"/documents/{doc_id}/edit", data={
        "title": "Новое название", "doc_lang": "ru", "action": "save",
        "f_addressee": "Директору", "f_subject": "Проверка", "f_text": "Изменённый текст"})
    assert resp.status_code == 302
    with app.app_context():
        doc = query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))
        assert doc["version"] == 2 and "Изменённый текст" in doc["content"]
        vers = query_all("SELECT version, content FROM document_versions WHERE document_id = ?"
                         " ORDER BY version", (doc_id,))
        assert [v["version"] for v in vers] == [1, 2] and "Текст записки" in vers[0]["content"]
        hist = [h["action"] for h in query_all(
            "SELECT action FROM document_history WHERE document_id = ?", (doc_id,))]
        assert hist == ["created", "edited"]
    assert client.get(f"/documents/{doc_id}/versions/1").status_code == 200


def test_other_user_cannot_view_or_edit(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    client.post("/logout")
    login(client, "daniyar")
    assert client.get(f"/documents/{doc_id}").status_code == 403
    assert client.get(f"/documents/{doc_id}/edit").status_code == 403


def test_admin_and_department_manager_can_view(client, app):
    login(client, "denis")                                   # бухгалтерия
    doc_id = _create_memo(client, app)
    client.post("/logout")
    login(client, "buh.head")                                # руководитель бухгалтерии
    assert client.get(f"/documents/{doc_id}").status_code == 200
    assert client.get(f"/documents/{doc_id}/edit").status_code == 403   # но не правит
    client.post("/logout")
    login(client, "admin")
    assert client.get(f"/documents/{doc_id}").status_code == 200


def test_upload_download_delete_attachment(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    resp = client.post(f"/documents/{doc_id}/attachments", data={
        "file": (io.BytesIO(b"hello"), "Смета 2026.txt")}, content_type="multipart/form-data")
    assert resp.status_code == 302
    with app.app_context():
        att = query_one("SELECT * FROM attachments WHERE document_id = ?", (doc_id,))
    assert att["original_name"] == "Смета 2026.txt" and att["size_bytes"] == 5
    dl = client.get(f"/documents/attachments/{att['id']}")
    assert dl.status_code == 200 and dl.data == b"hello"
    assert client.post(f"/documents/attachments/{att['id']}/delete").status_code == 302
    with app.app_context():
        assert query_one("SELECT COUNT(*) c FROM attachments")["c"] == 0


def test_forbidden_file_type(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    client.post(f"/documents/{doc_id}/attachments", data={
        "file": (io.BytesIO(b"MZ"), "virus.exe")}, content_type="multipart/form-data")
    with app.app_context():
        assert query_one("SELECT COUNT(*) c FROM attachments")["c"] == 0


def test_delete_draft(client, app):
    login(client, "denis")
    doc_id = _create_memo(client, app)
    assert client.post(f"/documents/{doc_id}/delete").status_code == 302
    assert client.get(f"/documents/{doc_id}").status_code == 404


def test_registered_document_cannot_be_deleted(client, app):
    login(client, "hr.head")                    # демо-приказ возвращён на доработку и уже имеет номер
    with app.app_context():
        doc = query_one("SELECT id FROM documents WHERE reg_number LIKE 'ПР-%'")
    assert client.get(f"/documents/{doc['id']}/edit").status_code == 200
    assert client.post(f"/documents/{doc['id']}/delete").status_code == 403


def test_reg_numbers_sequence(app):
    from app.doc_service import next_reg_number
    with app.app_context():
        a = next_reg_number("memo", 2030, commit=True)
        b = next_reg_number("memo", 2030, commit=True)
        c = next_reg_number("order", 2030, commit=True)
    assert (a, b, c) == ("СЗ-2030/0001", "СЗ-2030/0002", "ПР-2030/0001")


def test_lists(client):
    login(client, "buh.head")
    text = client.get("/documents/incoming").get_data(as_text=True)
    assert "Заявление на отпуск" in text
    login(client, "denis")


def test_drafts_list(client):
    login(client, "aigerim")
    text = client.get("/documents/drafts").get_data(as_text=True)
    assert "Кеңсе тауарларын" in text
