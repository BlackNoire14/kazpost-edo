"""Работа с базой данных SQLite (встроенный модуль sqlite3, без ORM)."""
import os
import sqlite3

import click
from flask import current_app, g


def get_db():
    """Одно соединение на запрос; строки доступны как словари: row['title']."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        # Встроенный LOWER в SQLite не понимает кириллицу — регистрируем свою функцию
        g.db.create_function("ulower", 1, lambda s: s.lower() if isinstance(s, str) else s,
                             deterministic=True)
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def query_one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def query_value(sql, args=(), default=None):
    row = get_db().execute(sql, args).fetchone()
    return row[0] if row is not None and row[0] is not None else default


def execute(sql, args=(), commit=True):
    """Выполняет изменяющий запрос и возвращает id вставленной строки."""
    db = get_db()
    cur = db.execute(sql, args)
    if commit:
        db.commit()
    return cur.lastrowid


def reset_db(with_demo=True):
    """Удаляет все таблицы и создаёт заново по schema.sql."""
    db = get_db()
    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf-8"))
    db.commit()
    if with_demo:
        from .seed import seed_demo_data
        seed_demo_data()


def ensure_db():
    """Создаёт базу, если файла ещё нет или он пустой."""
    path = current_app.config["DATABASE"]
    if os.path.exists(path):
        exists = query_one("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
        if exists:
            return
    reset_db(with_demo=current_app.config.get("DEMO_DATA", True))


@click.command("init-db")
@click.option("--empty", is_flag=True, help="без демо-данных")
def init_db_command(empty):
    """flask --app run init-db — пересоздать базу."""
    reset_db(with_demo=not empty)
    click.echo("База данных создана.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
