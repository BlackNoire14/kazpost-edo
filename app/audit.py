"""Журнал действий пользователей."""
from flask import g, has_request_context, request

from .db import execute


def log_action(action, object_type=None, object_id=None, details=None, user_id=None):
    """Записывает действие в audit_log. Пример: log_action('doc_create', 'document', 15)."""
    if user_id is None and has_request_context() and g.get("user"):
        user_id = g.user["id"]
    ip = request.remote_addr if has_request_context() else None
    execute(
        "INSERT INTO audit_log (user_id, action, object_type, object_id, details, ip_address)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, action, object_type, object_id, details, ip))
