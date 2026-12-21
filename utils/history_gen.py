import sqlite3
import random
import os
import numpy as np
import sys
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from loguru import logger
# ДОДЕЛАТЬБ ПОД НОВЫЕ ИМЕНА В БД ПО ТИПУ СТЕДЕНТЫ И ПРЕПОДЫ А ТОЧНЕЕ ROLE!!!!
# --- КОНФИГУРАЦИЯ ---
DB_MAIN = "app/main.db"
LOGS_ROOT = "app/logs"
YEARS_DEPTH = 3
GROUPS = ["ИСП-401", "ИСП-402", "ССА-301", "ВЕБ-201", "ГД-101"]
SUBJECTS = ["Математика", "Программирование", "БД", "Сети", "Физкультура", "История"]

logger.remove()
logger.add(sys.stderr, format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{message}</cyan>")


class SuperGeneratorV2:
    def __init__(self):
        self.hashed_pw = generate_password_hash("1234")

    def _get_conn(self):
        return sqlite3.connect(DB_MAIN)

    def init_db(self):
        """Создание таблиц, если их нет"""
        conn = self._get_conn()
        cursor = conn.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS groups (id INTEGER PRIMARY KEY, name TEXT, description TEXT)")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT, gender TEXT, login TEXT, pw TEXT,
                birth_date TEXT, user_group TEXT, course TEXT,
                role TEXT, note TEXT, embedding BLOB
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT, gender TEXT, birth_year TEXT,
                login TEXT, pw TEXT, specialization TEXT,
                room TEXT, description TEXT, embedding BLOB
            )
        """)
        conn.commit()
        conn.close()

    def generate_content(self):
        """Базовое наполнение (если пусто)"""
        conn = self._get_conn()
        cursor = conn.cursor()

        # Проверка на наличие данных
        if cursor.execute("SELECT count(*) FROM users").fetchone()[0] > 0:
            logger.info("База уже содержит пользователей. Пропускаю генерацию контента.")
            conn.close()
            return

        # Генерация групп
        for g in GROUPS:
            cursor.execute("INSERT INTO groups (name, description) VALUES (?,?)", (g, f"Группа {g}"))
        def make_dummy_embedding_bytes(dim=512, seed=None):
            """
            Возвращает bytes — BLOB для записи в SQLite.
            dim: размер эмбединга (по умолчанию 512)
            seed: optional random seed for reproducibility
            """
            if seed is not None:
                np.random.seed(seed)
            v = np.random.randn(dim).astype(np.float32)
            v /= (np.linalg.norm(v) + 1e-12)
            return v.tobytes()

        # Генерация людей (студенты)
        for i in range(100):

            emb = make_dummy_embedding_bytes()
            cursor.execute("""
                INSERT INTO users (name, gender, login, pw, user_group, course, role, embedding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (f"Студент {i}",    random.choice(['male', 'female']),    f"std{i}",    self.hashed_pw,    random.choice(GROUPS),    random.randint(1, 4),    "student",    emb))

        # Преподаватели
        for i in range(20):
            cursor.execute("""
                INSERT INTO teachers (name, gender, login, pw, specialization, role)
                VALUES (?, ?, ?, ?, ?, ?)
                """, (f"Препод {i}", "М", f"tchr{i}", self.hashed_pw, random.choice(SUBJECTS), "teacher"))

        conn.commit()
        conn.close()
        logger.success("Базовая структура и пользователи готовы.")

    def generate_super_history(self):
        if not os.path.exists(DB_MAIN):
            logger.error(f"Файл {DB_MAIN} не найден!")
            return

        conn_m = self._get_conn()
        conn_m.row_factory = sqlite3.Row

        # Собираем всех: и студентов, и преподаваталей
        # Для преподавателей ставим заглушки в поля группы и курса для совместимости с логами
        users = []
        raw_users = conn_m.execute("SELECT id, name, user_group, role, course FROM users").fetchall()
        raw_teachers = conn_m.execute(
            "SELECT id, name, 'KAFEDRA' as user_group, 'teacher' as role, 'ALL' as course FROM teachers").fetchall()

        users.extend([dict(u) for u in raw_users])
        users.extend([dict(t) for t in raw_teachers])
        conn_m.close()

        now_dt = datetime.now() + timedelta(days=365)
        start_date = now_dt - timedelta(days=365 * YEARS_DEPTH)
        total_days = (now_dt - start_date).days + 1

        logger.info(f"🚀 Старт генерации за {YEARS_DEPTH} лет...")

        for day_offset in range(total_days):
            curr_date = start_date + timedelta(days=day_offset)

            if curr_date > now_dt: break

            # РЕАЛИЗМ: Пропуск воскресений и летних каникул (июль, август)
            if curr_date.weekday() == 6 or curr_date.month in [7, 8]:
                continue

            year_str = curr_date.strftime("%Y")
            month_str = curr_date.strftime("%m")
            day_str = curr_date.strftime("%Y_%m_%d")

            day_dir = os.path.join(LOGS_ROOT, year_str, month_str)
            os.makedirs(day_dir, exist_ok=True)
            db_path = os.path.join(day_dir, f"{day_str}.db")

            # Пропуск существующих, кроме сегодняшнего
            if os.path.exists(db_path) and curr_date.date() < now_dt.date():
                continue

            conn_l = sqlite3.connect(db_path)
            cursor_l = conn_l.cursor()
            cursor_l.execute("""
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, name TEXT, user_group TEXT,
                    status TEXT, timestamp TEXT
                )
            """)

            if curr_date.date() == now_dt.date():
                cursor_l.execute("DELETE FROM logs")

            for u in users:
                # Вероятность присутствия
                attendance_chance = 0.98 if u['role'] == 'teacher' else 0.82
                if random.random() > attendance_chance:
                    continue

                # Смены (1-я: преподы и 2,4 курс. 2-я: остальное)
                is_first_shift = u['role'] == 'teacher' or str(u['course']) in ['2', '4']

                if is_first_shift:
                    h_in, h_out = 8, 13
                    m_in_start, m_in_end = 10, 55
                else:
                    h_in, h_out = 13, 18
                    m_in_start, m_in_end = 15, 50

                entry_time = curr_date.replace(hour=h_in, minute=random.randint(m_in_start, m_in_end),
                                               second=random.randint(0, 59))
                exit_time = curr_date.replace(hour=h_out, minute=random.randint(5, 55),
                                              second=random.randint(0, 59))

                if entry_time > now_dt: continue

                # Запись входа
                cursor_l.execute("INSERT INTO logs (user_id, name, user_group, status, timestamp) VALUES (?,?,?,?,?)",
                                 (u['id'], u['name'], u['user_group'], "Вошел", entry_time.strftime("%H:%M:%S")))

                # Запись выхода (3% шанс забыть карту)
                if random.random() >= 0.03:
                    if exit_time < now_dt:
                        cursor_l.execute(
                            "INSERT INTO logs (user_id, name, user_group, status, timestamp) VALUES (?,?,?,?,?)",
                            (u['id'], u['name'], u['user_group'], "Вышел", exit_time.strftime("%H:%M:%S")))

            conn_l.commit()
            conn_l.close()

            if day_offset % 100 == 0:
                logger.info(f"Прогресс: {day_str}")

        logger.success(f"✨ Архив за {YEARS_DEPTH} лет готов.")


if __name__ == "__main__":
    gen = SuperGeneratorV2()
    gen.init_db()
    gen.generate_content()
    gen.generate_super_history()