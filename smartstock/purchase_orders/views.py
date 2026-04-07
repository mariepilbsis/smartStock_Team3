from django.shortcuts import render, redirect
from django.http import JsonResponse
from smartstock.utils import log_audit
import mysql.connector
import json
from user_admin.views import login_required, role_required
from datetime import date


def get_db():
    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password="",
        database="smartstock_db",
    )


def generate_po_number(cursor):
    year = date.today().year
    cursor.execute(
        "SELECT COUNT(*) as cnt FROM purchase_orders WHERE YEAR(created_at) = %s",
        (year,),
    )
    count = cursor.fetchone()["cnt"] + 1
    return f"PO-{year}-{str(count).zfill(3)}"


VALID_TRANSITIONS = {
    "Draft": ["Ordered", "Cancelled"],
    "Ordered": ["Received", "Disputed", "Cancelled"],
    "Disputed": ["Received", "Ordered", "Cancelled"],
    "Received": [],
    "Cancelled": [],
}


def get_user_context(request):
    role_id = request.session.get("user_role")
    branch_id = request.session.get("user_branch_id")
    return role_id, branch_id


@login_required
@role_required(1, 2, 3, 4)
def po_list(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    role_id, user_branch_id = get_user_context(request)

    branch_filter = request.GET.get("branch", "")
    status_filter = request.GET.get("status", "")
    search = request.GET.get("search", "")

    query = """
        SELECT po.*, s.name as supplier_name, b.name as branch_name,
               COUNT(pi.id) as item_count,
               COALESCE(SUM(pi.quantity * pi.unit_cost), 0) as total
        FROM purchase_orders po
        LEFT JOIN suppliers s ON po.supplier_id = s.id
        LEFT JOIN branches b ON po.branch_id = b.id
        LEFT JOIN po_items pi ON po.id = pi.po_id
        WHERE 1=1
    """
    params = []

    # Branch restriction
    if role_id in (2, 3, 4):
        query += " AND po.branch_id = %s"
        params.append(user_branch_id)
        branch_filter = str(user_branch_id) if user_branch_id is not None else ""
    else:
        if branch_filter:
            query += " AND po.branch_id = %s"
            params.append(branch_filter)

    if status_filter:
        query += " AND po.status = %s"
        params.append(status_filter)

    if search:
        query += " AND (po.po_number LIKE %s OR s.name LIKE %s)"
        params += [f"%{search}%", f"%{search}%"]

    query += " GROUP BY po.id ORDER BY po.created_at DESC"

    try:
        cursor.execute(query, params)
        orders = cursor.fetchall()

        # Branch dropdown options
        if role_id in (2, 3, 4):
            cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
        else:
            cursor.execute("SELECT * FROM branches ORDER BY name")
        branches = cursor.fetchall()

    finally:
        db.close()

    return render(
        request,
        "purchase_orders/po_list.html",
        {
            "purchase_orders": orders,
            "branches": branches,
            "branch_filter": branch_filter,
            "status_filter": status_filter,
            "status_choices": ["Draft", "Ordered", "Received", "Disputed", "Cancelled"],
            "search": search,
        },
    )


@login_required
@role_required(1, 2)
def po_create(request):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    role_id, user_branch_id = get_user_context(request)

    if request.method == "POST":
        supplier_id = request.POST.get("supplier_id")
        branch_id = request.POST.get("branch_id")
        order_date = request.POST.get("order_date")
        expected_delivery = request.POST.get("expected_delivery") or None
        notes = request.POST.get("notes", "")
        action = request.POST.get("action", "draft")

        # Force manager to their own branch
        if role_id == 2:
            branch_id = user_branch_id

        product_ids = request.POST.getlist("product_id[]")
        quantities = request.POST.getlist("quantity[]")  # qty in BOXES

        valid_items = [pid for pid in product_ids if pid]
        if not valid_items:
            cursor.execute("SELECT * FROM suppliers WHERE is_active = 1 ORDER BY name")
            suppliers = cursor.fetchall()

            if role_id == 2:
                cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
            else:
                cursor.execute("SELECT * FROM branches ORDER BY name")
            branches = cursor.fetchall()

            cursor.execute(
                """
                SELECT id, name, sku,
                       COALESCE(cost, 0) as cost,
                       COALESCE(units_per_box, 1) as units_per_box
                FROM products
                WHERE is_active = 1
                ORDER BY name
                """
            )
            products = cursor.fetchall()

            db.close()
            return render(
                request,
                "purchase_orders/po_create.html",
                {
                    "suppliers": suppliers,
                    "branches": branches,
                    "products": products,
                    "products_json": json.dumps(products, default=str),
                    "today": date.today().isoformat(),
                    "error": "Please add at least one item to the purchase order.",
                },
            )

        status = "Ordered" if action == "order" else "Draft"
        po_number = generate_po_number(cursor)

        cursor.execute(
            """
            INSERT INTO purchase_orders
            (po_number, branch_id, supplier_id, order_date, expected_delivery, status, notes, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                po_number,
                branch_id,
                supplier_id,
                order_date,
                expected_delivery,
                status,
                notes,
                request.session.get("user_id"),
            ),
        )
        db.commit()
        po_id = cursor.lastrowid

        for i in range(len(product_ids)):
            if not product_ids[i]:
                continue

            qty_boxes = float(quantities[i]) if quantities[i] else 0
            if qty_boxes <= 0:
                continue

            cursor.execute(
                """
                SELECT COALESCE(cost, 0) as cost,
                       COALESCE(units_per_box, 1) as units_per_box
                FROM products
                WHERE id = %s
                """,
                (product_ids[i],),
            )
            product_data = cursor.fetchone()

            if not product_data:
                continue

            unit_cost = float(product_data["cost"])
            units_per_box = int(product_data["units_per_box"])
            total_units = qty_boxes * units_per_box

            cursor.execute(
                """
                INSERT INTO po_items (po_id, product_id, quantity, unit_cost)
                VALUES (%s, %s, %s, %s)
                """,
                (po_id, product_ids[i], total_units, unit_cost),
            )

        db.commit()

        log_audit(
            request,
            "CREATE",
            "purchase_orders",
            f"Created PO {po_number} (Status: {status})",
        )

        db.close()
        return redirect("po_list")

    # GET
    cursor.execute("SELECT * FROM suppliers WHERE is_active = 1 ORDER BY name")
    suppliers = cursor.fetchall()

    if role_id == 2:
        cursor.execute("SELECT * FROM branches WHERE id = %s", (user_branch_id,))
    else:
        cursor.execute("SELECT * FROM branches ORDER BY name")
    branches = cursor.fetchall()

    cursor.execute(
        """
        SELECT id, name, sku,
               COALESCE(cost, 0) as cost,
               COALESCE(units_per_box, 1) as units_per_box
        FROM products
        WHERE is_active = 1
        ORDER BY name
        """
    )
    products = cursor.fetchall()

    db.close()
    return render(
        request,
        "purchase_orders/po_create.html",
        {
            "suppliers": suppliers,
            "branches": branches,
            "products": products,
            "products_json": json.dumps(products, default=str),
            "today": date.today().isoformat(),
        },
    )


@login_required
@role_required(1, 2, 3, 4)
def po_detail(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    role_id, user_branch_id = get_user_context(request)

    cursor.execute(
        """
        SELECT po.*, s.name as supplier_name, s.contact_person, s.phone, s.address,
               b.name as branch_name
        FROM purchase_orders po
        LEFT JOIN suppliers s ON po.supplier_id = s.id
        LEFT JOIN branches b ON po.branch_id = b.id
        WHERE po.id = %s
        """,
        (id,),
    )
    po = cursor.fetchone()

    if not po:
        db.close()
        return redirect("po_list")

    # Branch restriction for non-owner roles
    if role_id in (2, 3, 4) and po["branch_id"] != user_branch_id:
        db.close()
        return redirect("po_list")

    cursor.execute(
        """
        SELECT pi.*, p.name as product_name, p.sku, p.units_per_box,
               (pi.quantity * pi.unit_cost) as subtotal
        FROM po_items pi
        JOIN products p ON pi.product_id = p.id
        WHERE pi.po_id = %s
        """,
        (id,),
    )
    items = cursor.fetchall()

    total = sum(float(item["subtotal"]) for item in items)
    db.close()

    return render(
        request,
        "purchase_orders/po_detail.html",
        {
            "po": po,
            "items": items,
            "total": total,
            "valid_transitions": VALID_TRANSITIONS.get(po["status"], []),
        },
    )


@login_required
@role_required(1, 2)
def po_update_status(request, id):
    if request.method != "POST":
        return redirect("po_detail", id=id)

    new_status = request.POST.get("status")
    dispute_reason = (request.POST.get("dispute_reason") or "").strip()

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        role_id, user_branch_id = get_user_context(request)

        cursor.execute(
            "SELECT po_number, status, branch_id FROM purchase_orders WHERE id = %s",
            (id,),
        )
        po = cursor.fetchone()

        if not po:
            return redirect("po_list")

        # Manager can only update POs within their assigned branch
        if role_id == 2 and po["branch_id"] != user_branch_id:
            return redirect("po_list")

        allowed = VALID_TRANSITIONS.get(po["status"], [])
        if new_status not in allowed:
            return redirect("po_detail", id=id)

        if new_status == "Disputed":
            if not dispute_reason:
                return redirect("po_detail", id=id)

            cursor.execute(
                """
                UPDATE purchase_orders
                SET status = %s, dispute_reason = %s
                WHERE id = %s
                """,
                (new_status, dispute_reason, id),
            )
        else:
            cursor.execute(
                """
                UPDATE purchase_orders
                SET status = %s, dispute_reason = NULL
                WHERE id = %s
                """,
                (new_status, id),
            )

        db.commit()

        if new_status == "Disputed":
            log_audit(
                request,
                "UPDATE",
                "purchase_orders",
                f'Changed PO {po["po_number"]} status to Disputed (Reason: {dispute_reason})',
            )
        else:
            log_audit(
                request,
                "UPDATE",
                "purchase_orders",
                f'Changed PO {po["po_number"]} status to {new_status}',
            )

        if new_status == "Received":
            cursor.execute("SELECT * FROM po_items WHERE po_id = %s", (id,))
            items = cursor.fetchall()

            for item in items:
                cursor.execute(
                    """
                    INSERT INTO inventory (product_id, branch_id, quantity)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)
                    """,
                    (
                        item["product_id"],
                        po["branch_id"],
                        item["quantity"],
                    ),
                )

            db.commit()

            log_audit(
                request,
                "UPDATE",
                "inventory",
                f'Stock updated from PO {po["po_number"]}',
            )

        return redirect("po_detail", id=id)

    finally:
        db.close()


@login_required
@role_required(1, 2, 3, 4)
def get_supplier_info(request, id):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    cursor.execute("SELECT * FROM suppliers WHERE id = %s", (id,))
    supplier = cursor.fetchone()
    db.close()
    return JsonResponse(supplier or {})