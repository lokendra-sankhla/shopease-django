from django.urls import path
from . import views
# Fixed words (manage, wishlist, review) come first,
# then the product slug, so a slug never hides them.
urlpatterns = [
    # Public pages
    path("", views.product_list, name="product_list"),
    # Search box suggestions (autocomplete)
    path("search/suggest/", views.search_suggest, name="search_suggest"),
    # Wishlist
    path("wishlist/", views.wishlist_list, name="wishlist_list"),
    path("wishlist/toggle/<str:pk>/", views.toggle_wishlist, name="toggle_wishlist"),
    path("wishlist/remove/<str:pk>/", views.remove_from_wishlist, name="remove_from_wishlist"),
    # Reviews
    path("review/edit/<str:pk>/", views.edit_review, name="edit_review"),
    path("review/delete/<str:pk>/", views.delete_review, name="delete_review"),
    # Admin pages
    path("manage/", views.manage_products, name="manage_products"),
    path("manage/add/", views.add_product, name="add_product"),
    path("manage/edit/<str:pk>/", views.edit_product, name="edit_product"),
    path("manage/delete/<str:pk>/", views.delete_product, name="delete_product"),
    path("manage/toggle/<str:pk>/", views.toggle_product, name="toggle_product"),
    path("manage/low-stock/", views.low_stock, name="low_stock"),
    path("manage/bulk-import/", views.bulk_import_products, name="bulk_import_products"),
    path("manage/bulk-import/template/", views.download_product_template, name="download_product_template"),
    # Product page (keep these last)
    path("<slug:slug>/", views.product_detail, name="product_detail"),
    path("<slug:slug>/review/", views.submit_review, name="submit_review"),
]
