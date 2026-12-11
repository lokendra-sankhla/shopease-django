from django.urls import path
from . import views
# Fixed words (checkout, placed, track, manage) come first,
# then the encrypted order id.
urlpatterns = [
    # Customer
    path("", views.my_orders, name="my_orders"),
    path("checkout/", views.checkout, name="checkout"),
    path("placed/<str:pk>/", views.order_confirmation, name="order_confirmation"),
    path("track/", views.guest_lookup, name="guest_lookup"),
    # Online payment (Razorpay)
    path("razorpay/webhook/", views.razorpay_webhook, name="razorpay_webhook"),
    path("pay/<str:pk>/checkout/", views.razorpay_checkout, name="razorpay_checkout"),
    path("pay/<str:pk>/demo/", views.demo_pay, name="demo_pay"),
    path("paid/<str:pk>/", views.payment_return, name="payment_return"),
    path("unpaid/<str:pk>/", views.payment_cancelled, name="payment_cancelled"),
    path("pay/<str:pk>/", views.pay_now, name="pay_now"),
    # Admin
    path("manage/", views.admin_orders, name="admin_orders"),
    path("manage/report/", views.admin_daily_report, name="admin_daily_report"),
    path("manage/<str:pk>/", views.admin_order_detail, name="admin_order_detail"),
    path("manage/<str:pk>/status/", views.admin_update_status, name="admin_update_status"),
    # One order (keep these last)
    path("<str:pk>/", views.order_detail, name="order_detail"),
    path("<str:pk>/cancel/", views.cancel_my_order, name="cancel_my_order"),
    path("<str:pk>/invoice/", views.invoice_pdf, name="invoice_pdf"),
]
