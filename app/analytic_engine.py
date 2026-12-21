import os
import json
import sqlite3
import time
from datetime import datetime, timedelta
import threading
from collections import defaultdict
from loguru import logger
logger.add(f"logs/analytic_engine.log", rotation="100 MB", compression="zip")
from cache_script import cache_manager
from config_manager import config

user_db_path = config.database_path



class AnalyticsEngine:
    def __init__(self, logs_root="logs"):
        self.logs_root = logs_root
        self.memory_cache = {}
        self.cache_ttl = 1800
        self.lock = threading.Lock()
        threading.Thread(target=self.cache_worker, daemon=True).start()

    def get_report(self, start_str, end_str, report_type="global", target_id=None, period_type='month'):
        start_perf = time.perf_counter()

        t_id = int(target_id) if target_id and str(target_id).isdigit() else target_id

        raw_events = self._get_combined_raw_data(start_str, end_str)

        if report_type == "student" and t_id:
            report = self._report_student_profile(raw_events, t_id)
        elif report_type == "group" and target_id:
            report = self._report_group_profile(raw_events, target_id)
        elif report_type == "global":
            report = self._report_global_dashboard(raw_events, period_type)
        else:
            return {"error": "Неверный тип отчета"}

        execution_time = (time.perf_counter() - start_perf) * 1000
        report["engine_meta"] = {
            "engine_name": "Orbit Analytic",
            "version": "2.2.0-stable",
            "processing_time": f"{round(execution_time, 2)} ms",
            "developer": "BOD1KK"
        }
        return report

    def _get_combined_raw_data(self, start, end):
        combined_events = {}
        current_dt = datetime.strptime(start, "%Y-%m-%d")
        end_date = datetime.strptime(end, "%Y-%m-%d")

        while current_dt <= end_date:
            day_str = current_dt.strftime("%Y-%m-%d")
            snapshot = self._load_snapshot(current_dt.year, current_dt.month)

            if snapshot and "events" in snapshot:
                combined_events[day_str] = snapshot["events"].get(day_str, [])
            else:
                combined_events[day_str] = []
            current_dt += timedelta(days=1)
        return combined_events

    def _load_snapshot(self, year, month):

        cache_key = f"{year}_{str(month).zfill(2)}"


        data = cache_manager.get_global('snapshots').get(cache_key)

        snapshots = cache_manager.get_global('snapshots')
        if snapshots is not None and cache_key in snapshots:
            return snapshots[cache_key]

        data = self._load_snapshot_from_disk(str(year), str(month))

        if data:
            cache_manager.set_memory(cache_key, data)
        return data

    def _load_snapshot_from_disk(self, year, month):
        m_fixed = str(month).zfill(2)
        folder_path = os.path.join(self.logs_root, year, m_fixed)
        json_path = os.path.join(folder_path, f"snapshot_{m_fixed}.json")

        if os.path.exists(json_path):
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                pass

        if os.path.exists(folder_path):
            virtual_snapshot = {"events": {}}
            db_files = [f for f in os.listdir(folder_path) if f.endswith('.db')]

            for db_file in db_files:
                try:
                    date_str = db_file.replace('.db', '').replace('_', '-')
                    db_path = os.path.join(folder_path, db_file)

                    with sqlite3.connect(db_path) as conn:
                        cursor = conn.cursor()
                        day_data = cursor.execute("SELECT user_id, status, timestamp FROM logs").fetchall()
                        virtual_snapshot["events"][date_str] = [[int(row[0]), row[1].strip().lower(), row[2]] for row in
                                                                day_data]
                except:
                    continue

            if virtual_snapshot["events"]:
                try:
                    with open(json_path, 'w', encoding='utf-8') as f:
                        json.dump(virtual_snapshot, f, ensure_ascii=False)
                except:
                    pass
                return virtual_snapshot
        return None


    def _report_student_profile(self, raw_events, student_id):
            u_id = int(student_id)
            user_info = cache_manager.get_global("users").get(u_id, {"name": "Unknown", "user_group": "N/A"})

            calendar_res = {}
            total_present = 0
            total_lates = 0
            total_days = len(raw_events) or 1

            for day, events in raw_events.items():
                in_times = [e[2] for e in events if e[0] == u_id and e[1] in ["вошел", "вход"]]

                if in_times:
                    first_in = min(in_times)
                    is_late = first_in > "08:30:00"
                    calendar_res[day] = {"status": "Опоздал" if is_late else "Пришел", "time": first_in}
                    total_present += 1
                    if is_late: total_lates += 1
                else:
                    calendar_res[day] = {"status": "н", "time": None}

            return {
                "students_name": user_info.get("name"),
                "group": user_info.get("user_group"),
                "summary": {
                    "present_days": total_present,
                    "lates": total_lates,
                    "attendance_rate": f"{round((total_present / total_days) * 100)}%",
                    "total_days": total_days
                },
                "calendar": calendar_res
            }


    def _report_group_profile(self, raw_events, group_name):
            group_students = [u for u in cache_manager.get_global("users").values()
                              if u.get('user_group') == group_name and u.get('role') == "student"]

            if not group_students: return {"error": f"Группа {group_name} не найдена или пуста"}

            group_ids = {u['id'] for u in group_students}
            student_accum = {sid: {"presents": 0, "lates": 0, "name": cache_manager.get_global("users")[sid]['name']} for sid in
                             group_ids}
            group_calendar = {}
            total_days = len(raw_events) or 1

            for day, events in raw_events.items():
                day_map = defaultdict(list)
                for e in events:
                    if e[0] in group_ids and e[1] in ["вошел", "вход"]:
                        day_map[e[0]].append(e[2])

                presents_today = 0
                lates_today = 0

                for sid in group_ids:
                    times = day_map.get(sid)
                    if times:
                        presents_today += 1
                        student_accum[sid]["presents"] += 1
                        if min(times) > "08:30:00":
                            lates_today += 1
                            student_accum[sid]["lates"] += 1

                rate = round((presents_today / len(group_ids)) * 100)
                group_calendar[day] = {"rate": rate, "present": presents_today, "lates": lates_today,
                                       "total": len(group_ids)}

            student_stats_list = [
                {
                    "id": sid,
                    "name": data["name"],
                    "attendance": f"{round((data['presents'] / total_days) * 100)}%",
                    "presents": data["presents"],
                    "lates": data["lates"]
                } for sid, data in student_accum.items()
            ]

            avg_rate = sum(int(s['attendance'].replace('%', '')) for s in student_stats_list) // len(group_ids)


            return {
                "": group_name,
                "group_name": group_name,
                "summary": {
                    "total_students": len(group_ids),
                    "avg_attendance": f"{avg_rate}%",
                    "total_present": sum(s['presents'] for s in student_stats_list),
                    "total_lates": sum(s['lates'] for s in student_stats_list)
                },
                "students_table": student_stats_list,
                "chart_data": group_calendar
            }

    def _report_global_dashboard(self, raw_events, period_type='month'):
        #ппредварительная индексациия студент
        students_by_group = defaultdict(list)
        student_to_course = {}
        for u_id, u_info in cache_manager.get_global("users").items():
            if u_info.get("role") == "student":
                group = u_info.get("user_group", "Unknown")
                students_by_group[group].append(u_id)
                student_to_course[u_id] = u_info.get("course", "1")

        all_groups = list(students_by_group.keys())
        group_stats = {g: {"presents": 0, "lates": 0, "total_slots": 0} for g in all_groups}
        buckets = defaultdict(lambda: {"sum_rate": 0, "pres": 0, "late": 0, "total": 0, "count": 0})

        # счетчики для курс
        course_perf = defaultdict(lambda: {"pres": 0, "total": 0})

        scale = 'months' if period_type == 'year' else 'days'
        if period_type == 'custom':
            scale = 'days' if len(raw_events) <= 31 else 'months'

        for day, events in raw_events.items():
            dt = datetime.strptime(day, "%Y-%m-%d")
            key = dt.strftime("%Y-%m") if scale == 'months' else day

            day_presents = defaultdict(list)
            for e in events:
                if e[1] in ["вошел", "вход"]:
                    day_presents[e[0]].append(e[2])

            for group, s_ids in students_by_group.items():
                group_presents_count = 0
                group_lates_count = 0

                present_in_group = [day_presents[sid] for sid in s_ids if sid in day_presents]

                for times in present_in_group:
                    group_presents_count += 1
                    if min(times) > "08:30:00":
                        group_lates_count += 1

                for sid in s_ids:
                    c = student_to_course.get(sid, "1")
                    course_perf[c]["total"] += 1
                    if sid in day_presents:
                        course_perf[c]["pres"] += 1

                day_rate = (group_presents_count / len(s_ids) * 100) if s_ids else 0
                group_stats[group]["presents"] += group_presents_count
                group_stats[group]["lates"] += group_lates_count
                group_stats[group]["total_slots"] += len(s_ids)

                buckets[key]["sum_rate"] += day_rate
                buckets[key]["pres"] += group_presents_count
                buckets[key]["late"] += group_lates_count
                buckets[key]["total"] += len(s_ids)
                buckets[key]["count"] += 1

        timeline_labels = sorted(buckets.keys())
        timeline_data = [
            {
                "y": round(buckets[k]["sum_rate"] / buckets[k]["count"]) if buckets[k]["count"] > 0 else 0,
                "presents": buckets[k]["pres"],
                "lates": buckets[k]["late"],
                "absents": max(0, buckets[k]["total"] - buckets[k]["pres"])
            } for k in timeline_labels
        ]

        ranked_groups = []
        for g, data in group_stats.items():
            rate = round(data["presents"] / data["total_slots"] * 100) if data["total_slots"] > 0 else 0
            ranked_groups.append({"name": g, "rate": str(rate)})
        ranked_groups.sort(key=lambda x: int(x["rate"]), reverse=True)

        males_count = len(
            [u for u in cache_manager.get_global("users").values() if u.get('gender') == 'male' and u.get('role') == 'student'])
        females_count = len(
            [u for u in cache_manager.get_global("users").values() if u.get('gender') == 'female' and u.get('role') == 'student'])

        # 4. Данные курса (Radar)
        radar_labels = [f"{c} курс" for c in sorted(course_perf.keys())]
        radar_values = [round((v["pres"] / v["total"]) * 100) if v["total"] > 0 else 0 for c, v in
                        sorted(course_perf.items())]

        total_presents = sum(g["presents"] for g in group_stats.values())
        total_lates = sum(g["lates"] for g in group_stats.values())
        avg_total_rate = sum(int(g["rate"]) for g in ranked_groups) // len(ranked_groups) if ranked_groups else 0

        return {
            "attendance_total": avg_total_rate,
            "lates_total": total_lates,
            "total_students": len(student_to_course),
            "total_visits": total_presents,
            "timeline_labels": timeline_labels,
            "timeline_data": timeline_data,
            "gender_data": [males_count, females_count],
            "course_data": {
                "labels": radar_labels,
                "values": radar_values
            },
            "top_groups": ranked_groups[:5],
            "worst_groups": ranked_groups[-5:][::-1],
            "full_ranked_groups": ranked_groups
        }

    def cache_worker(self):
        while True:
            try:
                target_keys = [(datetime.now() - timedelta(days=i * 30)).strftime("%Y_%m") for i in range(12)]
                for key in target_keys:
                    exists = key in cache_manager.get_global("snapshots")

                    if not exists:
                        y, m = key.split("_")
                        data = self._load_snapshot_from_disk(y, m)
                        if data:
                            cache_manager.get_global("snapshots")[key] = data
                time.sleep(60)
            except Exception as e:
                logger.error(f"Ошибка в cache_worker: {e}")

            time.sleep(600)