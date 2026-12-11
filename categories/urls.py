from django.urls import path
from . import views

urlpatterns = [
    # Public pages
    path("", views.category_list, name="category_list"),
    path("c/<slug:slug>/", views.category_detail, name="category_detail"),
    # Admin pages
    path("manage/", views.manage_categories, name="manage_categories"),
    path("manage/add/", views.add_category, name="add_category"),
    path("manage/edit/<str:pk>/", views.edit_category, name="edit_category"),
    path("manage/delete/<str:pk>/", views.delete_category, name="delete_category"),
    path("manage/toggle/<str:pk>/", views.toggle_category, name="toggle_category"),
]
