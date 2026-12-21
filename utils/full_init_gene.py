import os
import random
import sqlite3
import sys
import time
from datetime import datetime, timedelta
import numpy as np
from werkzeug.security import generate_password_hash
import secrets

DB_MAIN = "app/main.db"
LOGS_ROOT = "app/logs"
YEARS_HISTORY_DEPTH = 3  # 3 года назад
YEARS_FUTURE_DEPTH = 1   # 1 год вперед (планируемые/будущие логи по расписанию)

GROUPS = ["ИСП-401", "ИСП-402", "ССА-301", "ВЕБ-201", "ГД-101"]
SUBJECTS = ["Математика", "Программирование", "БД", "Сети", "Физкультура", "История", "Физика", "Кибербезопасность"]
ROOMS = ["101", "202", "303", "404", "505", "Актовый зал", "Спортивный зал"]
NAMES_MALE = ["Александр", "Максим", "Иван", "Артем", "Дмитрий", "Никита", "Михаил", "Даниил", "Егор", "Андрей", "Кирилл", "Илья"]
NAMES_FEMALE = ["Анастасия", "Мария", "Анна", "Виктория", "Полина", "София", "Екатерина", "Алиса", "Ксения", "Валерия", "Арина"]
SURNAMES = ["Иванов", "Смирнов", "Кузнецов", "Попов", "Васильев", "Петров", "Соколов", "Михайлов", "Новиков", "Федоров", "Морозов", "Панков", "Волков", "Лебедев"]

def generate_random_fio(gender):
    surname = random.choice(SURNAMES)
    if gender == 'male':
        name = random.choice(NAMES_MALE)
        if surname.endswith('ов') or surname.endswith('ев') or surname.endswith('ин') or surname.endswith('ий'):
            pass
        elif not surname.endswith('а'):
            surname += 'в'
    else:
        name = random.choice(NAMES_FEMALE)
        if not surname.endswith('а'):
            surname += 'а'
    return f"{surname} {name}"

def make_dummy_embedding_bytes(dim=512, seed=None):
    if seed is not None:
        np.random.seed(seed)
    v = np.random.randn(dim).astype(np.float32)
    v /= (np.linalg.norm(v) + 1e-12)
    return v.tobytes()

def init_and_populate_all():
    print("[*] Начинаем полную инициализацию и генерацию базы данных...")
    
    # Создаем директории, если их нет
    os.makedirs(os.path.dirname(DB_MAIN), exist_ok=True)
    os.makedirs(LOGS_ROOT, exist_ok=True)

    # 1. Инициализация структуры БД
    conn = sqlite3.connect(DB_MAIN)
    cursor = conn.cursor()

    # Таблица администраторов
    cursor.execute('''CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        login TEXT NOT NULL UNIQUE,
        pw TEXT NOT NULL,
        role TEXT NOT NULL
    )''')

    # Таблица пользователей (студентов)
    cursor.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        gender TEXT NOT NULL,
        login TEXT NOT NULL,
        pw TEXT NOT NULL,
        birth_date TEXT,
        user_group TEXT,
        course TEXT,
        role TEXT,
        note TEXT,
        embedding BLOB,
        rfid_uid TEXT DEFAULT NULL
    )''')

    # Таблица преподавателей
    cursor.execute('''CREATE TABLE IF NOT EXISTS teachers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        gender TEXT NOT NULL,
        birth_date TEXT,
        login TEXT UNIQUE NOT NULL,
        pw TEXT NOT NULL,
        specialization TEXT,
        users_group TEXT,
        room TEXT,
        role TEXT NOT NULL,
        description TEXT,
        embedding BLOB,
        rfid_uid TEXT DEFAULT NULL
    )''')

    # Таблица групп
    cursor.execute('''CREATE TABLE IF NOT EXISTS groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        description TEXT
    )''')

    # Таблица кабинетов
    cursor.execute('''CREATE TABLE IF NOT EXISTS rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        number TEXT,
        info TEXT
    )''')

    # Таблица расписания
    cursor.execute('''CREATE TABLE IF NOT EXISTS schedule (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_name TEXT,
        subject TEXT NOT NULL,
        teacher_id INTEGER,
        room TEXT,
        number INTEGER,
        date TEXT NOT NULL,
        FOREIGN KEY (teacher_id) REFERENCES teachers (id)
    )''')

    # Таблица уведомлений
    cursor.execute('''CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        message TEXT,
        is_active INTEGER DEFAULT 1
    )''')

    # Таблица сессий
    cursor.execute('''CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        user_role TEXT,
        ip_address TEXT,
        device_info TEXT,
        token TEXT,
        time_create TIMESTAMP,
        time_dead TIMESTAMP
    )''')

    # Таблица системной информации
    cursor.execute('''CREATE TABLE IF NOT EXISTS sys_info (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        last_start_server TEXT,
        last_update_qrs TEXT
    )''')

    conn.commit()
    print("[+] Основные таблицы успешно созданы.")

    # 2. Создание администратора
    admin_login = secrets.token_hex(6)
    admin_password = secrets.token_hex(16)
    hashed_admin_pw = generate_password_hash(admin_password)
    
    with open('admin.txt', 'w', encoding="utf-8") as f:
        f.write(f"admin login: {admin_login}\nadmin password: {admin_password}")
    
    try:
        cursor.execute("INSERT INTO admins (login, pw, role) VALUES (?, ?, ?)", (admin_login, hashed_admin_pw, "admin"))
        conn.commit()
        print(f"[+] Администратор создан. Учетные данные сохранены в admin.txt")
    except sqlite3.IntegrityError:
        print("[-] Администратор уже существует.")

    # 3. Заполнение справочников (Группы, Кабинеты)
    for g in GROUPS:
        cursor.execute("INSERT OR IGNORE INTO groups (name, description) VALUES (?, ?)", (g, f"Учебная группа {g}"))

    for r in ROOMS:
        cursor.execute("INSERT OR IGNORE INTO rooms (number, info) VALUES (?, ?)", (r, f"Учебная аудитория №{r}"))
    
    conn.commit()

     # 4. Генерация пользователей (студентов) и преподавателей
    hashed_user_pw = generate_password_hash("1234")

    # Проверяем, есть ли уже пользователи
    if cursor.execute("SELECT count(*) FROM users").fetchone()[0] == 0:
        print("[*] Генерация студентов...")
        for i in range(1, 120):
            gender = random.choice(['male', 'female'])
            name = generate_random_fio(gender)
            group = random.choice(GROUPS)
            course = str(random.randint(1, 4))
            login = f"std_{i}_{secrets.token_hex(2)}"
            emb = make_dummy_embedding_bytes(seed=i)
            # Генерируем случайный 4-байтовый UID карты в HEX-формате (например, "C4DA3107")
            rfid = secrets.token_hex(4).upper()
            
            cursor.execute("""
                INSERT INTO users (name, gender, login, pw, birth_date, user_group, course, role, note, embedding, rfid_uid)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, gender, login, hashed_user_pw, "2005-05-15", group, course, "student", "Активный студент", emb, rfid))

    if cursor.execute("SELECT count(*) FROM teachers").fetchone()[0] == 0:
        print("[*] Генерация преподавателей...")
        for i in range(1, 25):
            gender = random.choice(['male', 'female'])
            name = generate_random_fio(gender)
            login = f"tchr_{i}_{secrets.token_hex(2)}"
            spec = random.choice(SUBJECTS)
            room = random.choice(ROOMS)
            emb = make_dummy_embedding_bytes(seed=1000 + i)
            # Генерируем RFID и для преподавателей (опционально)
            rfid = secrets.token_hex(4).upper()

            cursor.execute("""
                INSERT INTO teachers (name, gender, birth_date, login, pw, specialization, users_group, room, role, description, embedding, rfid_uid)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, gender, "1980-01-01", login, hashed_user_pw, spec, "Все группы", room, "teacher", f"Преподаватель по предмету {spec}", emb, rfid))

    conn.commit()

    # 5. Генерация расписания на год вперед и назад
    print("[*] Генерация расписания занятий...")
    teachers_list = [row[0] for row in cursor.execute("SELECT id FROM teachers").fetchall()]
    
    # Сгенерируем расписание на диапазон от (сейчас - 1 год) до (сейчас + 1 год) с шагом по дням
    sched_start = datetime.now() - timedelta(days=365)
    sched_end = datetime.now() + timedelta(days=365)
    curr_d = sched_start
    
    while curr_d <= sched_end:
        if curr_d.weekday() != 6:  # кроме воскресенья
            date_str = curr_d.strftime("%d-%m-%Y")
            for group in GROUPS:
                # 3-4 пары в день
                for lesson_num in range(1, 5):
                    # Проверим, нет ли уже такой записи
                    exists = cursor.execute(
                        "SELECT id FROM schedule WHERE group_name = ? AND date = ? AND number = ?",
                        (group, date_str, lesson_num)
                    ).fetchone()
                    
                    if not exists:
                        subject = random.choice(SUBJECTS)
                        teacher_id = random.choice(teachers_list)
                        room = random.choice(ROOMS)
                        cursor.execute("""
                            INSERT INTO schedule (group_name, subject, teacher_id, room, number, date)
                            VALUES (?, ?, ?, ?, ?, ?)
                        """, (group, subject, teacher_id, room, lesson_num, date_str))
        curr_d += timedelta(days=1)

    conn.commit()
    conn.close()
    print("[+] База данных и расписание успешно подготовлены.")

    # 6. Генерация архива логов (прошлое + будущее)
    print(f"[*] Генерация логов прохода (Прошлое: {YEARS_HISTORY_DEPTH} года, Будущее: {YEARS_FUTURE_DEPTH} год)...")
    
    conn_m = sqlite3.connect(DB_MAIN)
    conn_m.row_factory = sqlite3.Row
    
    users_data = []
    raw_users = conn_m.execute("SELECT id, name, user_group, role, course FROM users").fetchall()
    raw_teachers = conn_m.execute("SELECT id, name, 'КАФЕДРА' as user_group, 'teacher' as role, 'ALL' as course FROM teachers").fetchall()
    
    users_data.extend([dict(u) for u in raw_users])
    users_data.extend([dict(t) for t in raw_teachers])
    conn_m.close()

    now_dt = datetime.now()
    start_date = now_dt - timedelta(days=365 * YEARS_HISTORY_DEPTH)
    end_date = now_dt + timedelta(days=365 * YEARS_FUTURE_DEPTH)
    total_days = (end_date - start_date).days + 1

    for day_offset in range(total_days):
        curr_date = start_date + timedelta(days=day_offset)

        # Пропуск воскресений и летних каникул (июль, август)
        if curr_date.weekday() == 6 or curr_date.month in [7, 8]:
            continue

        year_str = curr_date.strftime("%Y")
        month_str = curr_date.strftime("%m")
        day_str = curr_date.strftime("%Y_%m_%d")

        day_dir = os.path.join(LOGS_ROOT, year_str, month_str)
        os.makedirs(day_dir, exist_ok=True)
        db_log_path = os.path.join(day_dir, f"{day_str}.db")

        if os.path.exists(db_log_path) and curr_date.date() < now_dt.date():
            continue

        conn_l = sqlite3.connect(db_log_path)
        cursor_l = conn_l.cursor()
        cursor_l.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER, name TEXT, user_group TEXT,
                status TEXT, timestamp TEXT
            )
        """)
        cursor_l.execute("DELETE FROM logs")

        for u in users_data:
            attendance_chance = 0.95 if u['role'] == 'teacher' else 0.80
            if random.random() > attendance_chance:
                continue

            is_first_shift = u['role'] == 'teacher' or str(u['course']) in ['2', '4']

            if is_first_shift:
                h_in, h_out = 8, 13
                m_in_start, m_in_end = 10, 55
            else:
                h_in, h_out = 13, 18
                m_in_start, m_in_end = 15, 50

            entry_time = curr_date.replace(hour=h_in, minute=random.randint(m_in_start, m_in_end), second=random.randint(0, 59))
            exit_time = curr_date.replace(hour=h_out, minute=random.randint(5, 55), second=random.randint(0, 59))

            # Для будущих дат генерируем логи только если день уже наступил или равен текущему времени
            if curr_date > now_dt:
                continue

            # Запись входа
            cursor_l.execute(
                "INSERT INTO logs (user_id, name, user_group, status, timestamp) VALUES (?, ?, ?, ?, ?)",
                (u['id'], u['name'], u['user_group'], "Вошел", entry_time.strftime("%H:%M:%S"))
            )

            # Запись выхода (с небольшим шансом забыл карточку)
            if random.random() >= 0.05:
                cursor_l.execute(
                    "INSERT INTO logs (user_id, name, user_group, status, timestamp) VALUES (?, ?, ?, ?, ?)",
                    (u['id'], u['name'], u['user_group'], "Вышел", exit_time.strftime("%H:%M:%S"))
                )

        conn_l.commit()
        conn_l.close()

        if day_offset % 150 == 0:
            print(f"[*] Прогресс генерации логов: дата {day_str}")

    print("✨ Полная инициализация базы данных и генерация исторического архива успешно завершены!")

if __name__ == "__main__":
    init_and_populate_all()
    sys.exit(0)