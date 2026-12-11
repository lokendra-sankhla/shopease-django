"""
API mode of the category pages: the same templates, filled from the FastAPI service.
Twins of category_list and category_detail in categories/views.py, plugged in with @use_api.
"""
from urllib.parse import quote

from django.shortcuts import render

from config.data_source import api_get
from products.api_data import card_row, category_info, category_node
from products.utils import LOAD_LIMIT, cards_response


def category_list(request):
    tree = api_get(request, "/api/categories")

    return render(request, "categories/category_list.html", {
        "categories": [category_node(node) for node in tree["results"]],
    })


def category_detail(request, slug):
    offset = 0

    if request.GET.get("ajax") == "1":
        text = request.GET.get("offset", "0")
        offset = int(text) if text.isdigit() else 0

    data = api_get(request, f"/api/categories/c/{quote(slug, safe='')}", {
        "offset": offset,
        "limit": LOAD_LIMIT,
    })

    items = [card_row(row) for row in data["products"]]

    if request.GET.get("ajax") == "1":
        return cards_response(request, items, data["has_more"])

    # The API lists the category itself last; the page wants only its parents
    parents = data["breadcrumbs"][:-1]

    return render(request, "categories/category_detail.html", {
        "category": category_info(data["category"], parents[-1]["id"] if parents else None),
        "breadcrumbs": parents,
        "subcategories": [category_info(sub) for sub in data["subcategories"]],
        "products": items,
        "has_more": data["has_more"],
        "product_count": data["product_count"],
    })
