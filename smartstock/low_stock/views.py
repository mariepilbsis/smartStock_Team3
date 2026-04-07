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
def alert_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role = int(request.session.get('user_role', 0))
    user_branch_id = request.session.get('user_branch_id')

    branch_condition = ""
    params = []

    # Only non-owners are branch-restricted
    if user_role != 1 and user_branch_id:
        branch_condition = "AND p.branch_id = %s"
        params = [user_branch_id]
        cursor.execute("SELECT name FROM branches WHERE id = %s", (user_branch_id,))
        branch_result = cursor.fetchone()
        branch_name = branch_result['name'] if branch_result else None
    else:
        branch_name = None  # owner sees all branches

    # Low stock alerts
    cursor.execute(f"""
        SELECT p.id, p.sku, p.name, p.stock_qty, p.expiry_date,
               b.name as branch_name, c.name as category_name
        FROM products p
        LEFT JOIN branches b ON p.branch_id = b.id
        LEFT JOIN categories c ON p.category_id = c.id
        WHERE p.is_active = 1 AND p.stock_qty <= 100 {branch_condition}
        ORDER BY p.stock_qty ASC
    """, params)
    low_stock = cursor.fetchall()

    for p in low_stock:
        p['alert_type'] = 'Critical' if p['stock_qty'] <= 50 else 'Low Stock'

    # Expiring within 30 days
    cursor.execute(f"""
        SELECT p.id, p.sku, p.name, p.stock_qty, p.expiry_date,
               b.name as branch_name,
               DATEDIFF(p.expiry_date, CURDATE()) as days_left
        FROM products p
        LEFT JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active = 1
          AND p.expiry_date IS NOT NULL
          AND p.expiry_date <= DATE_ADD(CURDATE(), INTERVAL 30 DAY)
          AND p.expiry_date >= CURDATE()
          {branch_condition}
        ORDER BY p.expiry_date ASC
    """, params)
    expiring = cursor.fetchall()

    # Already expired
    cursor.execute(f"""
        SELECT p.id, p.sku, p.name, p.stock_qty, p.expiry_date,
               b.name as branch_name
        FROM products p
        LEFT JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active = 1
          AND p.expiry_date IS NOT NULL
          AND p.expiry_date < CURDATE()
          {branch_condition}
        ORDER BY p.expiry_date ASC
    """, params)
    expired = cursor.fetchall()

    db.close()

    return render(request, 'low_stock/alert_list.html', {
        'low_stock': low_stock,
        'expiring': expiring,
        'expired': expired,
        'branch_name': branch_name,
        'total_alerts': len(low_stock) + len(expiring) + len(expired),
    })

@login_required
@role_required(1, 2)
def set_threshold(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        low_threshold = request.POST.get('low_threshold')
        critical_threshold = request.POST.get('critical_threshold')

        # Upsert threshold
        cursor.execute("""
            INSERT INTO thresholds (product_id, low_threshold, critical_threshold)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                low_threshold = %s,
                critical_threshold = %s
        """, (product_id, low_threshold, critical_threshold,
              low_threshold, critical_threshold))
        db.commit()
        db.close()
        return redirect('alert_list')

    cursor.execute("""
        SELECT p.id, p.name, p.sku, p.stock_qty,
               t.low_threshold, t.critical_threshold
        FROM products p
        LEFT JOIN thresholds t ON p.id = t.product_id
        WHERE p.is_active = 1
        ORDER BY p.name
    """)
    products = cursor.fetchall()
    db.close()

    return render(request, 'low_stock/threshold_settings.html', {
        'products': products,
    })

@login_required
def resolve_alert(request, id):
    # You can later implement logic to mark an alert as resolved
    return redirect('alert_list')

def get_alert_count(request=None):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_branch_id = None
    user_role = None
    if request is not None:
        user_role = int(request.session.get('user_role', 0))
        user_branch_id = request.session.get('user_branch_id')

    branch_condition = ""
    params = []

    # Only non-admins are restricted
    if user_role != 1 and user_branch_id:
        branch_condition = "AND branch_id = %s"
        params = [user_branch_id]

    cursor.execute(f"""
        SELECT 
            (SELECT COUNT(*) FROM products 
             WHERE is_active=1 AND stock_qty <= 100 {branch_condition}) +
            (SELECT COUNT(*) FROM products 
             WHERE is_active=1 AND expiry_date IS NOT NULL 
               AND expiry_date <= DATE_ADD(CURDATE(), INTERVAL 30 DAY) 
               AND expiry_date >= CURDATE()
               {branch_condition}) +
            (SELECT COUNT(*) FROM products 
             WHERE is_active=1 AND expiry_date IS NOT NULL 
               AND expiry_date < CURDATE()
               {branch_condition})
        AS total
    """, params * 3)
    result = cursor.fetchone()
    db.close()
    return result['total'] if result else 0