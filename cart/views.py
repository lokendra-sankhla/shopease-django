import re
from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from .utils import (
    build_cart, get_cart, item_limit, count_cart_items,
    set_item_quantity, summary_json,
)
from config.utils import decrypt_pk, encrypt_pk
from products.models import ProductVariant, Wishlist


def _parse_quantity(text):
    """
    "5" -> 5. Returns None for anything that is not a whole number of 1 or more
    (empty, 0, -3, 2.5, letters, other scripts' digits, or more than 6 digits).
    """
    text = (text or "").strip()

    if not re.fullmatch(r"[0-9]{1,6}", text):
        return None

    number = int(text)

    return number if number >= 1 else None


def _error(message, status=400):
    return JsonResponse({"ok": False, "error": message}, status=status)


def _get_own_item(request, pk):
    """
    The cart row with this encrypted id, but only when it is in
    the cart of the current visitor / user. Returns None otherwise.
    """
    pk = decrypt_pk(pk)
    cart = get_cart(request)

    if pk is None or cart is None:
        return None

    return cart.items.select_related("variant__product__category").filter(pk=pk).first()


# =====================================================
# CART PAGE
# =====================================================

def cart_view(request):
    cart = get_cart(request)
    data = build_cart(cart)

    for message in data["adjusted"]:
        messages.warning(request, message)

    can_use_wishlist = bool(request.session.get("user_id")) and not request.session.get("is_guest")

    # Which products of the cart are already in the customer's wishlist (for the heart)
    wishlisted = set()

    if can_use_wishlist:
        wishlisted = set(
            Wishlist.objects
            .filter(user_id=request.session["user_id"], product_id__in=[line["product"].pk for line in data["lines"]])
            .values_list("product_id", flat=True)
        )

    for line in data["lines"]:
        line["encrypted_pk"] = encrypt_pk(line["item"].pk)
        line["product_enc"] = encrypt_pk(line["product"].pk)
        line["wishlisted"] = line["product"].pk in wishlisted

    return render(request, "cart/cart.html", {
        "data": data,
        "can_use_wishlist": can_use_wishlist,
    })


# =====================================================
# ADD / CHANGE / REMOVE (answers are JSON, used by script.js)
# =====================================================

@require_POST
def add_to_cart(request):
    variant_id = request.POST.get("variant_id", "").strip()

    if not re.fullmatch(r"[0-9]{1,18}", variant_id):
        return _error("Please choose a product option.")

    quantity = _parse_quantity(request.POST.get("quantity", "1"))

    if quantity is None:
        return _error("Quantity must be a whole number, 1 or more.")

    variant = (
        ProductVariant.objects
        .select_related("product__category")
        .filter(
            pk=variant_id,
            is_active=True,
            product__is_active=True,
            product__category__is_active=True,
        )
        .first()
    )

    if variant is None:
        return _error("This product is not available.", 404)

    if variant.stock <= 0:
        return _error("Sorry, this product is out of stock.")

    limit = item_limit(variant)

    with transaction.atomic():

        cart = get_cart(request, create=True)

        existing = cart.items.filter(variant=variant).first()
        current = existing.quantity if existing else 0

        if current >= limit:
            return _error(f"You already have the most you can buy ({limit}) in your cart.")

        new_quantity = current + quantity
        message = "Added to your cart."

        if new_quantity > limit:
            new_quantity = limit
            message = f"Only {limit} available, so your cart now has {limit}."

        set_item_quantity(cart, variant, new_quantity)

    data = build_cart(get_cart(request))

    return JsonResponse({
        "ok": True,
        "message": message,
        "cart_count": count_cart_items(request),
        "subtotal": float(data["subtotal"]),
    })


@require_POST
def update_cart_item(request, pk):
    item = _get_own_item(request, pk)

    if item is None:
        return _error("This item is not in your cart.", 404)

    quantity = _parse_quantity(request.POST.get("quantity", ""))

    if quantity is None:
        return _error("Quantity must be a whole number, 1 or more. Use Remove to delete the item.")

    variant = item.variant
    product = variant.product

    if not (variant.is_active and product.is_active and product.category.is_active):
        return _error("This item is no longer available. Please remove it from your cart.")

    limit = item_limit(variant)

    if limit < 1:
        return _error("This item is out of stock.")

    message = ""

    if quantity > limit:
        quantity = limit
        message = f"Only {limit} available."

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])

    data = build_cart(get_cart(request))

    return JsonResponse({
        "ok": True,
        "message": message,
        "quantity": quantity,
        "line_total": float(item.variant.selling_price * quantity),
        "summary": summary_json(data),
        "cart_count": data["unique_count"],
    })


@require_POST
def remove_cart_item(request, pk):
    item = _get_own_item(request, pk)

    if item is None:
        return _error("This item is not in your cart.", 404)

    item.delete()

    data = build_cart(get_cart(request))

    return JsonResponse({
        "ok": True,
        "empty": not data["lines"],
        "summary": summary_json(data),
        "cart_count": data["unique_count"],
    })


# =====================================================
# CHECKOUT
# =====================================================

def checkout_options(request):
    """
    A visitor who is not logged in chooses how to continue:
    login, register or continue as guest.
    """
    data = build_cart(get_cart(request))

    if not data["lines"]:
        messages.info(request, "Your cart is empty.")
        return redirect("cart_view")

    # Already logged in (a guest counts too): nothing to ask
    if request.session.get("user_id"):
        return redirect("checkout")

    return render(request, "cart/checkout_options.html", {
        "data": data,
        "next_url": reverse("checkout"),
    })
