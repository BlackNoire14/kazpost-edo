"""Справочники системы: роли, типы и статусы документов."""

ROLES = ("employee", "manager", "admin")

# Тип документа -> префикс регистрационного номера (например, СЗ-2026/0001)
DOC_TYPES = {
    "statement": "З",    # заявление
    "memo": "СЗ",        # служебная записка
    "order": "ПР",       # приказ
    "letter": "ИСХ",     # исходящее письмо
    "report": "ОТЧ",     # отчёт
}

DOC_STATUSES = ("draft", "on_approval", "returned", "approved", "rejected", "archived")

STEP_STATUSES = ("waiting", "pending", "approved", "returned", "rejected", "cancelled")

# Цвет значка статуса в интерфейсе
STATUS_COLORS = {
    "draft": "gray",
    "on_approval": "blue",
    "returned": "orange",
    "approved": "green",
    "rejected": "red",
    "archived": "dark",
}
