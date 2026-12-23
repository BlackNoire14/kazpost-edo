"""Фабрика приложения Flask."""
import os
import secrets

from flask import Flask, render_template

from .config import Config


def _load_or_create_secret(instance_path):
    """Читает секретный ключ из instance/secret_key или создаёт новый."""
    path = os.path.join(instance_path, "secret_key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def _register_filters(app):
    """Фильтры для шаблонов: даты, размер файла, разбор JSON."""
    import json
    from datetime import date

    from .doc_service import format_date

    app.jinja_env.filters["ddmmyyyy"] = lambda v: format_date(v) if v else "—"
    app.jinja_env.filters["fromjson"] = lambda v: json.loads(v or "[]")

    def filesize(n):
        n = n or 0
        for unit in ("Б", "КБ", "МБ"):
            if n < 1024 or unit == "МБ":
                return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
            n /= 1024
    app.jinja_env.filters["filesize"] = filesize
    app.jinja_env.globals["today_iso"] = lambda: date.today().isoformat()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    if not app.config.get("DATABASE"):
        app.config["DATABASE"] = os.path.join(app.instance_path, "edo.sqlite3")
    if not app.config.get("UPLOAD_FOLDER"):
        app.config["UPLOAD_FOLDER"] = os.path.join(app.instance_path, "uploads")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_or_create_secret(app.instance_path)

    from . import admin, api, approvals, auth, db, documents, i18n, main, notifications, pdf, search, security, ui

    db.init_app(app)
    i18n.init_app(app)
    ui.init_app(app)
    security.init_app(app)

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(documents.bp)
    app.register_blueprint(approvals.bp)
    app.register_blueprint(notifications.bp)
    notifications.init_app(app)
    app.register_blueprint(search.bp)
    app.register_blueprint(pdf.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(api.bp)

    _register_filters(app)

    # На хостинге (Render) приложение стоит за прокси с HTTPS
    if os.environ.get("EDO_BEHIND_PROXY"):
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        app.config["SESSION_COOKIE_SECURE"] = True

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("errors/error.html", code=400, message_key="err_bad_request"), 400

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/error.html", code=403, message_key="err_forbidden"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/error.html", code=404, message_key="err_not_found"), 404

    @app.errorhandler(413)
    def too_large(e):
        return render_template("errors/error.html", code=413, message_key="err_too_large"), 413

    # Создаём базу при первом запуске
    with app.app_context():
        db.ensure_db()

    return app
