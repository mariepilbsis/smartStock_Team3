from django.shortcuts import render, redirect
from django.http import HttpResponse
import mysql.connector
import csv
from user_admin.views import login_required, role_required
from smartstock.utils import log_audit

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password="",
        database="smartstock_db"
    )

@login_required
def product_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    branch_id   = request.GET.get('branch')
    category_id = request.GET.get('category')
    search      = request.GET.get('search', '')

    query = """
        SELECT p.id, p.sku, p.name, p.price, p.stock_qty, p.expiry_date,
               c.name AS category_name,
               b.name AS branch_name,
               s.name AS supplier_name,
               p.branch_id, p.category_id, p.supplier_id
        FROM products p
        LEFT JOIN categories c  ON p.category_id  = c.id
        LEFT JOIN branches   b  ON p.branch_id     = b.id
        LEFT JOIN suppliers  s  ON p.supplier_id   = s.id
        WHERE p.is_active = 1
    """
    params = []

    if user_role in (2, 3):
        query += " AND p.branch_id = %s"
        params.append(user_branch_id)
        branch_id = str(user_branch_id)

    if search:
        query += " AND (p.name LIKE %s OR p.sku LIKE %s)"
        params += [f'%{search}%', f'%{search}%']

    if user_role == 1 and branch_id:
        query += " AND p.branch_id = %s"
        params.append(branch_id)

    if category_id:
        query += " AND p.category_id = %s"
        params.append(category_id)

    query += " ORDER BY p.name ASC"
    cursor.execute(query, params)
    products = cursor.fetchall()

    for p in products:
        if p['stock_qty'] <= 50:
            p['status'] = 'Critical'
        elif p['stock_qty'] <= 100:
            p['status'] = 'Low'
        else:
            p['status'] = 'Sufficient'

    cursor.execute("SELECT * FROM categories")
    categories = cursor.fetchall()

    if user_role == 1:
        cursor.execute("SELECT * FROM branches")
    else:
        cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
    branches = cursor.fetchall()

    db.close()

    return render(request, 'product_catalog/product_list.html', {
        'products':          products,
        'categories':        categories,
        'branches':          branches,
        'search':            search,
        'selected_branch':   branch_id,
        'selected_category': category_id,
    })


@login_required
@role_required(1, 2)
def product_add(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    if request.method == 'POST':
        sku           = request.POST.get('sku')
        name          = request.POST.get('name')
        category_id   = request.POST.get('category_id')
        supplier_id   = request.POST.get('supplier_id') or None
        price         = request.POST.get('price')
        cost          = request.POST.get('cost') or 0
        stock_qty     = request.POST.get('stock_qty')
        expiry_date   = request.POST.get('expiry_date') or None
        units_per_box = request.POST.get('units_per_box') or 1

        branch_id = user_branch_id if user_role == 2 else request.POST.get('branch_id')
        unit = request.POST.get('unit') or None

        cursor.execute("""
            INSERT INTO products
                (sku, name, category_id, branch_id, supplier_id,
                 unit, units_per_box, price, cost, stock_qty, expiry_date, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
        """, (sku, name, category_id, branch_id, supplier_id,
              unit, units_per_box, price, cost, stock_qty, expiry_date))
        db.commit()

        log_audit(request, 'CREATE', 'products',
                  f'Added product "{name}" (SKU: {sku})')
        db.close()
        return redirect('product_list')

    cursor.execute("SELECT * FROM categories")
    categories = cursor.fetchall()

    if user_role == 1:
        cursor.execute("SELECT * FROM branches")
    else:
        cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
    branches = cursor.fetchall()

    cursor.execute("SELECT id, name FROM suppliers WHERE is_active = 1 ORDER BY name ASC")
    suppliers = cursor.fetchall()

    cursor.execute("SELECT sku FROM products ORDER BY id DESC LIMIT 1")
    last = cursor.fetchone()
    if last:
        last_num = int(last['sku'][1:]) + 1
        next_sku = f"P{last_num:03d}"
    else:
        next_sku = "P001"

    db.close()
    return render(request, 'product_catalog/product_form.html', {
        'categories': categories,
        'branches':   branches,
        'suppliers':  suppliers,
        'next_sku':    next_sku,
        'action':      'add',
        'is_manager':  user_role == 2,
    })


@login_required
@role_required(1, 2)
def product_edit(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    cursor.execute("SELECT * FROM products WHERE id = %s", (id,))
    product = cursor.fetchone()

    if user_role in (2, 3) and product and int(product['branch_id']) != int(user_branch_id):
        db.close()
        return redirect('product_list')

    if request.method == 'POST':
        name          = request.POST.get('name')
        category_id   = request.POST.get('category_id')
        supplier_id   = request.POST.get('supplier_id') or None
        price         = request.POST.get('price')
        cost          = request.POST.get('cost') or 0
        stock_qty     = request.POST.get('stock_qty')
        expiry_date   = request.POST.get('expiry_date') or None
        units_per_box = request.POST.get('units_per_box') or 1

        branch_id = user_branch_id if user_role == 2 else request.POST.get('branch_id')
        unit = request.POST.get('unit') or None

        cursor.execute("""
            UPDATE products
            SET name=%s, category_id=%s, branch_id=%s, supplier_id=%s,
                unit=%s, units_per_box=%s, price=%s, cost=%s,
                stock_qty=%s, expiry_date=%s
            WHERE id=%s
        """, (name, category_id, branch_id, supplier_id,
              unit, units_per_box, price, cost, stock_qty, expiry_date, id))
        db.commit()

        log_audit(request, 'UPDATE', 'products',
                  f'Updated product "{name}" (ID: {id})')
        db.close()
        return redirect('product_list')

    cursor.execute("SELECT * FROM categories")
    categories = cursor.fetchall()

    if user_role == 1:
        cursor.execute("SELECT * FROM branches")
    else:
        cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
    branches = cursor.fetchall()

    cursor.execute("SELECT id, name FROM suppliers WHERE is_active = 1 ORDER BY name ASC")
    suppliers = cursor.fetchall()
    db.close()

    return render(request, 'product_catalog/product_form.html', {
        'product':    product,
        'categories': categories,
        'branches':   branches,
        'suppliers':  suppliers,
        'action':     'edit',
        'is_manager': user_role == 2,
    })


@login_required
@role_required(1)
def product_delete(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    cursor.execute("SELECT name, sku FROM products WHERE id = %s", (id,))
    p = cursor.fetchone()
    label = f'"{p["name"]}" (SKU: {p["sku"]})' if p else f'ID: {id}'

    cursor.execute("UPDATE products SET is_active = 0 WHERE id = %s", (id,))
    db.commit()

    log_audit(request, 'DELETE', 'products',
              f'Deactivated product {label}')
    db.close()
    return redirect('product_list')


@login_required
def product_detail(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    cursor.execute("""
        SELECT p.*, c.name AS category_name, b.name AS branch_name,
               s.name AS supplier_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN branches   b ON p.branch_id    = b.id
        LEFT JOIN suppliers  s ON p.supplier_id  = s.id
        WHERE p.id = %s
    """, (id,))
    product = cursor.fetchone()

    if user_role in (2, 3) and product and int(product['branch_id']) != int(user_branch_id):
        db.close()
        return redirect('product_list')

    cursor.execute("""
        SELECT sm.*, u.username AS updated_by
        FROM stock_movements sm
        LEFT JOIN users u ON sm.updated_by = u.id
        WHERE sm.product_id = %s
        ORDER BY sm.timestamp DESC LIMIT 10
    """, (id,))
    movements = cursor.fetchall()
    db.close()

    return render(request, 'product_catalog/product_detail.html', {
        'product':   product,
        'movements': movements,
    })


@login_required
def export_csv(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    query = """
        SELECT p.sku, p.name, c.name AS category, b.name AS branch,
               s.name AS supplier, p.price, p.cost,
               p.stock_qty, p.expiry_date
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN branches   b ON p.branch_id    = b.id
        LEFT JOIN suppliers  s ON p.supplier_id  = s.id
        WHERE p.is_active = 1
    """
    params = []

    if user_role in (2, 3):
        query += " AND p.branch_id = %s"
        params.append(user_branch_id)

    query += " ORDER BY p.name"
    cursor.execute(query, params)
    products = cursor.fetchall()
    db.close()

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename=\"products.csv\"'
    writer = csv.writer(response)
    writer.writerow(['SKU', 'Product Name', 'Category', 'Branch',
                     'Supplier', 'Price', 'Cost', 'Stock Qty', 'Expiry Date'])
    for p in products:
        writer.writerow([
            p['sku'], p['name'], p['category'], p['branch'],
            p['supplier'] or '—', p['price'], p['cost'],
            p['stock_qty'], p['expiry_date']
        ])
    return response