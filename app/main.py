from flask import Flask, request, jsonify, render_template, session, redirect, send_from_directory, abort, send_file, url_for, render_template_string
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename
import sqlite3
import base64
import os
import re
import random
import datetime
from datetime import timedelta
import threading
import json
import io
import cv2
from loguru import logger
import time
import numpy as np
from config_manager import config
from flask_socketio import SocketIO, emit, join_room


app = Flask(__name__)
app.secret_key = config.auth_token

# Инициализация WebSocket-сервера
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')


from micro_service_manager import ai_client
from video_worker import CameraWorker
t_camera = CameraWorker(source=config.video_source)
t_camera.start()


# Классы и менеджеры
from hub_controller import GatewayManager

from analytic_engine import AnalyticsEngine
analytics = AnalyticsEngine()

from cache_script import cache_manager

from db_manager import MainDB
db = MainDB(db_path=config.database_path)

logger.add(config.logs_path, rotation=config.logs_size, compression=config.logs_compression)


from pathlib import Path
BASE_DIR = Path(__file__).parent
user_photo_cache_PATH = os.path.join(BASE_DIR, "user_photo_chache")
user_photos_PATH = os.path.join(BASE_DIR, 'data', 'users', 'photos/')
os.makedirs(user_photos_PATH, exist_ok=True)


API_KEY = config.auth_token


logger.info(f"start server.")
logger.info("init: database, df_generator_service")
if os.path.exists(config.database_path): logger.success("[OK] database init")
else:logger.error(f"[ERROR] database not found {config.database_path}\nplease init database and write base data to database")

if os.path.exists(f"{BASE_DIR}/custom_libs"):logger.success("[OK] custom_libs for pdf generator init [OK]")
else: logger.error("[ERROR] custom_libs not found! please fix for use pdf generator")

gtk_libs_path = os.path.join(BASE_DIR, "custom_libs", "bin")
# ---GTK---
if os.path.exists(gtk_libs_path):
    os.environ['PATH'] = gtk_libs_path + os.pathsep + os.environ.get('PATH', '')
    if hasattr(os, 'add_dll_directory'):
        try:
            os.add_dll_directory(gtk_libs_path)
            from weasyprint import HTML
        except Exception as e:
            logger.warning(f"Не удалось добавить DLL директорию через os.add_dll_directory: {e}")
            HTML = None
else:
    logger.error(f"weasy_print lib not work. check lib path: ")
    HTML = None

@socketio.on("join-client")
def handle_join_client(data):
    turn_id = int(data)
    join_room(turn_id)
    logger.success(f"client {turn_id} connected to WebSocket")

    emit("turnstile_status", {
        "gateway_status": "ONLINE" if gateway.gateway_is_online else "OFFLINE",
        "turnslite_net_status": "ONLINE" if gateway.turn_is_online else "OFFLINE",
        "rtt_ms": gateway.rtt_ms,
        "turnslite_status": "wait"
    }, room=turn_id)



def get_profile_image(uid):
    ref_path = os.path.join(user_photos_PATH, f"{uid}.jpg")
    if os.path.exists(ref_path):
        with open(ref_path, "rb") as f:
            ref_b64 = base64.b64encode(f.read()).decode('utf-8')
            return ref_b64
    return None

def get_qr_from_id(uid, urole):
    try:
        rec = cache_manager.get_global('qrs').get(uid)
        if rec and rec['role'] == urole:
            return rec
    except Exception as e:
        logger.error(e)
        return False
def get_qr_from_token(token):
    try:
        rec = cache_manager.get_global('qrs')
        info = [(id,q) for id, q in rec.items() if q.get('token') == token]
        if info:
            uid, values = info[0]

            return True, uid, values.get('role')
        else:
            return False, None, None
    except Exception as e:
        logger.error(e)
        return False, 'ERROR', None


def get_user_or_abort(user_id):
    user = cache_manager.get_global("users").get(user_id)
    if not user:
        db.update_cache()
        user = cache_manager.get_global("users").get(user_id)
    if not user:
        abort(404, description="User not found")
    return user
def check_adm_session(session): # проверка сесии
    if "user_id" not in session:
        abort(403)
    if session.get("role") not in ["admin", "teacher"]:
        abort(403)
    return True
def check_user_session(session): # проверка сесии
    if "user_id" not in session:
        abort(403)
    if session.get("role") not in ["student", "teacher"]:
        abort(403)
    return True
def check_any_session(session):
    if "user_id" not in session:
        abort(403)
    if session.get("role") not in ["student", "teacher", "admin"]:
        abort(403)
    return True

def check_auth_api():
    token = request.headers.get("API-KEY")
    if token != API_KEY:
        logger.warning(f"Unauthorized access attempt from: {request.remote_addr}, sended token: {token}")
        abort(401)



def valid_data(data, v_keys=None):
    keys_to_check = v_keys if v_keys is not None else data.keys()

    invalid_keys = [k for k in keys_to_check if not data.get(k)]
    if invalid_keys:
        return "[NOT VALID]", invalid_keys
    return "[VALID]", list(data.keys())


def generate_pdf_report(data, start_date, end_date):

    if not HTML:
        return None

    try:
        report_logs = data.get('report_logs', ["Логи не найдены в аналитическом движке"])

        # Рендерим шаблон
        html_string = render_template(
            'report_template.html',
            data=data,
            start_date=start_date,
            end_date=end_date,
            logs=report_logs,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M")
        )

        return HTML(string=html_string).write_pdf()
    except Exception as e:
        logger.error(f"[-] Ошибка генерации PDF: {e}")
        return None



def get_user_profile(user_id):
    """
     статика из кэша + статус из логов.
    """
    user_data = cache_manager.get_global("users").get(user_id)
    if not user_data:
        db.update_cache()
        user_data = cache_manager.get_global("users").get(user_id)
        if not user_data:
            return None

    profile = dict(user_data)
    profile["current_status"] = db.get_current_status(user_id)
    return profile

def update_client_status():
    socketio.emit("turnstile_status", {
            "gateway_status": "ONLINE" if gateway.gateway_is_online else "OFFLINE",
            "turnslite_net_status": "ONLINE" if gateway.turn_is_online else "OFFLINE",
            "rtt_ms": gateway.rtt_ms,
            "turnslite_status": gateway.turn_status
        }, room=config.turn_id)

def socket_ac_deni(msg, conf, image):
    socketio.emit("access_denied", {
    "reason": msg,
    "liveness": conf,
    "camera_image": image
    }, room=config.turn_id)


def socket_ac_success(
    uid=None, 
    user_profile=None, 
    confidence=0.0, 
    image_bytes=b""
):
    """Отправка события успешного доступа по WebSocket с дефолтными значениями."""
    profile = user_profile or {}
    
    conf_percent = round(float(confidence) * 100, 1) if confidence is not None else 0.0
    
    cam_img_b64 = base64.b64encode(image_bytes).decode('utf-8') if image_bytes else None
    prof_img_b64 = get_profile_image(uid) if uid else None

    payload = {
        "id": uid,
        "name": profile.get('name', 'Неизвестно'),
        "gender": profile.get('gender') if profile.get('gender') is not None else None,
        "birth_date": profile.get('birth_date') if profile.get('birth_date') is not None else None,
        "group": profile.get('user_group') if profile.get('user_group') is not None else None,
        "course": profile.get('course') if profile.get('course') is not None else None,
        "role": profile.get('role') if profile.get('role') is not None else None,
        "confidence": conf_percent,
        "camera_image": cam_img_b64,
        "profile_image": prof_img_b64
    }

    result = socketio.emit("access_granted", payload, room=config.turn_id)
    return result

def wait_pass_turn(uid):
    start_time = time.time()
    while (time.time() - start_time) < 3.0:
        status, data = gateway.send_rs485_command(pkt_type=config.hub_rs485_cmd, command=config.turn_poll)
        if status is not True:
            break
        cmd = data.get('command')
        logger.info(f"uid: {uid}, cmd: {gateway.turn_status}")
        if cmd == config.turn_pass_not_complete:
            status_l = db.add_log(user_id=uid, status="Не вошел", timestamp=None)
            logger.info(f"uid: {uid}, вошел. cmd: {gateway.turn_status} \nAdd log status: {status_l}")
            break
        elif cmd == config.turn_pass_success:
            status_l = db.add_log(user_id=uid, status="Вошел", timestamp=None)
            logger.info(f"uid: {uid}, вошел. cmd: {gateway.turn_status} \nAdd log status: {status_l}")
            break
        time.sleep(0.1) 

def get_user_by_rfid(rfid_uid: str):
        """Быстрый поиск пользователя по RFID UID через кэш"""
        users = cache_manager.get_global("users")
        if not users:
            db.update_cache()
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

def hub_control_helper(cmd = None, payload = None, status = None):
    success, frame = t_camera.get_latest_frame()
            
    if not success or frame is None:
        logger.warning("Не удалось получить кадр для отправки в ИИ: камера пуста.")
        gateway.turn_status = "face recognize CAMERA ERROR"
        return False, "Кадр недоступен"
    
    encode_success, encoded_image = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            
    if not encode_success:
        logger.error("Ошибка кодирования кадра в JPEG.")
        gateway.turn_status = "CAMERA ERROR"
        return False, "Ошибка кодирования изображения"
            
    image_bytes = encoded_image.tobytes()
    verify_status, data = ai_client.analyze_frame(image_bytes)

    if cmd == "upd_status":
        update_client_status()
        return
    elif cmd == "verify-rfid":
        result = get_user_by_rfid(payload)
        if result:
            user_info = result
            uid = user_info.get('id')
            socket_ac_success(
            uid=uid, 
            user_profile=user_info, 
            confidence=100.0,
            image_bytes=image_bytes)

            status, frame = gateway.send_rs485_command(
                pkt_type=config.hub_rs485_cmd, command=config.turn_open
            )
            if status is True:
                update_client_status()
                logger.info(f"ответ на открытие: {frame.get('command')}")
                wait_pass_turn(uid)
        else:
            socket_ac_deni(msg=f'неизвестная карта: {payload}', conf=0.0, image=base64.b64encode(image_bytes).decode('utf-8'))
            logger.warning(f"Приложена неизвестная карта: {payload}")
            return config.turn_block

    elif cmd == "verify":
        if verify_status is True:
            user_info = data.get('user') or {}
            uid = user_info.get('id')
            user_profile = get_user_profile(uid)
            socket_ac_success(
            uid=uid, 
            user_profile=user_profile, 
            confidence=data.get('confidence'),
            image_bytes=image_bytes)

            status, frame = gateway.send_rs485_command(
                pkt_type=config.hub_rs485_cmd, command=config.turn_open
            )
            if status is True:
                update_client_status()
                logger.info(f"ответ на открытие: {frame.get('command')}")
                wait_pass_turn(uid)
                
            else: ws_u_info = None
        else:
            gateway.send_rs485_command(
                pkt_type=config.hub_rs485_cmd, command=config.turn_block
            )
            msg = data.get("message")
            
            if msg == "no_face":
                socket_ac_deni(msg='лица не найдены', conf=None, image=base64.b64encode(image_bytes).decode('utf-8'))
                return None, None, None
            elif msg == "multiple_faces":
                socket_ac_deni(msg='несколько человек близко', conf=round(data.get('confidence') * 100, 1), image=base64.b64encode(image_bytes).decode('utf-8'))
                return None, config.turn_block, True
            elif msg == "spoof_detected":
                socket_ac_deni(msg='попытка подмены лица', conf=round(data.get('confidence') * 100, 1), image=base64.b64encode(image_bytes).decode('utf-8'))
                logger.warning(f"Попытка подмены! Liveness score: {data.get('liveness_score')}")
                return None, config.turn_block, False
            elif msg == "unknown_person":
                socket_ac_deni(msg='неизвестный человек', conf=None, image=base64.b64encode(image_bytes).decode('utf-8'))
                return None, config.turn_block, None
            else:
                socket_ac_deni(msg='ошибка сервера', conf=None, image=base64.b64encode(image_bytes).decode('utf-8'))
                return None, 'error'

@app.route("/api/v1/security-client/turnslite", methods=['POST'])
def turnslite_manager():
    data = request.json or {}
    t_id = data.get('turn_id', config.turn_id)
    action = data.get('action')

    if action == 'open':
        command = config.turn_open
    elif action == 'block':
        command = config.turn_block
    else:
        return jsonify({"status": "error", "message": "Invalid or missing action"}), 400
    
    result, resp_data = gateway.send_rs485_command(device_id=int(t_id), command=command)

    if result is True:
        update_client_status()
        return jsonify({
            "status": "success", 
            "command_executed": command,
            "response": str(resp_data)
        }), 200
    else:
        return jsonify({
            "status": "error", 
            "message": f"Failed to execute command: {resp_data}"
        }), 400

db_path = os.path.join(os.path.dirname(__file__), config.database_path)

@app.errorhandler(403)
def forbidden_page(e):
    return render_template('403.html')



@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.json
    try:
        embedding_blob = base64.b64decode(data['embedding'])
        user_id = db.register_user(data, embedding_blob)

        if 'photo' in data and data['photo']:
            photo_bytes = base64.b64decode(data['photo'])
            if not os.path.exists("user_photos"):
                os.makedirs("user_photos")
            with open(f"user_photos/{user_id}.jpg", "wb") as f:
                f.write(photo_bytes)

        print(f"Сервер: Зарегистрирован пользователь {data.get('name')} (ID: {user_id})")
        db.update_cache()
        return jsonify({"status": "success", "user_id": user_id}), 200

    except Exception as e:
        print(f"Ошибка сервера при регистрации: {e}")
        return jsonify({"status": "error"}), 500

@app.route("/api/get-cache-token", methods=["POST"])
def api_get_cache_token():
    try:
        check_auth_api()
        token = cache_manager.get_global('last_update')
        return jsonify(str(token)), 200
    except Exception as e:
        logger.error(e)
        return 500

@app.route('/api/get-cache', methods=['GET'])
def get_all_users_for_terminal():
    check_auth_api()
    users_cache = cache_manager.get_global("users") or {}
    teachers_cache = cache_manager.get_global("teachers") or {}
    try:
        all_users = list(cache_manager.get_global("users").values())
        all_teachers = list(cache_manager.get_global("teachers").values())

        u_data = []
        q_data = []
        t_data = []

        u_data.extend([
            {
                "id": u["id"],
                "name": u["name"],
                "role": u.get("role", "student"),
                "group": u.get("user_group"),
                "course": u.get("course"),
                "gender": u["gender"],
                "birth_date": u.get("birth_date"),
                "embedding": u["embedding"].tolist() if u.get("embedding") is not None else []
            } for u in all_users
        ])

        u_data.extend([
            {
                "id": t["id"],
                "name": t["name"],
                "role": "teacher",  
                "group": t.get("users_group"),
                "course": "N/A",
                "gender": t["gender"],
                "birth_date": t.get("birth_date"),
                "embedding": t["embedding"].tolist() if t.get("embedding") is not None else []
            } for t in all_teachers
        ])

        qrs_cache = cache_manager.get_global('qrs')
        if qrs_cache:
            for uid, info in qrs_cache.items():
                q_data.append({
                    "id": uid,
                    "role": info["role"],
                    "token": info["token"]
                })
        
        last_update_str = cache_manager.get_global('last_update')
        t_data.extend(str(last_update_str)) 

        return jsonify({"u_data": u_data, "qrs": q_data, "token": t_data}), 200
    except Exception as e:
        logger.error(f"Ошибка в API выдаче кеша: {e}")
        return jsonify({"status": "error"}), 500

@app.route('/api/get_user/<int:user_id>', methods=['GET'])
def get_user(user_id):
    check_auth_api()
    try:

        user = db.get_api_user_data(user_id)
        if not user:
            return jsonify({"error": "User not found"}), 404
        #date = datetime.datetime.now().strftime()
        schedule_u = db.get_schedule(group_name=user['user_group'], day=datetime.datetime.now().strftime("%d-%m-%Y"))


        return jsonify({
            "id": user['id'],
            "name": user['name'],
            "role": user['role'],
            "group": user['user_group'],
            "course": user['course'],
            "birth_date": user['birth_date'],
            "note": user['note'],
            "schedule": schedule_u,
            "notification": user['note']
        })
    except Exception as e:
        logger.error(e)
        return jsonify({"msg": "error"}), 500

# Logs не актуально
@app.route("/api/add_logs", methods=["POST"])
def log_event():
    check_auth_api()

    data = request.json
    now = datetime.datetime.now()
    user_id = data.get("user_id")
    status = data.get("status")


    true_bd_path = db.get_db_path_by_date(now)


    os.makedirs(os.path.dirname(true_bd_path), exist_ok=True)
    result_message = db.add_log(user_id, status)
    if result_message:
        code = 200
    else:
        code = 200
    return jsonify({
        "status": result_message,
        "id": user_id,
        "time": now
    }), code

# Dashboard
@app.route("/dashboard")
def dashboard_event():


    user_id = session['user_id']
    if session['role'] == 'admin':
        profile = db.get_admin_profile(user_id)
        user_name = "Admin"
    elif session['role'] == 'teacher':
        profile = cache_manager.get_global("teachers").get(user_id)
        user_name = profile['name']
    else:
        abort(403)

    try:
        logs_path = db.get_db_path_by_date(datetime.datetime.now())

        logs = []
        if os.path.exists(logs_path):
            with sqlite3.connect(logs_path) as conn:
                conn.row_factory = sqlite3.Row
                # Показываем последние 10 действий за сегодня в колледже
                logs = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 10").fetchall()

        return render_template("dashboard.html", profile=profile, user_name=user_name, logs=logs)

    except Exception as e:
        logger.error(e)
        return jsonify({"error"}), 500

@app.route("/api/analytics/user/<int:user_id>")
def api_user_stats(user_id):
    check_adm_session(session)
    try:
        end_date = datetime.datetime.now().strftime("%Y-%m-%d")
        start_date = (datetime.datetime.now() - datetime.timedelta(days=30)).strftime("%Y-%m-%d")

        stats = analytics.get_report(start_date, end_date, report_type="student", target_id=user_id)
        return jsonify(stats)
    except Exception as e:
        logger.error(e)
        return jsonify({"error"}), 500

# Groups
@app.route("/groups")
def groups_page():
    check_adm_session(session)
    try:
        all_users = cache_manager.get_global("users").values()
        groups_names = set(u.get('user_group') for u in all_users if u.get('user_group'))

        groups_data = []

        for g_name in groups_names:
            group_students = [u for u in all_users if u.get('user_group') == g_name]
            print(g_name)

            total_count = len(group_students)
            course = group_students[0].get('course') if group_students else "?"

            present_count = 0
            for s in group_students:
                if db.get_current_status(s['id']) == "Вошел":
                    present_count += 1

            groups_data.append({
                "name": g_name,
                "course": course,
                "total": total_count,
                "present": present_count
            })

        return render_template("groups.html", groups=groups_data)
    except Exception as e:
        logger.error(e)
        return jsonify({"message":"error"}), 500



@app.route("/group/<group_name>")
def group_detail(group_name):
    check_adm_session(session)
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")
        if not start_date or not end_date:
            current_date = datetime.datetime.now()
            start_date = current_date.replace(day=1).strftime("%Y-%m-%d")
            end_date = current_date.strftime("%Y-%m-%d")
        all_groups = cache_manager.get_global("groups").values()
        g_id = [g for g in all_groups if g['name'] == group_name]
        g_id = g_id[0]['id']
        data = analytics.get_report(start_date, end_date, report_type="group", target_id=group_name)

        return render_template("group_view.html", group_name=group_name, group_id=g_id, data=data)

    except Exception as e:
        logger.error(e)
        return jsonify({"error": "msg"}), 500



# Profiles
@app.route("/user/<int:user_id>")
def user_profile(user_id):
    check_adm_session(session)
    try:
        db.update_cache() 
        user = cache_manager.get_global("users").get(user_id)
        if not user:
            db.update_cache()
            user = cache_manager.get_global("users").get(user_id)
            if not user:
                return "Пользователь не найден", 404

        current_date = datetime.datetime.now()
        start_date = current_date.replace(day=1).strftime("%Y-%m-%d")
        end_date = current_date.strftime("%Y-%m-%d")

        user_data = analytics.get_report(start_date, end_date, report_type="student", target_id=user_id)

        total_days = user_data["summary"]["total_days"]
        u_calendar = user_data.get("calendar", {})
        # kpi
        present = len([p for p in u_calendar.values() if p["status"] == "Пришел"])
        lates = len([p for p in u_calendar.values() if p["status"] == "Опоздал"])
        n_days = total_days - (present + lates)
        kpi_data = {
            "presents": present,
            "lates": lates,
            "n_days": n_days
        }

        return render_template("user_profile.html", user=user, user_calendar=u_calendar, kpi=kpi_data)

    except Exception as e:
        logger.error(e)
        return jsonify({"error"}), 500


@app.route("/update_note/<int:user_id>", methods=["POST"])
def update_note_view(user_id):
    check_adm_session(session)
    new_note = request.form.get("note")

    user_data = get_user_or_abort(user_id)
    updated_data = dict(user_data)
    updated_data["note"] = new_note

    db.update_user_info(user_id, updated_data)
    db.update_cache()
    return redirect(f"/user/{user_id}")

@app.route('/user_photos/<path:filename>')
def get_user_photo(filename):  
    check_adm_session(session)
    
    base_dir = os.path.abspath("user_photos")
    final_path = os.path.abspath(os.path.join(user_photos_PATH, filename))
    logger.info(f'path: {final_path}')
    if os.path.exists(final_path):
        return send_file(final_path)
    return "Photo not found", 404



@app.route("/upload_photo/", methods=["POST"])
def upload_user_photo():
    check_adm_session(session)
    target_user_id = request.args.get('id')
    if not target_user_id:
        return jsonify({"status": "error", "message": "ID пользователя не указан"}), 400

    try:
        data = request.json
        photo_b64 = data.get("photo")
        if not photo_b64:
            return jsonify({"status": "error", "message": "Данные фото не получены"}), 400

        if "," in photo_b64:
            _, photo_b64 = photo_b64.split(',', 1)
        photo_bytes = base64.b64decode(photo_b64.strip())

        success, result = ai_client.extract_embedding(photo_bytes)

        if not success:
            return jsonify({"status": "error", "message": f"Ошибка ИИ: {result}"}), 400

        final_path = os.path.join(user_photos_PATH, f"{target_user_id}.jpg")
        with open(final_path, "wb") as f:
            f.write(photo_bytes)
        
        db.update_user_embedding(target_user_id, result.tobytes())
        
        ai_client.upd_service_db()
        
        return jsonify({"status": "success", "message": "Фото и эмбеддинг обновлены"}), 200

    except Exception as e:
        logger.error(f"Критический сбой API: {e}")
        return jsonify({"status": "error", "message": "Внутренняя ошибка сервера"}), 500




@app.route("/update_user/<int:user_id>", methods=["POST"])
def update_user(user_id):
    # Проверка авторизации
    check_adm_session(session)
    try:
        data = request.form
        logger.debug(f"json: {data}")
        db.update_user_info(user_id, data)
    except Exception as e:
        logger.error(e)
        return jsonify({"error"}), 500
    print(f"Админ обновил профиль ID {user_id}")
    return redirect(f"/user/{user_id}")


# Student event
@app.route("/students")
def all_students():
    # Проверка авторизации
    check_adm_session(session)
    try:
        all_users = cache_manager.get_global("users").values()
        students_data = []
        students = [u for u in all_users if u.get('role') == 'student']
        students_data = [
            {
                "id": u.get('id'),
                "name": u.get('name'),
                "user_group": u.get('user_group'),
                "course": u.get('course'),
                "status": db.get_current_status(u.get('id'))
            }
            for u in students
        ]
    except Exception as e:
        logger.error(e)
        return jsonify({"error"}), 500
    return render_template("students.html", students=students_data)

# Teachers event
@app.route("/teachers")
def get_all_teachers():
    check_adm_session(session)
    try:
        all_users = cache_manager.get_global("teachers").values()
        teachers = []
        students = [u for u in all_users if u.get('role') == 'teacher']
        for u in students:
            current_status = db.get_current_status(u['id'])

            teachers.append({
                "id": u.get('id'),  
                "name": u["name"],
                "user_group": u["users_group"],
                "status": current_status
            })
        return render_template("teachers.html", teachers=teachers)
    except Exception as e:
        logger.error(e)
        return jsonify({"msg":"error"}), 500
    
@app.route("/stats")
def analytics_groups_page():
    check_adm_session(session)
    return render_template("stats.html")

@app.route('/api/analytics/global_stats')
def api_global_stats():
    start = request.args.get('start')
    end = request.args.get('end')
    period = request.args.get('period', 'month')

    try:
        if not start or not end:
            raise ValueError

        datetime.datetime.strptime(start, "%Y-%m-%d")
        datetime.datetime.strptime(end, "%Y-%m-%d")

    except (ValueError, TypeError):
        print(f"⚠️ DEBUG: Некорректные параметры дат. Устанавливаю период 'week'.")

        end_dt = datetime.datetime.now()
        start_dt = end_dt - datetime.timedelta(days=7)

        start = start_dt.strftime("%Y-%m-%d")
        end = end_dt.strftime("%Y-%m-%d")
        period = 'week'
    report = analytics.get_report(start, end, report_type="global", period_type=period)
    return jsonify(report)


### Расписание ###
@app.route("/api/schedule/info", methods=["GET"])
def get_info_for_schedule():
    check_any_session(session)

    all_groups = cache_manager.get_global('groups') or {}
    all_teachers = cache_manager.get_global('teachers') or {}
    all_rooms = cache_manager.get_global('rooms') or {}



    g_dict = {str(g['id']): g['name'] for g in all_groups.values()}
    t_dict = {str(t['id']): t['name'] for t in all_teachers.values()}

    r_dict = {str(r['number']): dict(r) for r in all_rooms.values()}


    return jsonify({
        'status': 'success',
        'g_list': g_dict,
        't_list': t_dict,
        'r_list': r_dict
    })

@app.route("/api/schedule/change", methods=["GET"])
def schedule_change():
    check_adm_session(session)

    try:
        old_data = request.args.get("old_params") # подразумевает передачу параметров обновляемой  записи
        new_data = request.args.get("new") # подразумевает передачу ПОЛНОСТЬЮ уже в обнновленном виде
        try:
            old_g_id, old_date, old_number = old_data
        except Exception as e:
            logger.error(e)
            return jsonify({"status": "error", "msg": "не правильно указаны поисковые параметры редактирования"}), 400
        update_schedule_status, msg = db.update_schedule(old_g_id, old_date, old_number, new_data)
        if update_schedule_status == True:
            return jsonify({"status": "success"}), 200
        else:
            return jsonify({"status": "error", "msg": msg})
    except Exception as e:
        logger.error(e)
        return jsonify({"status": "error", "msg": "server error"}), 500




@app.route("/api/schedule/all", methods=["GET"])
def get_all_schedule():
    check_adm_session(session)
    all_schedule_tree = cache_manager.get_global('schedule')
    all_groups = cache_manager.get_global("groups")
    all_teachers = cache_manager.get_global("teachers")

    if not all_schedule_tree:
        return jsonify({"status": "empty", "data": {}})

    enriched_schedule = {
        str(group_name): {
            "group_name": all_groups.get(group_name, {}).get('name', f"Гр. {group_name}"),
            "days": {
                date: {
                    str(num): {
                        **lesson_data,
                        "teacher_full_name": all_teachers.get(lesson_data.get('teacher_id'), {}).get('name', '---')
                    } for num, lesson_data in lessons.items()
                } for date, lessons in dates.items()
            }
        } for group_name, dates in all_schedule_tree.items()
    }

    return jsonify({
        "status": "success",
        "schedule": enriched_schedule
    }), 200



def validate_schedule_data(data):
    try:
        #Список обязательных полей
        required_fields = ['subject', 'teacher_id', 'room', 'number', 'date']
        missing = [field for field in required_fields if field not in data]
        if missing: return False, f"Отсутствуют поля: {missing}"

        try:
            datetime.datetime.strptime(data['date'], '%d-%m-%Y')
        except ValueError:
            return False, "Неверный формат даты. Ожидается DD-MM-YYYY"

        if not isinstance(data.get('number'), int) or not (1 <= data.get('number') <= 6):
            return False, "Номер пары должен быть числом от 1 до 6"
        return True, None
    except Exception as e:
        logger.error(e)
        return False, "server errror"

@app.route("/schedule", methods=["GET"])
def schedule():
    check_adm_session(session)

    return render_template("schedule_panel.html")




@app.route('/api/schedule', methods=['GET'])
def get_group_schedule():
    check_any_session(session)
    group_name = request.args.get('group_id')

    try:
        date = request.args.get('date') 
        number = request.args.get('number') 
        if number != None:
            number = int(number)

        missing = db.get_schedule(group_name, date, number)
        if missing == None:
            return jsonify({'status': 'error', 'msg': 'Расписание не найденно.'}), 404
        else:
            return jsonify({'status': 'success', 'data': missing}), 200
    except Exception as e:
        logger.error(e)
        return jsonify({'status': 'server error'}), 500


@app.route('/api/schedule/create', methods=['POST'])
def add_schedule_record():
    check_adm_session(session)
    data = request.json
    group_name = request.args.get("group_id")


    try:
        status, msg = validate_schedule_data(data)
        if status != True:
            return jsonify({'status': 'error', 'msg': msg})

        missing = db.check_schedule(group_name, data['date'], data['number'])
        if missing != None: return jsonify({'status': 'error', 'msg': 'Такое расписание уже есть!'})

        missing = db.create_schedule(group_name, data)
        if missing != True: return jsonify({'status': 'error', 'msg': 'Ошибка добавления расписания попробуйте еще раз позже'})
        else:
            db.update_cache()
            return jsonify({"status": "success"})
    except Exception as e:
        logger.error(e)
        return jsonify({'status': 'server error'})


# Эндпоинт для обновления
@app.route('/api/schedule/update', methods=['PUT'])
def update_schedule_record():
    check_adm_session(session)
    data = request.json
    group_name = request.args.get('group_id')
    date = request.args.get('date')
    number = request.args.get('number')
    status, msg = validate_schedule_data(data)
    if status != True:
        return jsonify({'status': 'error', 'msg': msg})
    status, msg = db.update_schedule(group_name, date, number, data)
    if status != True:
        return jsonify({'status': 'error', 'msg': msg})

    else:
        db.update_cache()
        return jsonify({'status': 'success'})


# Эндпоинт для удаления 
@app.route('/api/schedule/delete', methods=['DELETE'])
def delete_schedule_record():
    group_name = request.args.get('group_id')
    date = request.args.get('date')
    number = request.args.get('number')
    check_adm_session(session)
    print(group_name, date, number)
    status, msg = db.delete_schedule(group_name, date, int(number))
    if status != True:
        return jsonify({'status': 'error', 'msg': msg})
    else:
        db.update_cache()
        return jsonify({'status': 'success'})

# РЕГИСТРАЦИЯ
def validate_registration_data(data, table_type):


    errors = []

    if not data:
        return False, ["Тело запроса пустое"]

    required_fields = {
        'users': ['name', 'login', 'pw', 'gender', 'birth', 'course', 'role', 'group'],
        'teachers': ['name', 'login', 'pw', 'phone', 'email'],
        'admins': ['login', 'pw', 'role']
    }

    fields_to_check = required_fields.get(table_type, [])

    missing = [field for field in fields_to_check if field not in data or not str(data[field]).strip()]
    if missing:
        errors.append(f"Отсутствуют обязательные поля: {', '.join(missing)}")

    login = data.get('login', '')
    email_regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

    if login and not re.match(email_regex, login):
        errors.append("Поле 'login' должно быть валидным email-адресом")

    pw = data.get('pw', '')
    if pw and len(str(pw)) < 6:
        errors.append("Пароль слишком короткий (минимум 6 символов)")


    male_vals = {"male", "мужской", "муж", "м", "муж.", "мужчина"}
    female_vals = {"female", "женский", "жен", "ж", "жен.", "женщина"}

    if str(data.get('gender') or '').strip().lower() in male_vals:
        data['gender'] = "male"
    elif str(data.get('gender') or '').strip().lower() in female_vals:
        data['gender'] = "female"
    else:
        data['gender'] = "unknown"
    if len(errors) > 0:
        status = False
    else: status = True
    return status, errors, data

@app.route("/register_panel", methods=["GET"])
def reg_panel():
    check_adm_session(session)
    return render_template("reg_panel.html")

@app.route("/admin-api/register-user", methods=["POST"])
def reg_user():
    check_adm_session(session)
    req_data = request.json
    reg_type = req_data.get("type")
    
    is_valid, errors, data = validate_registration_data(data=req_data, table_type=reg_type)
    if not is_valid:
        return jsonify({"status": "error", "msg": f"{errors}"})

    if reg_type in ["user", "teacher"]:
        photo_data = req_data.get("photo")
        if not photo_data:
            return jsonify({"status": "error", "msg": "Не передано фото!"}), 400

        if not isinstance(photo_data, list):
            photo_data = [photo_data]

        valid_embeddings = []
        first_photo_bytes = None

        try:
            for b64_str in photo_data:
                if "," in b64_str:
                    _, encoded_data = b64_str.split(',', 1)
                else:
                    encoded_data = b64_str
                
                photo_bytes = base64.b64decode(encoded_data.strip())
                
                if first_photo_bytes is None:
                    first_photo_bytes = photo_bytes

                status, result = ai_client.extract_embedding(photo_bytes)
                if status:
                    valid_embeddings.append(result)
                logger.info(result)


            if not valid_embeddings:
                return jsonify({"status": "error", "msg": "Ни одно фото не прошло проверку качества. Сделайте снимки при хорошем свете."}), 400

           
            #все векторы и нормализ лица 3D
            avg_emb = np.mean(valid_embeddings, axis=0)
            avg_emb = avg_emb / (np.linalg.norm(avg_emb) + 1e-10)
            
            embedding_blob = avg_emb.astype(np.float32).tobytes()
            new_user_id = db.register_user(data=req_data, embedding_blob=embedding_blob, type=reg_type)

            if not new_user_id:
                return jsonify({"status": "error", "msg": "Ошибка сохранения в БД"}), 500

            final_path = os.path.join(user_photos_PATH, f"{new_user_id}.jpg")
            with open(final_path, "wb") as f:
                f.write(first_photo_bytes)
            db.update_cache()
            db.update_all_qrs()
            users_cache = cache_manager.get_global("users") or {}
            teachers_cache = cache_manager.get_global("teachers") or {}
            ai_client.upd_service_db()
            return jsonify({"status": "success", "msg": f"{new_user_id}"}), 200
            

        except Exception as e:
            logger.error(e)
            if 'new_user_id' in locals() and new_user_id:
                db.delete_user(new_user_id) # Откат при падении
            return jsonify({"status": "error", "msg": f"{e}"}), 500

    if reg_type == "admin":
        try:
            status = db.register_user(data=data, embedding_blob=None, type=type)
            print(status)
            if status == False:
                return jsonify({"status": "error"}), 400
            else:
                db.update_cache()
                return jsonify({"status": "success", "msg": f"{status}"}), 200
        except Exception as e:
            logger.error(e)
            return jsonify({"status": "server error"}), 500


@app.route("/register", methods=["GET"])
def register_htmlka():
    #return render_template("register.html")
    return render_template("403.html")
    


@app.route("/login")
def login_user_render():
    return render_template("login_user.html")




@app.route("/api/login-pw", methods=["POST"])
def login_password():
    try:
        data = request.get_json()

        if not data:
            return jsonify({"success": False, "message": "No data provided"}), 400
        dashboard_url = ''
        login_name = data.get("login")
        password = data.get("password")

        def find_in_cache(target_login):
            for u_data in cache_manager.get_global("users").values():
                if u_data.get('login') == target_login:
                    return u_data, 'student'
            for a_data in cache_manager.get_global("admins").values():
                if a_data.get('login') == target_login:
                    return a_data, 'admin'
            for t_data in cache_manager.get_global("teachers").values():
                if t_data.get('login') == target_login:
                    return t_data, 'teacher'
            return None, None

        user, role = find_in_cache(login_name)
        if not user:
            db.update_cache()
            user, role = find_in_cache(login_name)

        if user and check_password_hash(user.get('pw', ''), password):
            session['user_id'] = user['id']
            session['role'] = role
            print(user)
            if role == "student":
                return jsonify({
                    "success": True,
                    "redirect_url": "/my-profile"
                }), 200
            elif role == "admin" or role == "teacher":
                return jsonify({
                    "success": True,
                    "redirect_url": "/dashboard"
                }), 200
            else:
                return jsonify({
                    "success": False,
                    "redirect_url": "/login"
                }), 401

        return jsonify({"success": False, "message": "Неверный логин или пароль"}), 401
    except Exception as e:
        logger.error(e)
        return jsonify({"success": False, "message": "Неверный логин или пароль"}), 400

@app.route("/user-api/get-qr", methods=["POST"])
def user_api_get_qr():
    try:
        check_user_session(session)
        uid = session['user_id']
        urole = session['role']
        print(uid, urole)
        qr_data = get_qr_from_id(uid, urole)
        print(qr_data)
        if qr_data != False:
            return jsonify({"msg": "succsess", "photo": qr_data['qr']}), 200
    except Exception as e:
        logger.error(e)
        return jsonify({"msg": "error"}), 500
@app.route("/user-api/get-info", methods=["POST"])
def user_api_get_info():
    try:
        check_user_session(session)
        uid = session['user_id']
        urole = session['role']
        if urole == "student":
            find_user = cache_manager.get_global("users").get(uid)
            find_user = (find_user["id"], find_user["name"], find_user["gender"],
                         find_user["birth_date"], find_user["user_group"],
                         find_user["course"], find_user["role"], find_user["note"])
            return jsonify(find_user)
        elif urole == "teacher":
            find_user = cache_manager.get_global("teachers").get(uid)
            find_user = (find_user["id"], find_user["name"], find_user["gender"],
                         find_user["birth_date"], find_user["users_group"],
                         find_user["room"], find_user["specialization"], find_user["description"], find_user['role'])
            return jsonify(find_user)
        else:
            return abort(403)
    except Exception as e:
        logger.error(e)
        return jsonify({"msg": "error"})


@app.route("/my-profile")
def my_profile():
    check_user_session(session)
    print(session)
    return render_template("my_profile.html")


@app.route("/api/verify-qr", methods=["POST"])
def api_qr_verify():
    try:
        data = request.json
        token = data.get("token")
        status, uid, role = get_qr_from_token(token)
        if status == False:
            return jsonify({"msg": "not found"}), 404
        if role == "student":
            find_user = cache_manager.get_global("users").get(uid)
            find_user = {'id': find_user["id"],
                         'name': find_user["name"],
                         'gender': find_user["gender"],
                         'birth_date': find_user["birth_date"],
                         'user_group': find_user["user_group"],
                         'course': find_user["course"],
                         'note': find_user["note"],
                         'role': find_user['role']}
            return jsonify(find_user), 200
        elif role == "teacher":
            find_user = cache_manager.get_global("teachers").get(uid)
            find_user = {'id': find_user["id"],
                         'name': find_user["name"],
                         'gender': find_user["gender"],
                         'birth_date': find_user["birth_date"],
                         'users_group': find_user["users_group"],
                         'room': find_user["room"],
                         'specialization': find_user["specialization"],
                         'description': find_user["description"],
                         'role': find_user['role']}

            return jsonify(find_user), 200
    except Exception as e:
        logger.error(e)
        return jsonify({"msg": "server error"}), 500



@app.route("/api/export_pdf")
def export_pdf():
    check_adm_session(session)

    start = request.args.get('start')
    end = request.args.get('end')

    raw_data = analytics.get_report(start, end, report_type="global")

    from pdf_generator_service import build_and_export_report
    pdf_bytes = build_and_export_report(raw_data, start, end)

    if pdf_bytes:
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"Orbit_Report_{start}.pdf"
        )
    return "Ошибка сборки отчета", 500


@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('login_user_render'))

    user_role = session.get('role')

    # Перенаправляем в зависимости от роли
    if user_role == 'admin':
        return redirect(url_for('dashboard_event'))
    elif user_role == 'teacher':
        return redirect(url_for('dashboard_event'))
    elif user_role == 'student':
        return redirect(url_for('my_profile'))

    return redirect(url_for('login_user_render'))

if __name__ == '__main__':
    db.update_all_qrs()
    db.update_sys_info(
    "UPDATE sys_info SET value = ? WHERE key = 'last_update_qrs'", 
    (datetime.datetime.now().strftime('%d-%m-%Y'),)
)
    def maintenance_task():
        logger.success("[OK] Start background snapshopt update worker")
        now = datetime.datetime.now()

        first_day_current_month = now.replace(day=1)
        last_month_date = first_day_current_month - datetime.timedelta(days=1)

        prev_year = last_month_date.strftime("%Y")
        prev_month = last_month_date.strftime("%m")

        analytics._load_snapshot(prev_year, prev_month)

    def qrs_manager():
        try:
            while True:
                sys_info = db.get_systemm_info()
                saved_date = sys_info.get('last_update_qrs')
                saved_date = datetime.datetime.strptime(saved_date, '%d-%m-%Y').date()
                if saved_date < datetime.datetime.now().date():
                    db.update_all_qrs()
                    logger.info("new day, update qrs")
                time.sleep(600)
        except Exception as e:
            logger.error(e)


    gateway = GatewayManager(on_event_callback=hub_control_helper)
    gateway.start_polling()
    threading.Thread(target=maintenance_task, daemon=True).start()
    socketio.run(app, host=config.host_addr, port=config.host_port, debug=False)
    # ssl_context=('cert.pem', 'key.pem')
