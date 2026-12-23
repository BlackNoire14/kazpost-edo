"""Настройки приложения. Любой параметр можно переопределить переменной окружения."""
import os
from datetime import timedelta


class Config:
    # Секретный ключ сессий. Если не задан — генерируется и хранится в instance/secret_key
    SECRET_KEY = os.environ.get("EDO_SECRET_KEY")

    # Пути к базе и файлам; если пусто — берутся внутри папки instance/
    DATABASE = os.environ.get("EDO_DATABASE")
    UPLOAD_FOLDER = os.environ.get("EDO_UPLOAD_FOLDER")

    # Ограничение размера загружаемого файла — 10 МБ
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024
    ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "odt", "ods", "txt", "png", "jpg", "jpeg"}

    # Языки интерфейса: kk — казахский (по умолчанию), ru — русский
    LANGUAGES = ("kk", "ru")
    DEFAULT_LANG = "kk"

    # Сессия
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Защита форм от подделки межсайтовых запросов
    CSRF_ENABLED = True

    # За сколько дней до срока присылать напоминание
    DUE_SOON_DAYS = 2
    # Как часто (в секундах) проверять сроки и рассылать напоминания
    DEADLINE_CHECK_SECONDS = 300

    # Наполнять новую базу демо-данными
    DEMO_DATA = True
