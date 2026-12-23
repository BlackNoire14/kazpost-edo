"""Точка входа: запуск учебного веб-приложения СЭД.

    python run.py            — запустить сервер (база создаётся автоматически)
    python run.py --reset    — пересоздать базу с демо-данными и запустить
    python run.py --host 0.0.0.0 --port 8080  — открыть доступ по локальной сети
"""
import argparse

from app import create_app
from app.db import reset_db

app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="СЭД АО «Казпочта» (учебный проект)")
    parser.add_argument("--reset", action="store_true", help="пересоздать базу данных с демо-данными")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--debug", action="store_true", help="режим отладки")
    args = parser.parse_args()

    if args.reset:
        with app.app_context():
            reset_db(with_demo=True)
        print("База данных пересоздана с демо-данными.")

    print(f"Откройте в браузере: http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=args.debug)
