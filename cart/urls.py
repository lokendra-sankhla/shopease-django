from django.urls import path
from . import views

urlpatterns = [
    path("", views.cart_view, name="cart_view"),
    path("add/", views.add_to_cart, name="add_to_cart"),
    path("item/update/<str:pk>/", views.update_cart_item, name="update_cart_item"),
    path("item/remove/<str:pk>/", views.remove_cart_item, name="remove_cart_item"),
    path("checkout/options/", views.checkout_options, name="checkout_options"),
]
