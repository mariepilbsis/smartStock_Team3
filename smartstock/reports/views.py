from django.shortcuts import render
from django.http import HttpResponse
import mysql.connector
import csv
from user_admin.views import login_required, role_required
from datetime import date, timedelta
import json

def get_db():
    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password="",
        database="smartstock_db"
    )

@login_required
@role_required(1, 2, 3, 4)
def report_dashboard(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role      = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')

    is_manager = user_role in (2, 3)

    # No alias — simple FROM products/sales (no JOIN)
    branch_filter_sql  = "AND branch_id = %s" if is_manager else ""
    avg_sales_filter   = "AND branch_id = %s" if is_manager else ""
    branch_params      = (user_branch_id,) if is_manager else ()

    # With alias p — JOIN queries using products p
    branch_q = "AND p.branch_id = %s" if is_manager else ""

    # With alias s — JOIN queries using sales s
    sales_branch_q = "AND s.branch_id = %s" if is_manager else ""

    # Total products
    cursor.execute(
        f"SELECT COUNT(*) as total FROM products WHERE is_active=1 {branch_filter_sql}",
        branch_params
    )
    total_products = cursor.fetchone()['total']

    # Low stock count
    cursor.execute(
        f"SELECT COUNT(*) as total FROM products WHERE is_active=1 AND stock_qty <= 100 {branch_filter_sql}",
        branch_params
    )
    low_stock_count = cursor.fetchone()['total']

    # Inventory value
    cursor.execute(
        f"SELECT SUM(price * stock_qty) as total FROM products WHERE is_active=1 {branch_filter_sql}",
        branch_params
    )
    inventory_value = round(cursor.fetchone()['total'] or 0)

    # Per-branch product counts
    cursor.execute(f"""
        SELECT b.name, COUNT(p.id) as cnt
        FROM products p JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active=1 {branch_q} GROUP BY b.name
    """, branch_params)
    branch_counts = {r['name']: r['cnt'] for r in cursor.fetchall()}

    # Per-branch low stock
    cursor.execute(f"""
        SELECT b.name, COUNT(p.id) as cnt
        FROM products p JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active=1 AND p.stock_qty <= 100 {branch_q} GROUP BY b.name
    """, branch_params)
    branch_low = {r['name']: r['cnt'] for r in cursor.fetchall()}

    # Per-branch inventory value
    cursor.execute(f"""
        SELECT b.name, ROUND(SUM(p.price * p.stock_qty)) as val
        FROM products p JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active=1 {branch_q} GROUP BY b.name
    """, branch_params)
    branch_values = {r['name']: int(r['val'] or 0) for r in cursor.fetchall()}

    # Avg daily sales — FROM sales only, no alias
    cursor.execute(f"""
        SELECT ROUND(SUM(total_amount) / 30) as avg_daily
        FROM sales
        WHERE sale_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) {avg_sales_filter}
    """, branch_params)
    avg_daily_sales = int(cursor.fetchone()['avg_daily'] or 0)

    # Stock turnover — has alias s via JOIN
    cursor.execute(f"""
        SELECT ROUND(SUM(s.qty_sold) / NULLIF(AVG(p.stock_qty), 0), 1) as turnover
        FROM sales s JOIN products p ON s.product_id = p.id
        WHERE s.sale_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) {sales_branch_q}
    """, branch_params)
    stock_turnover = cursor.fetchone()['turnover'] or 0

    # Cash flow risk
    low_pct = (low_stock_count / total_products * 100) if total_products else 0
    if low_pct >= 30:
        cash_flow_risk = 'High';   risk_color = '#DC2626'
    elif low_pct >= 15:
        cash_flow_risk = 'Medium'; risk_color = '#D97706'
    else:
        cash_flow_risk = 'Low';    risk_color = '#059669'

    # Sales trend by branch (last 30 days) — has alias s via JOIN
    cursor.execute(f"""
        SELECT b.name as branch, s.sale_date, SUM(s.total_amount) as daily_total
        FROM sales s JOIN branches b ON s.branch_id = b.id
        WHERE s.sale_date >= DATE_SUB(CURDATE(), INTERVAL 29 DAY) {sales_branch_q}
        GROUP BY b.name, s.sale_date ORDER BY s.sale_date ASC
    """, branch_params)
    raw_sales = cursor.fetchall()

    today       = date.today()
    date_labels = [(today - timedelta(days=i)).strftime('%b %d') for i in range(29, -1, -1)]
    date_keys   = [(today - timedelta(days=i)).strftime('%Y-%m-%d') for i in range(29, -1, -1)]

    sales_map = {}
    for row in raw_sales:
        key = (row['branch'], str(row['sale_date']))
        sales_map[key] = float(row['daily_total'])

    all_branches   = list(branch_counts.keys()) or ['Tarcan', 'Makinabang', 'Tiaong']
    branch_colors  = {'Tarcan': '#3B82F6', 'Makinabang': '#10B981', 'Tiaong': '#8B5CF6'}
    default_colors = ['#3B82F6', '#10B981', '#8B5CF6', '#F59E0B', '#EF4444']

    chart_datasets = []
    for i, branch in enumerate(all_branches):
        color = branch_colors.get(branch, default_colors[i % len(default_colors)])
        data  = [sales_map.get((branch, dk), 0) for dk in date_keys]
        chart_datasets.append({
            'label': branch, 'data': data,
            'borderColor': color, 'pointBackgroundColor': color,
        })

    # Top sellers — has alias s via JOIN
    cursor.execute(f"""
        SELECT p.sku, p.name, b.name as branch_name,
               SUM(s.qty_sold) as total_sold,
               ROUND((SUM(s.qty_sold) / 30), 0) as daily_avg,
               ROUND(((SUM(s.qty_sold) - LAG(SUM(s.qty_sold)) OVER (ORDER BY SUM(s.qty_sold))) /
                   NULLIF(LAG(SUM(s.qty_sold)) OVER (ORDER BY SUM(s.qty_sold)), 0)) * 100, 0) as growth
        FROM sales s
        JOIN products p ON s.product_id = p.id
        JOIN branches b ON p.branch_id = b.id
        WHERE s.sale_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) {sales_branch_q}
        GROUP BY p.id, p.sku, p.name, b.name
        ORDER BY total_sold DESC LIMIT 3
    """, branch_params)
    top_sellers = cursor.fetchall()

    # Category stacked bar — has alias p via JOIN
    cursor.execute(f"""
        SELECT c.name as category, b.name as branch,
               SUM(p.price * p.stock_qty) as val
        FROM products p
        JOIN categories c ON p.category_id = c.id
        JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active=1 {branch_q}
        GROUP BY c.name, b.name ORDER BY c.name
    """, branch_params)
    raw_cat = cursor.fetchall()
    cat_map = {}
    for row in raw_cat:
        cat = row['category']
        if cat not in cat_map:
            cat_map[cat] = {b: 0 for b in all_branches}
        if row['branch'] in cat_map[cat]:
            cat_map[cat][row['branch']] = int(row['val'] or 0)
    category_chart = [
        {'name': k, 'total': sum(v.values()), **v}
        for k, v in cat_map.items()
    ]

    # Store alerts — has alias p via JOIN
    cursor.execute(f"""
        SELECT p.name, p.sku, p.stock_qty, b.name as branch_name
        FROM products p JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active=1 AND p.stock_qty <= 100 {branch_q}
        ORDER BY p.stock_qty ASC LIMIT 5
    """, branch_params)
    stock_alerts = cursor.fetchall()

    db.close()

    return render(request, 'reports/report_dashboard.html', {
        'total_products':   total_products,
        'low_stock_count':  low_stock_count,
        'inventory_value':  inventory_value,
        'branch_counts':    branch_counts,
        'branch_low':       branch_low,
        'branch_values':    branch_values,
        'avg_daily_sales':  avg_daily_sales,
        'stock_turnover':   stock_turnover,
        'cash_flow_risk':   cash_flow_risk,
        'risk_color':       risk_color,
        'chart_labels':     json.dumps(date_labels),
        'chart_datasets':   json.dumps(chart_datasets),
        'top_sellers':      top_sellers,
        'category_chart':   category_chart,
        'all_branches':     all_branches,
        'stock_alerts':     stock_alerts,
        'is_manager':       is_manager,
    })

@login_required
@role_required(1, 2, 4)
def report_scheduled(request):
    return render(request, 'reports/report_export.html')

@login_required
@role_required(1, 2, 4)
def report_export(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    user_role      = int(request.session.get('user_role'))
    user_branch_id = request.session.get('user_branch_id')
    is_manager     = user_role == 2

    branch_filter_sql = "AND p.branch_id = %s" if is_manager else ""
    branch_params     = (user_branch_id,) if is_manager else ()

    cursor.execute(f"""
        SELECT p.sku, p.name, c.name as category, b.name as branch,
               p.price, p.stock_qty, p.expiry_date
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN branches b ON p.branch_id = b.id
        WHERE p.is_active = 1 {branch_filter_sql}
        ORDER BY p.name
    """, branch_params)
    products = cursor.fetchall()
    db.close()

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="inventory_report.csv"'
    writer = csv.writer(response)
    writer.writerow(['SKU', 'Product Name', 'Category', 'Branch', 'Price', 'Stock Qty', 'Expiry Date'])
    for p in products:
        writer.writerow([p['sku'], p['name'], p['category'], p['branch'],
                         p['price'], p['stock_qty'], p['expiry_date']])
    return response

@login_required
def report_preview(request, report_type):
    return HttpResponse(f"{report_type} Preview - coming soon")