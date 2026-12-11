"""
API mode of the product pages: the same templates, filled from the FastAPI service
instead of the database. Each function here is the twin of a view in products/views.py
(product_list, product_detail) and is plugged in with @use_api.

Raise ApiUnavailable (api_get does) and the normal database view takes over.
"""
from urllib.parse import quote

from django.http import JsonResponse
from django.shortcuts import render

from config.data_source import api_get
from config.utils import decrypt_pk

from .api_data import card_row, detail_row, image_rows, review_row, variant_row
from .utils import LOAD_LIMIT, cards_response, get_recently_viewed, to_decimal


def _offset(request):
    """The 'Load more' position (?ajax=1&offset=N), like products.utils.load_more_chunk."""
    if request.GET.get("ajax") != "1":
        return 0

    text = request.GET.get("offset", "0")

    return int(text) if text.isdigit() else 0


def _category_choices(rows):
    """The API's flat category list -> [{'pk', 'slug', 'path': 'Electronics > Mobiles'}] for the filter box."""
    by_id = {row["id"]: row for row in rows}
    choices = []

    for row in rows:
        names = [row["name"]]
        parent_id = row["parent_id"]

        # Walk up to the top (a parent that is not in the list stops the walk)
        while parent_id in by_id:
            names.append(by_id[parent_id]["name"])
            parent_id = by_id[parent_id]["parent_id"]

        choices.append({"pk": row["id"], "slug": row["slug"], "path": " > ".join(reversed(names))})

    choices.sort(key=lambda choice: choice["path"].lower())

    return choices


# =====================================================
# product_list
# =====================================================

def product_list(request):
    get = request.GET

    q = get.get("q", "").strip()
    category_slug = get.get("category", "").strip()
    brand_slugs = [slug for slug in get.getlist("brand") if slug]
    min_price = to_decimal(get.get("min_price", ""))
    max_price = to_decimal(get.get("max_price", ""))
    rating = get.get("rating", "").strip()
    in_stock = get.get("in_stock") == "1"
    on_sale = get.get("on_sale") == "1"
    sort = get.get("sort", "newest")

    # The API does the search, filters and sorting (an unknown sort falls back to newest there too)
    result = api_get(request, "/api/products", {
        "q": q,
        "category": category_slug,
        "brand": brand_slugs,
        "min_price": get.get("min_price", "").strip(),
        "max_price": get.get("max_price", "").strip(),
        "rating": rating,
        "in_stock": "true" if in_stock else "",
        "on_sale": "true" if on_sale else "",
        "sort": sort,
        "offset": _offset(request),
        "limit": LOAD_LIMIT,
    })

    items = [card_row(row) for row in result["results"]]

    if get.get("ajax") == "1":
        return cards_response(request, items, result["has_more"])

    options = api_get(request, "/api/products/search/filters")

    # Filters stay in the Load more button
    params = get.copy()
    params.pop("ajax", None)
    params.pop("offset", None)

    categories = _category_choices(options["categories"])
    sort_options = [(option["value"], option["label"]) for option in options["sort_options"]]

    if sort not in dict(sort_options):
        sort = "newest"

    return render(request, "products/product_list.html", {
        "products": items,
        "has_more": result["has_more"],
        "total_count": result["total"],
        "query_string": params.urlencode(),
        "categories": categories,
        "brands": [{"pk": b["id"], "slug": b["slug"], "name": b["name"]} for b in options["brands"]],
        "selected_category": next((c for c in categories if c["slug"] == category_slug), None),
        "q": q,
        "category_slug": category_slug,
        "selected_brands": brand_slugs,
        "min_price": get.get("min_price", "").strip(),
        "max_price": get.get("max_price", "").strip(),
        "rating": rating,
        "in_stock": in_stock,
        "on_sale": on_sale,
        "sort": sort,
        "sort_options": sort_options,
        "active_filters": sum([
            bool(category_slug),
            bool(brand_slugs),
            min_price is not None or max_price is not None,
            rating in ("1", "2", "3", "4"),
            in_stock,
            on_sale,
        ]),
    })


# =====================================================
# search_suggest (the search box dropdown)
# =====================================================

def search_suggest(request):
    text = request.GET.get("q", "").strip()[:60]

    if len(text) < 2:
        return JsonResponse({"results": []})

    data = api_get(request, "/api/products/search/suggest", {"q": text})

    return JsonResponse({"results": data["results"]})


# =====================================================
# product_detail
# =====================================================

def product_detail(request, slug):
    data = api_get(request, f"/api/products/{quote(slug, safe='')}")["product"]

    product = detail_row(data)
    pk = decrypt_pk(data["id"])

    # Recently viewed is kept in the session. The API also writes it, but this request's own
    # copy of the session is saved at the end (the idle-logout stamp), so write it here too.
    viewed = [item for item in request.session.get("recently_viewed", []) if item != pk]

    if pk is not None:
        request.session["recently_viewed"] = ([pk] + viewed)[:8]

    user_id = request.session.get("user_id")
    real_user = bool(user_id) and not request.session.get("is_guest")

    return render(request, "products/product_detail.html", {
        "product": product,
        # The API lists the product's own category last; the page adds it by itself
        "breadcrumbs": data["breadcrumbs"][:-1],
        "images": image_rows(data),
        "variant": variant_row(data),
        "max_quantity": data["max_quantity"],
        "reviews": [review_row(review) for review in data["reviews"]],
        "rating_rows": data["rating_rows"],
        "my_review": review_row(data["my_review"]) if data.get("my_review") else None,
        "wishlisted": data["in_wishlist"],
        "related": [card_row(row) for row in data["related"]],
        # The API has no "recently viewed" answer: this one small list still comes from the database
        "recently_viewed": get_recently_viewed(request, exclude_pk=pk),
        "can_review": data["can_review"],
        "can_review_hint": real_user,
        "low_stock_limit": data["low_stock_limit"],
        "cart_max_quantity": data["cart_max_quantity"],
    })
