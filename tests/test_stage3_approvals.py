"""Тесты этапа 3: маршрут согласования, решения, отзыв, комментарии, задачи, уведомления, сроки."""
from datetime import date, timedelta

from conftest import login

from app.db import execute, query_all, query_one


def uid(app, username):
    with app.app_context():
        return query_one("SELECT id FROM users WHERE username = ?", (username,))["id"]


def new_draft(client, app, author="denis"):
    login(client, author)
    with app.app_context():
        tid = query_one("SELECT id FROM doc_templates WHERE code = 'memo_general'")["id"]
    resp = client.post(f"/documents/new/{tid}", data={
        "title": "Записка на согласование", "doc_lang": "ru", "action": "save",
        "f_addressee": "Директору", "f_subject": "Тема", "f_text": "Текст"})
    return int(resp.headers["Location"].split("/")[-1])


def send(client, doc_id, approvers, due=None):
    due = due or (date.today() + timedelta(days=3)).isoformat()
    return client.post(f"/documents/{doc_id}/send", data={"approver": approvers, "step_due": due})


def relogin(client, username):
    client.post("/logout")
    login(client, username)


def doc_row(app, doc_id):
    with app.app_context():
        return query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))


def notifs(app, username, kind=None):
    with app.app_context():
        sql = "SELECT * FROM notifications WHERE user_id = ?"
        args = [uid(app, username)]
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        return query_all(sql, args)


def test_send_registers_and_creates_route(client, app):
    doc_id = new_draft(client, app)
    resp = send(client, doc_id, [uid(app, "buh.head"), uid(app, "director")])
    assert resp.status_code == 302
    doc = doc_row(app, doc_id)
    assert doc["status"] == "on_approval" and doc["reg_number"].startswith("СЗ-")
    with app.app_context():
        steps = query_all("SELECT status FROM approval_steps WHERE document_id = ? ORDER BY step_order",
                          (doc_id,))
    assert [s["status"] for s in steps] == ["pending", "waiting"]
    assert len(notifs(app, "buh.head", "new_task")) == 2      # одна демо + новая
    assert client.get(f"/documents/{doc_id}/edit").status_code == 403   # на согласовании править нельзя


def test_send_requires_approver(client, app):
    doc_id = new_draft(client, app)
    resp = send(client, doc_id, [])
    assert resp.status_code == 200
    assert doc_row(app, doc_id)["status"] == "draft"


def test_employee_cannot_be_approver(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "daniyar")])              # не руководитель — игнорируется
    assert doc_row(app, doc_id)["status"] == "draft"


def test_full_sequential_approval(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head"), uid(app, "director")])

    relogin(client, "director")                                # не его очередь
    assert client.post(f"/documents/{doc_id}/decision", data={"action": "approve"}).status_code == 403

    relogin(client, "buh.head")
    page = client.get(f"/documents/{doc_id}").get_data(as_text=True)
    assert 'id="decision"' in page                            # панель решения видна согласующему
    client.post(f"/documents/{doc_id}/decision", data={"action": "approve", "comment": "Согласна"})
    assert doc_row(app, doc_id)["status"] == "on_approval"
    assert any(n["document_id"] == doc_id for n in notifs(app, "director", "new_task"))

    relogin(client, "director")
    client.post(f"/documents/{doc_id}/decision", data={"action": "approve"})
    assert doc_row(app, doc_id)["status"] == "approved"
    assert any(n["document_id"] == doc_id for n in notifs(app, "denis", "approved"))
    with app.app_context():
        hist = [h["action"] for h in query_all(
            "SELECT action FROM document_history WHERE document_id = ? ORDER BY id", (doc_id,))]
    assert hist == ["created", "registered", "sent", "approved", "approved"]


def test_return_requires_comment_and_allows_resend(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head"), uid(app, "director")])
    relogin(client, "buh.head")
    client.post(f"/documents/{doc_id}/decision", data={"action": "return"})
    assert doc_row(app, doc_id)["status"] == "on_approval"           # без комментария — нельзя
    client.post(f"/documents/{doc_id}/decision", data={"action": "return", "comment": "Исправьте тему"})
    doc = doc_row(app, doc_id)
    assert doc["status"] == "returned"
    with app.app_context():
        st = [s["status"] for s in query_all(
            "SELECT status FROM approval_steps WHERE document_id = ? ORDER BY step_order", (doc_id,))]
    assert st == ["returned", "cancelled"]

    relogin(client, "denis")
    assert "Исправьте тему" in client.get("/tasks").get_data(as_text=True)
    client.post(f"/documents/{doc_id}/edit", data={
        "title": "Записка на согласование", "doc_lang": "ru", "action": "save",
        "f_addressee": "Директору", "f_subject": "Новая тема", "f_text": "Текст"})
    send(client, doc_id, [uid(app, "buh.head")])
    doc2 = doc_row(app, doc_id)
    assert doc2["status"] == "on_approval" and doc2["reg_number"] == doc["reg_number"]   # номер тот же
    with app.app_context():
        assert query_one("SELECT MAX(round) r FROM approval_steps WHERE document_id = ?", (doc_id,))["r"] == 2


def test_reject_is_final(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head")])
    relogin(client, "buh.head")
    client.post(f"/documents/{doc_id}/decision", data={"action": "reject", "comment": "Не нужно"})
    assert doc_row(app, doc_id)["status"] == "rejected"
    relogin(client, "denis")
    assert client.get(f"/documents/{doc_id}/edit").status_code == 403
    assert client.get(f"/documents/{doc_id}/send").status_code == 403
    assert notifs(app, "denis", "rejected")


def test_withdraw(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head")])
    assert client.post(f"/documents/{doc_id}/withdraw").status_code == 302
    assert doc_row(app, doc_id)["status"] == "draft"
    assert any(n["document_id"] == doc_id for n in notifs(app, "buh.head", "info"))


def test_comment_notifies_participants(client, app):
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head")])
    relogin(client, "buh.head")
    client.post(f"/documents/{doc_id}/comments", data={"text": "Приложите смету"})
    assert any("Приложите смету" in (n["message"] or "") for n in notifs(app, "denis", "comment"))
    assert "Приложите смету" in client.get(f"/documents/{doc_id}").get_data(as_text=True)


def test_outsider_cannot_comment(client, app):
    doc_id = new_draft(client, app)
    relogin(client, "daniyar")
    assert client.post(f"/documents/{doc_id}/comments", data={"text": "x"}).status_code == 403


def test_deadline_reminders(client, app):
    from app.notifications import check_deadlines
    doc_id = new_draft(client, app)
    send(client, doc_id, [uid(app, "buh.head")], due=(date.today() + timedelta(days=1)).isoformat())
    with app.app_context():
        check_deadlines()
        check_deadlines()                                     # повторно не дублирует
        soon = query_all("SELECT * FROM notifications WHERE kind = 'due_soon' AND document_id = ?", (doc_id,))
        assert len(soon) == 1
        execute("UPDATE approval_steps SET due_date = ? WHERE document_id = ?",
                ((date.today() - timedelta(days=1)).isoformat(), doc_id))
        check_deadlines()
        assert query_all("SELECT * FROM notifications WHERE kind = 'overdue' AND document_id = ?", (doc_id,))


def test_notifications_page_and_mark_read(client, app):
    login(client, "buh.head")
    text = client.get("/notifications").get_data(as_text=True)
    assert "Заявление на отпуск" in text
    n = notifs(app, "buh.head")[0]
    resp = client.post(f"/notifications/{n['id']}/open")
    assert f"/documents/{n['document_id']}" in resp.headers["Location"]
    client.post("/notifications/read-all")
    assert all(x["is_read"] for x in notifs(app, "buh.head"))


def test_tasks_page(client):
    login(client, "director")
    text = client.get("/tasks").get_data(as_text=True)
    assert "Ответ на запрос о сроках доставки" in text
