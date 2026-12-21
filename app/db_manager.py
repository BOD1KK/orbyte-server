import sqlite3
import os
import datetime
import base64
import segno
import io
import numpy as np
from loguru import logger
logger.add(f"logs/db_manager.log", rotation="100 MB", compression="zip")
from cache_script import cache_manager
from werkzeug.security import generate_password_hash
import hashlib
import secrets
import time
class MainDB:
    def __init__(self, db_path):
        self.main_db_path = db_path
        if not os.path.exists("logs"):
            os.makedirs("logs")
        self.update_cache()


    def generate_unique_hash(self, user_id: str):
        rnd = secrets.token_hex(16) 
        ts = str(time.time_ns())
        data = f'{user_id}:{ts}:{rnd}'
        return hashlib.sha256(data.encode()).hexdigest()

    def qr_png_base64(self, payload: str):
        qr = segno.make(payload)
        buf = io.BytesIO()
        qr.save(buf, kind='png', scale=10, border=4)
        return base64.b64encode(buf.getvalue()).decode('ascii')

    def generate_qr_codes(self):
        all_users = cache_manager.get_global("users").values()
        all_teachers = cache_manager.get_global("teachers").values()
        qr_map = {}
        def gene_hash(users):
            for u in users:
                uid = u.get('id')
                urole = u.get('role')
                token = self.generate_unique_hash(uid)
                qr = self.qr_png_base64(token)
                qr_map[uid] = {'role': u['role'], 'token': token, 'qr': qr}
        gene_hash(all_users)
        gene_hash(all_teachers)
        return qr_map
    def update_all_qrs(self):
        try:
            qr_codes = self.generate_qr_codes()
            cache_manager.set_global('qrs', dict(qr_codes))
            return True
        except Exception as e:
            logger.error(e)
            return False
    def get_system_info(self):
        try:
            with self._get_conn() as conn:
                sys_info = conn.execute("SELECT * FROM sys_info").fetchall()
                return dict(sys_info)
        except Exception as e:
            logger.error(e)
            return False
    def update_sys_info(self, query, value):
        try:
            with self._get_conn() as conn:
                cursor = conn.execute(query, value)
                conn.commit()
                return cursor.lastrowid
        except Exception as e:
            logger.error(e)
            return False


    def update_cache(self):
        #возвращает данные для GLOBAL_CACHE
        with self._get_conn() as conn:
            users = conn.execute("SELECT * FROM users").fetchall()
            admins = conn.execute("SELECT * FROM admins").fetchall()
            teachers = conn.execute("SELECT * FROM teachers").fetchall()
            schedule = conn.execute("SELECT * FROM schedule").fetchall()
            groups = conn.execute("SELECT * FROM groups").fetchall()
            rooms = conn.execute("SELECT * FROM rooms").fetchall()
            sessions = conn.execute("SELECT * FROM sessions").fetchall()
            cache_manager.set_global("users", {u["id"]: {**dict(u),"embedding": np.frombuffer(u['embedding'], dtype=np.float32)} for u in users if u['embedding'] is not None})
            cache_manager.set_global("admins", {a["id"]: dict(a) for a in admins})
            cache_manager.set_global("teachers", {t["id"]: {**dict(t),"embedding": np.frombuffer(t['embedding'], dtype=np.float32)} for t in teachers if t['embedding'] is not None})# Вернуть if u['embedding'] is not None
            cache_manager.set_global("groups", {g["id"]: dict(g) for g in groups})
            cache_manager.set_global("rooms", {r['number']: dict(r) for r in rooms})
            cache_manager.set_global("sessions", dict(sessions))
            global_schedule = {}
            for s in schedule:
                lesson_data = dict(s)

                group = str(lesson_data["group_name"])
                date = str(lesson_data["date"])
                num = str(lesson_data["number"])

                if group not in global_schedule:
                    global_schedule[group] = {}
                if date not in global_schedule[group]:
                    global_schedule[group][date] = {}
                if num not in global_schedule[group][date]:
                    global_schedule[group][date][num] = {}

                global_schedule[group][date][num] = lesson_data
            cache_manager.set_global("schedule",global_schedule)
        return

    def _get_conn(self, path=None):
        conn = sqlite3.connect(path if path else self.main_db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def get_db_path_by_date(self, dt_obj):
    # путь к логам за конкретную дату
        year = dt_obj.strftime("%Y")
        month = dt_obj.strftime("%m")
        day_file = dt_obj.strftime("%Y_%m_%d") + ".db"
        path = os.path.join("logs", year, month)
        os.makedirs(path, exist_ok=True)
        return os.path.join(path, day_file)



    # --- РАБОТА С ПОЛЬЗОВАТЕЛЯМИ ---
    def get_user_by_rfid(self, rfid_uid: str):
        """Быстрый поиск пользователя по RFID UID через кэш"""
        users = cache_manager.get_global("users")
        if not users:
            self.update_cache()
            users = cache_manager.get_global("users")
            
        for u_id, u_data in users.items():
            if u_data.get("rfid_uid") == rfid_uid:
                return dict(u_data)
                
        teachers = cache_manager.get_global("teachers")
        if teachers:
            for t_id, t_data in teachers.items():
                if t_data.get("rfid_uid") == rfid_uid:
                    return dict(t_data)
                    
        return None
    def get_admin_profile(self, admin_id):
        admin_data = cache_manager.get_global('admins').get(admin_id)
        if not admin_data:
            self.update_cache()
            admin_data = cache_manager.get_global('admins').get(admin_id)
            if not admin_data:
                return None
        return dict(admin_data) if admin_data else None
    def register_user(self, data, embedding_blob, type="user"):
        try:
            pw = generate_password_hash(data.get("pw"))
            def w(q, p):
                with self._get_conn() as conn:
                    cursor = conn.execute(q, p)
                    self.update_cache()
                    return cursor.lastrowid

            if data.get('gender') != "male" or "female":
                if data.get('gender') == "Мужской" or "мужской" or "м" or "М" or "Муж" or "муж":
                    gender = "male"
                elif data.get('gender') == "Женский" or "женский" or "ж" or "Ж" or "Жен" or "жен":
                    gender = "female"
                gender = "unklown"
            if type == "user":
                """Регистрирует нового пользователя и возвращает его ID"""
                query = """
                        INSERT INTO users (name, gender, login, pw, birth_date, user_group, course, role, note, embedding) 
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """
                params = (
                    data.get('name'), data.get('gender'), data.get('login'),
                    pw, data.get('birth'), data.get('group'),
                    data.get('course'), "student",
                    data.get('note', 'Нет заметок'), embedding_blob
                )
                return w(query, params)
            elif type == "teacher":
                """Регистрирует нового пользователя и возвращает его ID"""
                query = """
                        INSERT INTO teachers (name, gender, login, pw, birth_date, users_group, room, role, specialization, description, embedding) 
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """
                params = (
                    data.get('name'), data.get('gender'), data.get('login'),
                    pw, data.get('birth'), data.get('group'),
                    data.get('room'), 'teacher', data.get('specialization'),
                    data.get('description', ''), embedding_blob
                )
                return w(query, params)
            elif type == "admin":
                query = "INSERT INTO admins (login, pw, role) VALUES (?, ?, ?)"
                params = (data.get('login'), pw, data.get('role'))
                return w(query, params)
        except Exception as e:
            logger.error(e)
            return False
    def delete_user(self, user_id):
        try:
            with self._get_conn() as conn:
                cursor = conn.cursor()

                cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
                if cursor.fetchone() is None:
                    return False, "User not found"

                cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
                os.remove(os.path.join(f"data/users/photos/{user_id}.jpg"))
                conn.commit()
                return True, None

        except sqlite3.Error as e:
            logger.error(e)
            return False, "server error"



    def update_user_info(self, user_id, data):
        user_current = cache_manager.get_global("users").get(user_id)
        name = data.get("name")
        if not name and user_current:
            name = user_current.get("name")

        query = """
            UPDATE users 
            SET name=?, user_group=?, course=?, gender=?, birth_date=?, note=?, rfid_uid=?
            WHERE id=?
        """
        params = (
            name, 
            data.get("user_group"), 
            data.get("course"),
            data.get("gender"), 
            data.get("birth_date"), 
            data.get("note"), 
            data.get("rfid_uid"),  
            user_id                
        )
        with self._get_conn() as conn:
            conn.execute(query, params)
            self.update_cache()

    def update_teacher(self, teacher_id, data):
        query = """
                    UPDATE teachers
                    SET name=?, gender=?, birth_year=?, phone=?, email=?, 
                    specialization=?, group=?, room=?, description=? 
                    WHERE id=?
                """
        params = (
            data.get("name"), data.get("gender"), data.get("birth_year"),
            data.get("phone"), data.get("email"), data.get("specialization"), data.get("group"),
            data.get("room"), data.get("description"), teacher_id
        )
        with self._get_conn() as conn:
            conn.execute(query, params)
            self.update_cache()

    def update_user_embedding(self, user_id, embedding_data, type="users"):
        with self._get_conn() as conn:
            conn.execute(f"UPDATE {type} SET embedding = ? WHERE id = ?", (embedding_data, user_id))
            self.update_cache()

    # --- ЭМБЕДДИНГИ ---
    def get_all_embeddings(self):
        with self._get_conn() as conn:
            rows = conn.execute("SELECT id, embedding FROM users WHERE embedding IS NOT NULL").fetchall()
            data = [{
                "id": r["id"],
                "embedding": base64.b64encode(r["embedding"]).decode('utf-8'),
                "group": r["user_group"],
                "course": r["course"],
                "gender": r["gender"],
                "birth_date": r["birth_date"]

            } for r in rows]

            return data

    # --- СТАТУСЫ И ЛОГИ ---

    def get_current_status(self, user_id):
        now = datetime.datetime.now()
        log_db_path = self.get_db_path_by_date(now)

        if not os.path.exists(log_db_path):
            return "Вне территории"

        try:
            with self._get_conn(log_db_path) as conn:
                row = conn.execute(
                    "SELECT status FROM logs WHERE user_id = ? ORDER BY id DESC LIMIT 1",
                    (user_id,)
                ).fetchone()
                #logger.info(row["status"])
                #logger.info(user_id)
                return row["status"] if row else "Вне территории"
        except Exception:
            return "Ошибка"

    def add_log(self, user_id, status, timestamp=None):
        """Добавляет запись в лог-базу"""
        now = datetime.datetime.now()
        log_path = self.get_db_path_by_date(now)
        os.makedirs(os.path.dirname(log_path), exist_ok=True)

        user = cache_manager.get_global("users").get(user_id)

        if not user:
            self.update_cache()
            user = cache_manager.get_global("users").get(user_id)
            if not user:
                logger.warning('user not found log not add.')
                return False

        with self._get_conn(log_path) as conn_log:
            conn_log.execute("""
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, name TEXT, user_group TEXT, status TEXT, timestamp TEXT
                )
            """)
            conn_log.execute(
                "INSERT INTO logs (user_id, name, user_group, status, timestamp) VALUES (?, ?, ?, ?, ?)",
                (user_id, user['name'], user['user_group'], status, timestamp or now.strftime("%Y-%m-%d %H:%M:%S"))
            )
            conn_log.commit() 
        logger.success(f'log added uid: {user_id}\nLog path: {log_path}')
        return True
### --- группы---###
    # получчить группу по имени
    def get_group(self, name):
        try:
            with self._get_conn() as conn:
                row = conn.execute("""SELEСT id, name, description FROM groups WHERE name=?""", (name,)).fetchone()
                g_id = row["id"]
                g_name = name
                g_description = row["description"]
                all_users = cache_manager.get_global('users')
                g_users = [u_id['id'] for u_id, u_g in all_users if u_g['user_group'] == g_name]
                return g_id, g_name, g_users, g_description
        except Exception as e:
            logger.error(e)
### --- Расписание --- ###

    # загрузка расписания
    def get_schedule(self, group_name, day, number=None):
        try:
            if number:
                with self._get_conn() as conn:
                    row = conn.execute(
                        "SELECT * FROM schedule WHERE group_name = ? AND date = ? AND number = ?",
                        (group_name, day, number,)
                    ).fetchall()
                    data = [dict(d) for d in row]
                    if data:
                        return data
                    else:
                        return None
            with self._get_conn() as conn:
                row = conn.execute(
                    "SELECT * FROM schedule WHERE group_name = ? AND date = ?",
                    (group_name, day,)
                ).fetchall()
                data = [dict(d) for d in row]
                if data:return data
                else: return None
        except Exception as e:
            logger.error(e)
        return None

    # создание записи расписания
    def create_schedule(self, group_name, data):
        try:
            date = data.get('date')
            if not data.get('date'): date = datetime.datetime.now().strftime("%d-%m-%Y")
            if self.check_schedule(group_name, data.get('date'), data.get('number')):
                return False, 'Such a record already exists'
            with self._get_conn() as conn:
                create_record = conn.execute(
                "INSERT INTO schedule (group_name, date, subject, teacher_id, room, number) VALUES (?, ?, ?, ?, ?, ?)",
                (group_name, date, data['subject'], data['teacher_id'], data['room'], data['number']))
                if create_record:return True
                else: return False
        except Exception as e:
            logger.error(e)
            return False
    # удаление записи расписания
    def delete_schedule(self, group_name, day, number):
        try:
            if self.check_schedule(group_name, day, number):
                with self._get_conn() as conn:
                    delete = conn.execute("""
                    DELETE FROM schedule WHERE group_name=? AND date=? AND number=?""", (group_name, day, number,))
                if self.check_schedule(group_name, day, number) == None:
                    return True, None
                else:
                    return False, "Не удалось удалить запись!"
            else:
                return False, 'Записи не сущевствует!'
        except Exception as e:
            logger.error(e)
            return False


    # проврка есть ли запись
    def check_schedule(self, group_name, day, number):
        try:
            with self._get_conn() as conn:
                record = conn.execute("""
                                    SELECT id FROM schedule WHERE group_name=? AND date=? AND number=?""",
                                      (group_name, day, number,)).fetchone()
                if record:
                    return True
                else:
                    return None
        except Exception as e:
            logger.error(e)
            return None


    # изменение расписания
    def update_schedule(self, group_name, day, number, data):
        try:
            with self._get_conn() as conn:
                if not self.check_schedule(group_name, day, number):
                    return False, "Запись не сущевствует."

                # параметры и тд
                query = """
                        UPDATE schedule 
                        SET subject=?, teacher_id=?, room=?, number=?
                        WHERE group_name=? AND date = ? AND number = ?
                        """
                params = (
                    data.get("subject"), data.get("teacher_id"), data.get("room"),
                    data.get("number"), group_name, day, number,
                )
                new_number = data.get("number", number)
                if new_number != number and self.check_schedule(group_name, day, new_number):
                    record = self.get_schedule(group_name, day, new_number)
                    if record:
                        conn.execute("""
                        UPDATE schedule SET number=? WHERE group_name=? AND date = ? AND number = ?""",
                        (number, group_name, day, data['number']))
                conn.execute(query, params)
                return True, None
        except Exception as e:
            logger.error(e)
            return False, "Неизвестная ошибка."


    def get_api_user_data(self, user_id):
        """Сбор данных для /api/get_user (основная инфа + расписание + уведомление)"""
        user = cache_manager.get_global("users").get(user_id)
        if not user: return None

        res = dict(user)

        return res