from django.urls import path
from . import views

urlpatterns = [
    path('', views.inventory_dashboard, name='inventory_dashboard'),
    path('update/', views.stock_update, name='stock_update'),
    path('history/', views.inventory_history, name='inventory_history'),
]