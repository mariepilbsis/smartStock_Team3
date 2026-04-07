from django.shortcuts import render, redirect
from django.http import HttpResponse
import mysql.connector
from user_admin.views import login_required, role_required

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password="",
        database="smartstock_db"
    )

@login_required
def inventory_dashboard(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("""
        SELECT p.id, p.sku, p.name, p.stock_qty,
               c.name as category_name,
               b.name as branch_name,
               p.expiry_date
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active = 1
        ORDER BY p.stock_qty ASC
    """)
    products = cursor.fetchall()

    cursor.execute("SELECT * FROM branches")
    branches = cursor.fetchall()
    db.close()

    # Add status label to each product
    for p in products:
        if p['stock_qty'] <= 50:
            p['status'] = 'Critical'
        elif p['stock_qty'] <= 100:
            p['status'] = 'Low'
        else:
            p['status'] = 'Sufficient'

    return render(request, 'inventory_ops/inventory_dashboard.html', {
        'products': products,
        'branches': branches
    })

@login_required
@role_required(1, 2, 3)
def stock_update(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    if request.method == 'POST':
        product_id      = request.POST.get('product_id')
        branch_id       = request.POST.get('branch_id')
        qty             = int(request.POST.get('quantity_change', 0))
        adjustment_type = request.POST.get('adjustment_type', 'add')
        reason          = request.POST.get('reason')
        price           = request.POST.get('price') or None
        updated_by      = request.session.get('user_id')

        # Convert to negative if deducting
        change_qty = qty if adjustment_type == 'add' else -qty

        # Update stock quantity
        cursor.execute("""
            UPDATE products
            SET stock_qty = stock_qty + %s
            WHERE id = %s
        """, (change_qty, product_id))

        # Log the movement (with price if column exists)
        cursor.execute("""
            INSERT INTO stock_movements
            (product_id, branch_id, change_qty, reason, updated_by)
            VALUES (%s, %s, %s, %s, %s)
        """, (product_id, branch_id, change_qty, reason, updated_by))

        db.commit()
        db.close()
        return redirect('inventory_dashboard')

    cursor.execute("SELECT id, sku, name, stock_qty FROM products WHERE is_active = 1")
    products = cursor.fetchall()
    cursor.execute("SELECT * FROM branches")
    branches = cursor.fetchall()
    db.close()

    return render(request, 'inventory_ops/stock_update_form.html', {
        'products': products,
        'branches': branches
    })

@login_required
def inventory_history(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("""
        SELECT sm.id, sm.change_qty, sm.reason, sm.timestamp,
               p.name as product_name, p.sku,
               b.name as branch_name,
               u.username as updated_by
        FROM stock_movements sm
        LEFT JOIN products p ON sm.product_id = p.id
        LEFT JOIN branches b ON sm.branch_id = b.id
        LEFT JOIN users u ON sm.updated_by = u.id
        ORDER BY sm.timestamp DESC
    """)
    movements = cursor.fetchall()
    db.close()
    return render(request, 'inventory_ops/inventory_history.html', {
        'movements': movements
    })