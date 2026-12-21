import os
from datetime import datetime
from flask import render_template

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GTK_BIN_DIR = os.path.join(BASE_DIR, 'custom_libs', 'bin')
FONTS_DIR = os.path.join(BASE_DIR, 'custom_libs', 'etc', 'fonts')


def initialize_pdf_engine():
    if not os.path.exists(GTK_BIN_DIR): return False
    if hasattr(os, 'add_dll_directory'):
        try:
            os.add_dll_directory(GTK_BIN_DIR)
        except:
            pass
    os.environ['PATH'] = GTK_BIN_DIR + os.pathsep + os.environ['PATH']
    os.environ['FONTCONFIG_FILE'] = os.path.join(FONTS_DIR, 'fonts.conf')
    return True


ENGINE_READY = initialize_pdf_engine()
try:
    from weasyprint import HTML
except:
    HTML = None


def create_detailed_analytics(labels, timeline, groups):

    daily_details = [
        {
            "date": date,
            "rate": day['y'],
            "summary": f"Пришло: {day.get('presents', 0)} | Опоздало: {day.get('lates', 0)} | Прогулы: {day.get('absents', 0)}",
            "trend": (f"+{round(day['y'] - prev['y'], 1)}%" if prev and day['y'] > prev['y']
                      else f"-{round(prev['y'] - day['y'], 1)}%" if prev and day['y'] < prev['y']
            else "Стабильно" if prev else "Старт периода")
        }
        for date, day, prev in zip(labels, timeline, [None] + timeline[:-1])
    ]

    return daily_details, groups


def build_and_export_report(stats_data, start_date, end_date):
    if not HTML or not ENGINE_READY: return None

    detailed_logs, ranked_list = create_detailed_analytics(
        stats_data.get('timeline_labels', []),
        stats_data.get('timeline_data', []),
        stats_data.get('full_ranked_groups', [])
    )

    try:
        rendered_html = render_template(
            'report_template.html',
            start_date=start_date,
            end_date=end_date,
            attendance_total=stats_data.get('attendance_total', 0),
            total_visits=stats_data.get('total_visits', 0),
            lates_total=stats_data.get('lates_total', 0),
            total_students=stats_data.get('total_students', 0),
            detailed_logs=detailed_logs,
            ranked_groups=ranked_list,
            report_id=f"ORBIT-{datetime.now().strftime('%y%m%d%H%M')}"
        )
        return HTML(string=rendered_html, base_url=BASE_DIR).write_pdf()
    except Exception as e:
        print(f"[-] PDF Error: {e}")
        return None