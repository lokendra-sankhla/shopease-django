from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path("guest/", views.guest_view, name="guest"),
    path("logout/", views.logout_view, name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/sales/", views.dashboard_sales, name="dashboard_sales"),
    path("secret-login/<str:token>/", views.admin_magic_login, name="admin_magic_login"),
    path("profile/", views.edit_profile, name="edit_profile"),
]
