from django.shortcuts import render
import mysql.connector
from user_admin.views import login_required, role_required

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1", user="root", password="", database="smartstock_db"
    )

@login_required
@role_required(1)
def audit_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    module   = request.GET.get('module', '')
    action   = request.GET.get('action', '')
    username = request.GET.get('username', '')

    query = "SELECT * FROM audit_logs WHERE 1=1"
    params = []

    if module:
        query += " AND module = %s"
        params.append(module)
    if action:
        query += " AND action = %s"
        params.append(action)
    if username:
        query += " AND username LIKE %s"
        params.append(f'%{username}%')

    query += " ORDER BY created_at DESC LIMIT 200"
    cursor.execute(query, params)
    logs = cursor.fetchall()
    db.close()

    return render(request, 'audit_trail/audit_list.html', {
        'logs': logs,
        'selected_module': module,
        'selected_action': action,
        'search_username': username,
    })