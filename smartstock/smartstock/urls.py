from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('user_admin.urls')),           # login page = homepage
    path('products/', include('product_catalog.urls')),
    path('inventory/', include('inventory_ops.urls')),
    path('alerts/', include('low_stock.urls')),
    path('reports/', include('reports.urls')),
    path('audit/', include('audit_trail.urls')),
    path('suppliers/', include('supplier_management.urls')),
    path('purchase-orders/', include('purchase_orders.urls')),
]