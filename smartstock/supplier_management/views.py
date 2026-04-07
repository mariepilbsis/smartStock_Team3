from django.shortcuts import render, redirect
from smartstock.utils import log_audit
import mysql.connector
from user_admin.views import login_required, role_required

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1", user="root", password="", database="smartstock_db"
    )

@login_required
@role_required(1, 2, 3)   # admin, manager, staff can view list
def supplier_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute(
        "SELECT * FROM suppliers WHERE is_active = 1 ORDER BY name ASC"
    )
    suppliers = cursor.fetchall()
    db.close()
    return render(request, 'supplier_management/supplier_list.html', {
        'suppliers': suppliers
    })

@login_required
@role_required(1, 2)      # only admin, manager can add
def supplier_add(request):
    if request.method == 'POST':
        name           = request.POST.get('name')
        contact_person = request.POST.get('contact_person')
        phone          = request.POST.get('phone')
        email          = request.POST.get('email')
        address        = request.POST.get('address')

        db = get_db()
        cursor = db.cursor()
        cursor.execute("""
            INSERT INTO suppliers (name, contact_person, phone, email, address)
            VALUES (%s, %s, %s, %s, %s)
        """, (name, contact_person, phone, email, address))
        db.commit()
        log_audit(request, 'CREATE', 'suppliers', f'Added supplier "{name}"')
        db.close()
        return redirect('supplier_list')

    return render(request, 'supplier_management/supplier_form.html', {'action': 'add'})

@login_required
@role_required(1, 2)      # only admin, manager can edit
def supplier_edit(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    if request.method == 'POST':
        name           = request.POST.get('name')
        contact_person = request.POST.get('contact_person')
        phone          = request.POST.get('phone')
        email          = request.POST.get('email')
        address        = request.POST.get('address')

        cursor.execute("""
            UPDATE suppliers
            SET name=%s, contact_person=%s, phone=%s, email=%s, address=%s
            WHERE id=%s
        """, (name, contact_person, phone, email, address, id))
        db.commit()
        log_audit(request, 'UPDATE', 'suppliers', f'Updated supplier "{name}" (ID: {id})')
        db.close()
        return redirect('supplier_list')

    cursor.execute("SELECT * FROM suppliers WHERE id = %s", (id,))
    supplier = cursor.fetchone()
    db.close()
    return render(request, 'supplier_management/supplier_form.html', {
        'supplier': supplier, 'action': 'edit'
    })

@login_required
@role_required(1)         # only admin can delete/deactivate
def supplier_delete(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("SELECT name FROM suppliers WHERE id = %s", (id,))
    s = cursor.fetchone()
    name = s['name'] if s else f'ID:{id}'
    cursor.execute("UPDATE suppliers SET is_active = 0 WHERE id = %s", (id,))
    db.commit()
    log_audit(request, 'DELETE', 'suppliers', f'Deactivated supplier "{name}" (ID: {id})')
    db.close()
    return redirect('supplier_list')