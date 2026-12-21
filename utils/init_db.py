import os
import sqlite3
import sys
import time
from werkzeug.security import generate_password_hash
import secrets

DB_NAME = 'app/main.db'


def init_admins():
    """Инициализация таблицы администраторов"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute('''CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        login TEXT NOT NULL UNIQUE,
        pw TEXT NOT NULL,
        role TEXT NOT NULL
    )''')

    admin_login = secrets.token_hex(12)
    admin_password = secrets.token_hex(32)
    with open('admin.txt', 'w', encoding="utf-8") as f:
        f.write(f"admin login: {admin_login}\nadmin password: {admin_password}")
        f.close()

    hashed_pw = generate_password_hash(admin_password)

    try:
        cursor.execute('''INSERT INTO admins (login, pw, role) 
                          VALUES (?, ?, ?)''', (admin_login, hashed_pw, "admin"))
        conn.commit()
        print(f"[+] Админ {admin_login} успешно создан!, логин и пароль сохранены в файл admin.txt")
    except sqlite3.IntegrityError:
        print("[-] Админ уже существует.")

    conn.close()


def init_db():
    """Инициализация основной структуры БД"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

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


    # Таблица преподавателей (НОВАЯ)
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

    # Таблица ГРУПП
    cursor.execute('''CREATE TABLE IF NOT EXISTS groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        description TEXT
    )''')

    # таблица КАБИНЕТОВ
    cursor.execute("""CREATE TABLE IF NOT EXISTS rooms(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT,
    info TEXT
    )""")


    # Таблица РАСПИСАНИЯ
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
    # Таблица информации
    cursor.execute('''CREATE TABLE IF NOT EXISTS sys_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                last_start_server TEXT,
                last_update_qrs TEXT
                )''')

    conn.commit()
    conn.close()
    print("[+] База данных инициализирована (Добавлены преподаватели и обновленные связи)!")


def drop_table(table_name):
    """Удаление конкретной таблицы"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(f"DROP TABLE IF EXISTS {table_name}")
    conn.commit()
    conn.close()
    print(f"[!] Таблица {table_name} удалена.")


if __name__ == "__main__":
    init_admins()
    init_db()
    sys.exit()