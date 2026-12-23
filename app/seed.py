"""Демо-данные. Все подразделения, сотрудники и документы вымышлены."""
import json
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from .db import execute, get_db, query_one, query_value

DEMO_PASSWORD = "Demo123"

DEPARTMENTS = [
    # code, name_kk, name_ru
    ("ADM", "Басқару аппараты", "Аппарат управления"),
    ("KAN", "Кеңсе", "Канцелярия"),
    ("BUH", "Бухгалтерия", "Бухгалтерия"),
    ("HR", "Персоналды басқару бөлімі", "Отдел управления персоналом"),
    ("IT", "Ақпараттық технологиялар бөлімі", "Отдел информационных технологий"),
    ("OPS1", "№1 пошта байланысы бөлімшесі", "Отделение почтовой связи №1"),
]

USERS = [
    # username, full_name, position, department code, role, lang
    ("admin", "Сейітов Арман Болатұлы", "Жүйелік әкімші", "IT", "admin", "kk"),
    ("director", "Жақсыбеков Ерлан Маратұлы", "Филиал директоры", "ADM", "manager", "kk"),
    ("hr.head", "Омарова Гүлнар Сағатқызы", "Начальник отдела персонала", "HR", "manager", "ru"),
    ("buh.head", "Петренко Ольга Викторовна", "Главный бухгалтер", "BUH", "manager", "ru"),
    ("aigerim", "Ахметова Айгерім Бекқызы", "Кеңсе маманы", "KAN", "employee", "kk"),
    ("denis", "Ким Денис Олегович", "Бухгалтер", "BUH", "employee", "ru"),
    ("daniyar", "Нұрланов Данияр Асқарұлы", "Байланыс операторы", "OPS1", "employee", "kk"),
]

# Руководители подразделений
HEADS = {"ADM": "director", "HR": "hr.head", "BUH": "buh.head", "KAN": "director",
         "IT": "director", "OPS1": "director"}


def _f(name, kk, ru, ftype="text", required=True):
    return {"name": name, "label_kk": kk, "label_ru": ru, "type": ftype, "required": required}


# Системные подстановки, доступные в любом шаблоне:
# {{author}}, {{position}}, {{department}}, {{today}}, {{reg_number}}
TEMPLATES = [
    {
        "code": "statement_leave",
        "doc_type": "statement",
        "name_kk": "Еңбек демалысы туралы өтініш",
        "name_ru": "Заявление на трудовой отпуск",
        "fields": [
            _f("addressee", "Кімге", "Кому"),
            _f("date_from", "Басталу күні", "Дата начала", "date"),
            _f("days", "Күн саны", "Количество дней", "number"),
            _f("note", "Қосымша", "Дополнительно", "textarea", False),
        ],
        "body_kk": "{{addressee}}\n{{department}} {{position}}\n{{author}}\n\nӨТІНІШ\n\n"
                   "{{date_from}} бастап {{days}} күнтізбелік күнге жыл сайынғы ақылы еңбек "
                   "демалысын беруіңізді сұраймын.\n{{note}}\n\n{{today}}        ________ {{author}}",
        "body_ru": "{{addressee}}\n{{position}}, {{department}}\n{{author}}\n\nЗАЯВЛЕНИЕ\n\n"
                   "Прошу предоставить мне ежегодный оплачиваемый трудовой отпуск с {{date_from}} "
                   "продолжительностью {{days}} календарных дней.\n{{note}}\n\n"
                   "{{today}}        ________ {{author}}",
    },
    {
        "code": "memo_general",
        "doc_type": "memo",
        "name_kk": "Қызметтік жазба",
        "name_ru": "Служебная записка",
        "fields": [
            _f("addressee", "Кімге", "Кому"),
            _f("subject", "Тақырыбы", "Тема"),
            _f("text", "Мәтіні", "Текст", "textarea"),
        ],
        "body_kk": "{{addressee}}\n\nҚЫЗМЕТТІК ЖАЗБА\nТақырыбы: {{subject}}\n\n{{text}}\n\n"
                   "{{position}}, {{department}}\n{{author}}\n{{today}}",
        "body_ru": "{{addressee}}\n\nСЛУЖЕБНАЯ ЗАПИСКА\nТема: {{subject}}\n\n{{text}}\n\n"
                   "{{position}}, {{department}}\n{{author}}\n{{today}}",
    },
    {
        "code": "order_general",
        "doc_type": "order",
        "name_kk": "Бұйрық (негізгі қызмет бойынша)",
        "name_ru": "Приказ по основной деятельности",
        "fields": [
            _f("subject", "Бұйрық тақырыбы", "О чём приказ"),
            _f("basis", "Негіздеме", "Основание", "textarea"),
            _f("orders", "Бұйырамын (тармақтар)", "Приказываю (пункты)", "textarea"),
            _f("responsible", "Орындалуын бақылау", "Контроль исполнения возложить на"),
        ],
        "body_kk": "БҰЙРЫҚ № {{reg_number}}\n{{today}}\n\n{{subject}} туралы\n\n{{basis}}\n\n"
                   "БҰЙЫРАМЫН:\n{{orders}}\n\nБұйрықтың орындалуын бақылау {{responsible}} "
                   "жүктелсін.\n\nДиректор ________",
        "body_ru": "ПРИКАЗ № {{reg_number}}\n{{today}}\n\nО {{subject}}\n\n{{basis}}\n\n"
                   "ПРИКАЗЫВАЮ:\n{{orders}}\n\nКонтроль за исполнением приказа возложить на "
                   "{{responsible}}.\n\nДиректор ________",
    },
    {
        "code": "letter_outgoing",
        "doc_type": "letter",
        "name_kk": "Шығыс хат",
        "name_ru": "Исходящее письмо",
        "fields": [
            _f("recipient_org", "Алушы ұйым", "Организация-получатель"),
            _f("recipient", "Алушы (лауазымы, аты-жөні)", "Получатель (должность, ФИО)"),
            _f("subject", "Хат тақырыбы", "Тема письма"),
            _f("text", "Хат мәтіні", "Текст письма", "textarea"),
        ],
        "body_kk": "Шығ. № {{reg_number}}, {{today}}\n\n{{recipient_org}}\n{{recipient}}\n\n"
                   "{{subject}} туралы\n\n{{text}}\n\nҚұрметпен,\n{{position}}\n{{author}}",
        "body_ru": "Исх. № {{reg_number}} от {{today}}\n\n{{recipient_org}}\n{{recipient}}\n\n"
                   "О {{subject}}\n\n{{text}}\n\nС уважением,\n{{position}}\n{{author}}",
    },
    {
        "code": "report_period",
        "doc_type": "report",
        "name_kk": "Атқарылған жұмыс туралы есеп",
        "name_ru": "Отчёт о проделанной работе",
        "fields": [
            _f("period", "Есептік кезең", "Отчётный период"),
            _f("done", "Атқарылған жұмыстар", "Выполненные работы", "textarea"),
            _f("problems", "Мәселелер", "Проблемы", "textarea", False),
            _f("plans", "Келесі кезеңге жоспар", "План на следующий период", "textarea", False),
        ],
        "body_kk": "ЕСЕП\n{{period}} кезеңінде атқарылған жұмыс туралы\n{{department}}\n\n"
                   "1. Атқарылған жұмыстар:\n{{done}}\n\n2. Мәселелер:\n{{problems}}\n\n"
                   "3. Жоспар:\n{{plans}}\n\n{{position}} ________ {{author}}\n{{today}}",
        "body_ru": "ОТЧЁТ\nо проделанной работе за {{period}}\n{{department}}\n\n"
                   "1. Выполненные работы:\n{{done}}\n\n2. Проблемы:\n{{problems}}\n\n"
                   "3. План на следующий период:\n{{plans}}\n\n{{position}} ________ {{author}}\n{{today}}",
    },
]


def seed_demo_data():
    db = get_db()
    dep_ids = {}
    for code, kk, ru in DEPARTMENTS:
        dep_ids[code] = execute(
            "INSERT INTO departments (code, name_kk, name_ru) VALUES (?, ?, ?)",
            (code, kk, ru), commit=False)

    pw_hash = generate_password_hash(DEMO_PASSWORD)
    user_ids = {}
    for username, full_name, position, dep, role, lang in USERS:
        user_ids[username] = execute(
            "INSERT INTO users (username, password_hash, full_name, email, position,"
            " department_id, role, lang) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (username, pw_hash, full_name, f"{username}@demo-post.kz", position,
             dep_ids[dep], role, lang), commit=False)

    for dep, head in HEADS.items():
        db.execute("UPDATE departments SET head_id = ? WHERE id = ?", (user_ids[head], dep_ids[dep]))

    for t in TEMPLATES:
        execute(
            "INSERT INTO doc_templates (code, doc_type, name_kk, name_ru, fields_json, body_kk, body_ru)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (t["code"], t["doc_type"], t["name_kk"], t["name_ru"],
             json.dumps(t["fields"], ensure_ascii=False), t["body_kk"], t["body_ru"]),
            commit=False)

    db.commit()
    seed_demo_documents()
    return query_value("SELECT COUNT(*) FROM users")


# Демо-документы: (автор, код шаблона, язык, заголовок, поля, статус, маршрут, срок в днях)
# маршрут: [(согласующий, статус шага, комментарий)]
DEMO_DOCS = [
    ("aigerim", "memo_general", "kk", "Кеңсе тауарларын сатып алу туралы",
     {"addressee": "Филиал директоры Е. М. Жақсыбековке",
      "subject": "Кеңсе тауарларын сатып алу",
      "text": "Кеңсе жұмысын қамтамасыз ету үшін А4 қағазын (20 бума) және принтер картридждерін "
              "(4 дана) сатып алуға рұқсат беруіңізді сұраймын."},
     "draft", [], 5),
    ("denis", "statement_leave", "ru", "Заявление на отпуск — Ким Д. О.",
     {"addressee": "Главному бухгалтеру Петренко О. В.", "date_from": "2026-12-14", "days": "14"},
     "on_approval", [("buh.head", "pending", None)], 3),
    ("aigerim", "letter_outgoing", "ru", "Ответ на запрос о сроках доставки",
     {"recipient_org": "ТОО «Пример-Логистик»", "recipient": "Директору Сидорову А. А.",
      "subject": "сроках доставки отправлений",
      "text": "Сообщаем, что срок доставки внутренних отправлений составляет от 3 до 5 рабочих дней."},
     "on_approval", [("director", "pending", None)], 1),
    ("daniyar", "report_period", "kk", "Қараша айындағы жұмыс туралы есеп",
     {"period": "2026 жылғы қараша", "done": "Сәлемдемелерді қабылдау және беру: 1 240 дана.\n"
      "Зейнетақы төлемдері уақытында жүргізілді.",
      "problems": "Терминалдың бірі жиі істен шығады.", "plans": "Терминалды ауыстыруға өтінім беру."},
     "approved", [("director", "approved", "Жақсы жұмыс, рахмет.")], None),
    ("hr.head", "order_general", "ru", "Приказ о премировании операторов ОПС №1",
     {"subject": "премировании операторов", "basis": "По итогам работы за III квартал 2026 года.",
      "orders": "1. Выплатить премию операторам ОПС №1 в размере 20% оклада.\n"
                "2. Бухгалтерии произвести начисление до 25.12.2026.",
      "responsible": "начальника отдела персонала Омарову Г. С"},
     "returned", [("director", "returned", "Уточните список сотрудников и основание.")], 7),
    ("denis", "memo_general", "ru", "О замене кассового аппарата",
     {"addressee": "Главному бухгалтеру Петренко О. В.", "subject": "Замена кассового аппарата",
      "text": "Прошу рассмотреть возможность замены кассового аппарата в ОПС №1."},
     "rejected", [("buh.head", "rejected", "Замена запланирована на следующий год.")], None),
]


def seed_demo_documents():
    from . import doc_service as ds
    from .notifications import notify

    db = get_db()
    for author_name, tpl_code, lang, title, values, status, route, due_days in DEMO_DOCS:
        author = query_one("SELECT * FROM users WHERE username = ?", (author_name,))
        tpl = query_one("SELECT * FROM doc_templates WHERE code = ?", (tpl_code,))
        due = (date.today() + timedelta(days=due_days)).isoformat() if due_days else None
        content = ds.build_content(tpl, values, author, lang)
        doc_id = ds.create_document(author, tpl["doc_type"], title, content, tpl["id"], values,
                                    lang, due, status="draft", commit=False)
        if status != "draft":
            ds.register_document(doc_id, author["id"], commit=False)
            ds.add_history(doc_id, author["id"], "sent", None, commit=False)
            for order, (approver_name, step_status, comment) in enumerate(route, start=1):
                approver = query_one("SELECT id FROM users WHERE username = ?", (approver_name,))
                decided = None if step_status == "pending" else "datetime('now','localtime')"
                db.execute(
                    "INSERT INTO approval_steps (document_id, round, step_order, approver_id, status,"
                    " comment, due_date, assigned_at, decided_at)"
                    " VALUES (?, 1, ?, ?, ?, ?, ?, datetime('now','localtime'), "
                    + (decided or "NULL") + ")",
                    (doc_id, order, approver["id"], step_status, comment, due))
                if step_status == "pending":
                    notify(approver["id"], "new_task", doc_id, due, commit=False)
                else:
                    ds.add_history(doc_id, approver["id"], step_status, comment, commit=False)
            db.execute("UPDATE documents SET status = ? WHERE id = ?", (status, doc_id))
            if status in ("approved", "returned", "rejected"):
                notify(author["id"], status, doc_id, route[-1][2], commit=False)
    # демо-комментарий к заявлению на отпуск
    doc = query_one("SELECT id FROM documents WHERE reg_number LIKE 'З-%'")
    buh = query_one("SELECT id FROM users WHERE username = 'buh.head'")
    denis = query_one("SELECT id FROM users WHERE username = 'denis'")
    if doc:
        text = "Денис, проверьте, пожалуйста, график отпусков отдела на декабрь."
        db.execute("INSERT INTO comments (document_id, user_id, text) VALUES (?, ?, ?)",
                   (doc["id"], buh["id"], text))
        notify(denis["id"], "comment", doc["id"], "Петренко Ольга Викторовна: " + text, commit=False)
    db.commit()
