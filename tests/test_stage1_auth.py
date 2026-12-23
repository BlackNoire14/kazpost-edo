"""Тесты этапа 1: вход, регистрация, права, язык, защита форм."""
from conftest import login

from app import create_app


def test_guest_redirected_to_login(client):
    resp = client.get("/dashboard")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_login_ok_and_dashboard(client):
    resp = login(client, "aigerim")
    text = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Ахметова Айгерім" in text
    assert "Жеке кабинет" in text            # казахский интерфейс по умолчанию у пользователя kk


def test_login_wrong_password(client):
    resp = login(client, "aigerim", "wrong")
    assert "Логин немесе құпиясөз қате" in resp.get_data(as_text=True)


def test_login_writes_audit_log(app, client):
    login(client, "denis")
    client.post("/logout")
    login(client, "nobody", "x")
    with app.app_context():
        from app.db import query_all
        actions = [r["action"] for r in query_all("SELECT action FROM audit_log")]
    assert "login" in actions and "login_failed" in actions


def test_language_switch(client):
    login(client, "aigerim")
    resp = client.get("/lang/ru?next=/dashboard", follow_redirects=True)
    assert "Личный кабинет" in resp.get_data(as_text=True)
    resp = client.get("/lang/kk?next=/dashboard", follow_redirects=True)
    assert "Жеке кабинет" in resp.get_data(as_text=True)


def test_open_redirect_blocked(client):
    resp = client.get("/lang/ru?next=https://evil.example")
    assert "evil" not in resp.headers["Location"]


def test_register_new_employee(app, client):
    resp = client.post("/register", data={
        "username": "new.user", "full_name": "Тестов Тест", "email": "t@test.kz",
        "position": "Оператор", "department_id": "2", "password": "secret1", "password2": "secret1",
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        from app.db import query_one
        user = query_one("SELECT * FROM users WHERE username = 'new.user'")
    assert user is not None and user["role"] == "employee"
    assert user["password_hash"] != "secret1"      # пароль хранится только в виде хеша
    assert "Тестов Тест" in login(client, "new.user", "secret1").get_data(as_text=True)


def test_register_validation(client):
    resp = client.post("/register", data={
        "username": "ab", "full_name": "X", "department_id": "1",
        "password": "123", "password2": "456",
    }, follow_redirects=True)
    text = resp.get_data(as_text=True)
    assert "6" in text and ("сәйкес" in text or "совпадают" in text)


def test_register_duplicate_username(client):
    resp = client.post("/register", data={
        "username": "ADMIN", "full_name": "X", "department_id": "1",
        "password": "secret1", "password2": "secret1",
    }, follow_redirects=True)
    text = resp.get_data(as_text=True)
    assert "бос емес" in text or "занят" in text


def test_blocked_user_cannot_login(app, client):
    with app.app_context():
        from app.db import execute
        execute("UPDATE users SET is_active = 0 WHERE username = 'daniyar'")
    resp = login(client, "daniyar")
    assert "бұғатталған" in resp.get_data(as_text=True)


def test_logout_requires_post(client):
    login(client, "denis")
    assert client.get("/logout").status_code == 405
    resp = client.post("/logout", follow_redirects=True)
    assert "/login" in resp.request.path


def test_csrf_protection(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "t", "DATABASE": str(tmp_path / "c.db"),
                      "UPLOAD_FOLDER": str(tmp_path / "u"), "CSRF_ENABLED": True})
    client = app.test_client()
    resp = client.post("/login", data={"username": "admin", "password": "Demo123"})
    assert resp.status_code == 400                   # без токена — отказ
    client.get("/login")
    with client.session_transaction() as s:
        token = s["_csrf"]
    resp = client.post("/login", data={"username": "admin", "password": "Demo123",
                                       "csrf_token": token})
    assert resp.status_code == 302                   # с токеном — вход выполнен


def test_roles_required_decorator(app):
    from app.auth import roles_required

    @app.route("/_admin_only")
    @roles_required("admin")
    def _admin_only():
        return "ok"

    client = app.test_client()
    login(client, "denis")
    assert client.get("/_admin_only").status_code == 403
    client.post("/logout")
    login(client, "admin")
    assert client.get("/_admin_only").get_data(as_text=True) == "ok"
