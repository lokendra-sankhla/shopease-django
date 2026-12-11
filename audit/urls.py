from django.urls import path
from . import views

urlpatterns = [
    path("", views.audit_list, name="audit_list"),
    path("export/", views.audit_export, name="audit_export"),
    path("notifications/", views.audit_notifications, name="audit_notifications"),
    path("notifications/read/", views.audit_notifications_read, name="audit_notifications_read"),
    path("<str:pk>/", views.audit_detail, name="audit_detail"),
]
