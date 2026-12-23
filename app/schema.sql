-- Схема базы данных СЭД (SQLite). Создаётся целиком на первом этапе,
-- чтобы следующие этапы только добавляли код, а не меняли таблицы.
PRAGMA foreign_keys = OFF;

DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS notifications;
DROP TABLE IF EXISTS comments;
DROP TABLE IF EXISTS approval_steps;
DROP TABLE IF EXISTS attachments;
DROP TABLE IF EXISTS document_history;
DROP TABLE IF EXISTS document_versions;
DROP TABLE IF EXISTS documents;
DROP TABLE IF EXISTS reg_counters;
DROP TABLE IF EXISTS doc_templates;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS departments;

-- Подразделения
CREATE TABLE departments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE,
    name_kk     TEXT    NOT NULL,
    name_ru     TEXT    NOT NULL,
    head_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,  -- руководитель подразделения
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Пользователи (сотрудник / руководитель / администратор)
CREATE TABLE users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    username       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash  TEXT    NOT NULL,
    full_name      TEXT    NOT NULL,
    email          TEXT,
    position       TEXT,
    department_id  INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    role           TEXT    NOT NULL DEFAULT 'employee'
                   CHECK (role IN ('employee', 'manager', 'admin')),
    lang           TEXT    NOT NULL DEFAULT 'kk' CHECK (lang IN ('kk', 'ru')),
    is_active      INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    last_login_at  TEXT
);

-- Шаблоны документов: список полей (JSON) и текст с подстановками {{поле}}
CREATE TABLE doc_templates (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT    NOT NULL UNIQUE,
    doc_type     TEXT    NOT NULL
                 CHECK (doc_type IN ('statement', 'memo', 'order', 'letter', 'report')),
    name_kk      TEXT    NOT NULL,
    name_ru      TEXT    NOT NULL,
    fields_json  TEXT    NOT NULL DEFAULT '[]',
    body_kk      TEXT    NOT NULL DEFAULT '',
    body_ru      TEXT    NOT NULL DEFAULT '',
    is_active    INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Счётчики регистрационных номеров по типу документа и году
CREATE TABLE reg_counters (
    doc_type     TEXT    NOT NULL,
    year         INTEGER NOT NULL,
    last_number  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (doc_type, year)
);

-- Документы
CREATE TABLE documents (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    reg_number     TEXT    UNIQUE,                 -- присваивается при отправке на согласование
    doc_type       TEXT    NOT NULL
                   CHECK (doc_type IN ('statement', 'memo', 'order', 'letter', 'report')),
    template_id    INTEGER REFERENCES doc_templates(id) ON DELETE SET NULL,
    title          TEXT    NOT NULL,
    content        TEXT    NOT NULL DEFAULT '',
    field_values   TEXT    NOT NULL DEFAULT '{}',  -- значения полей шаблона (JSON)
    lang           TEXT    NOT NULL DEFAULT 'ru' CHECK (lang IN ('kk', 'ru')),
    author_id      INTEGER NOT NULL REFERENCES users(id),
    department_id  INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    status         TEXT    NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'on_approval', 'returned', 'approved', 'rejected', 'archived')),
    due_date       TEXT,                           -- срок исполнения (ГГГГ-ММ-ДД)
    version        INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    registered_at  TEXT,
    archived_at    TEXT
);
CREATE INDEX idx_documents_author ON documents(author_id);
CREATE INDEX idx_documents_status ON documents(status);
CREATE INDEX idx_documents_type   ON documents(doc_type);
CREATE INDEX idx_documents_dep    ON documents(department_id);
CREATE INDEX idx_documents_date   ON documents(created_at);

-- Версии текста документа (история изменений содержимого)
CREATE TABLE document_versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id   INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version       INTEGER NOT NULL,
    title         TEXT    NOT NULL,
    content       TEXT    NOT NULL,
    field_values  TEXT    NOT NULL DEFAULT '{}',
    changed_by    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (document_id, version)
);

-- События жизненного цикла документа (создан, изменён, отправлен, согласован ...)
CREATE TABLE document_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action       TEXT    NOT NULL,
    details      TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_history_doc ON document_history(document_id);

-- Прикреплённые файлы (сами файлы лежат в instance/uploads под случайным именем)
CREATE TABLE attachments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id    INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    original_name  TEXT    NOT NULL,
    stored_name    TEXT    NOT NULL UNIQUE,
    mime_type      TEXT,
    size_bytes     INTEGER NOT NULL DEFAULT 0,
    uploaded_by    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    uploaded_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Маршрут согласования: последовательные шаги, round — номер круга после доработки
CREATE TABLE approval_steps (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    round        INTEGER NOT NULL DEFAULT 1,
    step_order   INTEGER NOT NULL,
    approver_id  INTEGER NOT NULL REFERENCES users(id),
    status       TEXT    NOT NULL DEFAULT 'waiting'
                 CHECK (status IN ('waiting', 'pending', 'approved', 'returned', 'rejected', 'cancelled')),
    comment      TEXT,
    due_date     TEXT,
    assigned_at  TEXT,
    decided_at   TEXT,
    UNIQUE (document_id, round, step_order)
);
CREATE INDEX idx_steps_approver ON approval_steps(approver_id, status);

-- Комментарии к документу
CREATE TABLE comments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    text         TEXT    NOT NULL,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Уведомления пользователю
CREATE TABLE notifications (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind         TEXT    NOT NULL
                 CHECK (kind IN ('new_task', 'comment', 'due_soon', 'overdue',
                                 'approved', 'returned', 'rejected', 'info')),
    document_id  INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    message      TEXT,
    is_read      INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_notifications_user ON notifications(user_id, is_read);

-- Журнал действий пользователей
CREATE TABLE audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action       TEXT    NOT NULL,
    object_type  TEXT,
    object_id    INTEGER,
    details      TEXT,
    ip_address   TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_audit_date ON audit_log(created_at);

PRAGMA foreign_keys = ON;
