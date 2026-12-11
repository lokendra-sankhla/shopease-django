from django.contrib import admin
from .models import Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "customer_name", "status", "payment_status", "total", "created_at")
    list_filter = ("status", "payment_status")
    search_fields = ("order_number", "customer_name", "email")
    inlines = [OrderItemInline]
