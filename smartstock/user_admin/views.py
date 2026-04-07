from django.shortcuts import render, redirect
from django.http import HttpResponse
import mysql.connector
import bcrypt
from functools import wraps
from smartstock.utils import log_audit

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password="",
        database="smartstock_db"
    )

# ── RBAC Decorators ──
def login_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.session.get('user_id'):
            return redirect('login')
        return view_func(request, *args, **kwargs)
    return wrapper

def role_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            user_role = request.session.get('user_role')
            if int(user_role) not in [int(r) for r in allowed_roles]:
                return redirect('access_denied')
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator

# ── Views ──
def login_view(request):
    if request.method == 'POST':
        email    = request.POST.get('email')
        password = request.POST.get('password')
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute("""
            SELECT u.*, b.name as branch_name
            FROM users u
            LEFT JOIN branches b ON u.branch_id = b.id
            WHERE u.email = %s AND u.is_active = 1
        """, (email,))
        user = cursor.fetchone()
        db.close()
        if user and bcrypt.checkpw(password.encode('utf-8'), user['hashed_password'].encode('utf-8')):
            request.session['user_id'] = user['id']
            request.session['user_name'] = user['username']
            request.session['user_role'] = user['role_id']
            request.session['user_branch_id'] = user['branch_id']
            request.session['user_branch_name'] = user.get('branch_name', '')
            return redirect('report_dashboard')
        else:
            return render(request, 'user_admin/login.html', {'error': 'Invalid email or password'})
    return render(request, 'user_admin/login.html')

def logout_view(request):
    request.session.flush()
    return redirect('login')

def access_denied(request):
    return render(request, 'user_admin/access_denied.html')

@login_required
def user_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("""
        SELECT u.id, u.username, u.email, u.status, u.last_login,
               u.permissions,
               r.id as role_id, r.name as role_name,
               b.id as branch_id, b.name as branch_name
        FROM users u
        LEFT JOIN roles r ON u.role_id = r.id
        LEFT JOIN branches b ON u.branch_id = b.id
        WHERE u.is_active = 1
    """)
    users = cursor.fetchall()
    cursor.execute("SELECT * FROM roles")
    roles = cursor.fetchall()
    cursor.execute("SELECT * FROM branches")
    branches = cursor.fetchall()
    db.close()

    permission_matrix = [
        {'label': 'View Dashboard',    'owner': True,  'manager': True,  'clerk': True,  'sysadmin': True},
        {'label': 'View Inventory',    'owner': True,  'manager': True,  'clerk': True,  'sysadmin': True},
        {'label': 'Add Products',      'owner': True,  'manager': True,  'clerk': False, 'sysadmin': False},
        {'label': 'Edit Products',     'owner': True,  'manager': True,  'clerk': False, 'sysadmin': False},
        {'label': 'Delete Products',   'owner': True,  'manager': False, 'clerk': False, 'sysadmin': False},
        {'label': 'Update Stock',      'owner': True,  'manager': True,  'clerk': True,  'sysadmin': False},
        {'label': 'View Reports',      'owner': True,  'manager': True,  'clerk': False, 'sysadmin': True},
        {'label': 'Manage Users',      'owner': True,  'manager': False, 'clerk': False, 'sysadmin': True},
        {'label': 'System Settings',   'owner': True,  'manager': False, 'clerk': False, 'sysadmin': True},
        {'label': 'Approve Inventory', 'owner': True,  'manager': True,  'clerk': False, 'sysadmin': False},
        {'label': 'Data Backup',       'owner': True,  'manager': False, 'clerk': False, 'sysadmin': True},
    ]

    return render(request, 'user_admin/user_list.html', {
        'users': users,
        'roles': roles,
        'branches': branches,
        'permission_matrix': permission_matrix,
    })

@login_required
@role_required(1, 4)
def user_add(request):
    if request.method == 'POST':
        username  = request.POST.get('username')
        email     = request.POST.get('email')
        role_id   = request.POST.get('role_id')
        branch_id = request.POST.get('branch_id')

        perms = []
        if request.POST.get('perm_forecasts'): perms.append('forecasts')
        if request.POST.get('perm_inventory'): perms.append('inventory')
        if request.POST.get('perm_team'):      perms.append('team')
        if request.POST.get('perm_reports'):   perms.append('reports')
        if request.POST.get('perm_billing'):   perms.append('billing')
        permissions = ','.join(perms)

        db = get_db()
        cursor = db.cursor()
        cursor.execute("""
            INSERT INTO users (username, email, role_id, branch_id, permissions, status)
            VALUES (%s, %s, %s, %s, %s, 'Active')
        """, (username, email, role_id, branch_id, permissions))
        db.commit()
        log_audit(request, 'CREATE', 'users',
                  f'Created user "{username}" with role ID: {role_id}')
        db.close()
    return redirect('user_list')  # ← always redirect, POST or not

@login_required
@role_required(1, 4)
def user_edit(request, id):
    if request.method == 'POST':
        username  = request.POST.get('username')
        email     = request.POST.get('email')
        role_id   = request.POST.get('role_id')
        branch_id = request.POST.get('branch_id')
        status    = request.POST.get('status')

        perms = []
        if request.POST.get('perm_forecasts'): perms.append('forecasts')
        if request.POST.get('perm_inventory'): perms.append('inventory')
        if request.POST.get('perm_team'):      perms.append('team')
        if request.POST.get('perm_reports'):   perms.append('reports')
        if request.POST.get('perm_billing'):   perms.append('billing')
        permissions = ','.join(perms)

        db = get_db()
        cursor = db.cursor()
        cursor.execute("""
            UPDATE users
            SET username=%s, email=%s, role_id=%s, branch_id=%s,
                status=%s, permissions=%s
            WHERE id=%s
        """, (username, email, role_id, branch_id, status, permissions, id))
        db.commit()
        log_audit(request, 'UPDATE', 'users',
                  f'Updated user "{username}" (ID: {id})')
        db.close()
    return redirect('user_list')  # ← always redirect, POST or not

@login_required
@role_required(1)
def user_delete(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("SELECT username FROM users WHERE id = %s", (id,))
    user = cursor.fetchone()
    username = user['username'] if user else f'ID:{id}'
    cursor.execute("UPDATE users SET is_active = 0 WHERE id = %s", (id,))
    db.commit()
    log_audit(request, 'DELETE', 'users',
              f'Deactivated user "{username}" (ID: {id})')
    db.close()
    return redirect('user_list')

@login_required
@role_required(1, 4)
def system_settings(request):
    return render(request, 'user_admin/settings.html')