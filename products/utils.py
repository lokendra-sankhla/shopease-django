from decimal import Decimal, InvalidOperation
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.db.models import DecimalField, ExpressionWrapper, F, IntegerField, Q, Sum
from django.db.models.functions import Coalesce
from categories.models import Category
from config.utils import encrypt_pk
from .models import Product, ProductVariant, Wishlist


def to_decimal(value):
    """Text -> Decimal. Returns None when the text is not a number."""
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None

    # NaN and Infinity are not valid prices
    if not number.is_finite():
        return None

    return number


def star_icons(rating):
    """
    Five Font Awesome star classes for a rating, e.g. 3.6 ->
    ['fa-star', 'fa-star', 'fa-star', 'fa-star-half-o', 'fa-star-o']
    """
    rating = float(rating or 0)
    icons = []

    for number in range(1, 6):
        if rating >= number - 0.25:
            icons.append("fa-star")
        elif rating >= number - 0.75:
            icons.append("fa-star-half-o")
        else:
            icons.append("fa-star-o")

    return icons


def visible_products():
    """
    Products a customer may see (active product in an active category).
    Every product gets three extra values used for filtering and sorting:
      final_price_db   price the customer pays
      discount_pct_db  discount in percent
      stock_db         stock of all active variants
    """
    return (
        Product.objects.filter(is_active=True, category__is_active=True)
        .select_related("category", "brand")
        .prefetch_related("images", "variants")
        .annotate(
            final_price_db=Coalesce(
                "discount_price",
                "price",
                output_field=DecimalField(max_digits=10, decimal_places=2),
            ),
            stock_db=Coalesce(
                Sum("variants__stock", filter=Q(variants__is_active=True)),
                0,
                output_field=IntegerField(),
            ),
        )
        .annotate(
            discount_pct_db=ExpressionWrapper(
                (F("price") - F("final_price_db")) * 100 / F("price"),
                output_field=DecimalField(max_digits=6, decimal_places=2),
            )
        )
    )


def attach_extras(products, request):
    """
    Add what the product cards need: encrypted id, star icons and
    whether the logged-in customer has the product in the wishlist.
    Returns a list.
    """
    products = list(products)

    user_id = request.session.get("user_id")
    wishlist_ids = set()

    if user_id and not request.session.get("is_guest") and products:
        wishlist_ids = set(
            Wishlist.objects.filter(user_id=user_id, product__in=products)
            .values_list("product_id", flat=True)
        )

    for product in products:
        product.encrypted_pk = encrypt_pk(product.pk)
        product.stars = star_icons(product.avg_rating)
        product.in_wishlist = product.pk in wishlist_ids

    return products


def get_recently_viewed(request, exclude_pk=None, limit=4):
    """Products the visitor opened lately (kept in the session)."""
    ids = [pk for pk in request.session.get("recently_viewed", []) if pk != exclude_pk]

    if not ids:
        return []

    found = {product.pk: product for product in visible_products().filter(pk__in=ids)}

    products = [found[pk] for pk in ids if pk in found][:limit]

    return attach_extras(products, request)


# ---------- "Load more" (10 products at a time) ----------
LOAD_LIMIT = 10


def load_more_chunk(request, products):
    """
    The first LOAD_LIMIT products, or (AJAX call with ?ajax=1&offset=N)
    the next LOAD_LIMIT after the N already shown.
    products: a queryset or a list. Returns (items, total, has_more).
    """
    total = len(products) if isinstance(products, list) else products.count()

    offset = 0

    if request.GET.get("ajax") == "1":
        text = request.GET.get("offset", "0")
        offset = int(text) if text.isdigit() else 0

    items = attach_extras(products[offset:offset + LOAD_LIMIT], request)

    return items, total, offset + len(items) < total


def cards_response(request, items, has_more, **context):
    """The JSON answer of a "Load more" click: the new cards as HTML."""
    # The same card width as the grids on the pages (5 in a row on a laptop)
    context.setdefault("cols", "col")

    html = render_to_string(
        "products/_product_cards.html",
        {"products": items, **context},
        request=request,
    )

    return JsonResponse({"ok": True, "html": html, "has_more": has_more})


# ---------- Search (the shop page and the autocomplete use the same rule) ----------

def _category_ids_matching(word, categories):
    """
    Ids of the categories whose name matches the word, plus all their
    subcategories (searching "laptops" finds what is in Laptops > Gaming too).
    Plural and singular both work: "laptops" finds a category named "Laptop".
    `categories` is a list of (pk, name, parent_id) of the active categories.
    """
    word = word.lower()
    forms = {word}

    if len(word) > 3 and word.endswith("s"):
        forms.add(word[:-1])

    matched = {pk for pk, name, parent_id in categories if any(form in name.lower() for form in forms)}

    # Add the subcategories, any depth
    children = {}

    for pk, name, parent_id in categories:
        children.setdefault(parent_id, []).append(pk)

    found = set(matched)
    waiting = list(matched)

    while waiting:
        for child in children.get(waiting.pop(), []):
            if child not in found:
                found.add(child)
                waiting.append(child)

    return found


def apply_search(products, text):
    """
    Every word of the text must match the product name, its brand, its category
    (or a parent category of it) or a SKU.
    """
    words = text.split()

    if not words:
        return products

    categories = None

    for word in words:

        # Loaded once, and only when there is something to search
        if categories is None:
            categories = list(Category.objects.filter(is_active=True).values_list("pk", "name", "parent_id"))

        products = products.filter(
            Q(name__icontains=word)
            | Q(brand__name__icontains=word)
            | Q(category_id__in=_category_ids_matching(word, categories))
            | Q(pk__in=ProductVariant.objects.filter(sku__icontains=word).values("product_id"))
        )

    return products


def has_bought(user_id, product):
    """
    True when this customer has a DELIVERED order that contains the product.
    Only these customers may review it.
    """
    if not user_id:
        return False

    # Imported here because the orders app also imports from products
    from orders.models import OrderItem

    return OrderItem.objects.filter(
        order__user_id=user_id,
        order__status="delivered",
        variant__product=product,
    ).exists()
