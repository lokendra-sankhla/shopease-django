"""
The logic of the cart API. The rules are the website's own: cart.utils (totals,
limits, delivery fee) and the checks of cart.views.

A visitor who is not logged in gets a cart too: the API creates a session for
the visitor and sends the same cookie the website uses, so the cart is the same
on both sides (and moves into the user's cart at login).
"""
from django.db import transaction
from django.urls import reverse

from cart.utils import (
    build_cart, count_cart_items, get_cart, item_limit, set_item_quantity, summary_json,
)
from cart.views import _get_own_item
from config.utils import encrypt_pk
from products.models import ProductVariant, Wishlist

from ..deps import ApiError

MAX_QUANTITY_DIGITS = 6


def _check_quantity(quantity):
    if not isinstance(quantity, int) or quantity < 1 or quantity > 10 ** MAX_QUANTITY_DIGITS - 1:
        raise ApiError(400, "Quantity must be a whole number, 1 or more.")

    return quantity


def get_cart_out(ctx):
    data = build_cart(get_cart(ctx.request))

    wishlisted = set()

    if ctx.is_real_user and data["lines"]:
        wishlisted = set(
            Wishlist.objects
            .filter(user_id=ctx.user_id, product_id__in=[line["product"].pk for line in data["lines"]])
            .values_list("product_id", flat=True)
        )

    lines = []

    for line in data["lines"]:
        product = line["product"]
        variant = line["variant"]
        image = line["image"]

        lines.append({
            "id": encrypt_pk(line["item"].pk),
            "product": {
                "id": encrypt_pk(product.pk),
                "slug": product.slug,
                "name": product.name,
                "image": image.image.url if image else "",
                "page_url": reverse("product_detail", args=[product.slug]),
            },
            "variant_id": variant.pk,
            "sku": variant.sku,
            "quantity": line["quantity"],
            "unit_price": float(line["unit_price"]),
            "mrp": float(line["mrp"]),
            "line_total": float(line["line_total"]),
            "available": line["available"],
            "max_quantity": line["max_quantity"],
            "reason": line["reason"],
            "wishlisted": product.pk in wishlisted,
        })

    return {
        "lines": lines,
        "summary": {
            "count": data["count"],
            "unique_count": data["unique_count"],
            "subtotal": float(data["subtotal"]),
            "savings": float(data["savings"]),
            "delivery": float(data["delivery"]),
            "total": float(data["total"]),
            "free_delivery_remaining": float(data["free_delivery_remaining"]),
            "free_delivery_above": float(data["free_delivery_above"]),
            "has_unavailable": data["has_unavailable"],
        },
        "adjusted": data["adjusted"],
        "can_use_wishlist": ctx.is_real_user,
    }


def cart_count(ctx):
    return {"cart_count": count_cart_items(ctx.request)}


def add_item(ctx, variant_id, quantity):
    quantity = _check_quantity(quantity)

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
        raise ApiError(404, "This product is not available.")

    if variant.stock <= 0:
        raise ApiError(400, "Sorry, this product is out of stock.")

    limit = item_limit(variant)

    with transaction.atomic():
        cart = get_cart(ctx.request, create=True)

        existing = cart.items.filter(variant=variant).first()
        current = existing.quantity if existing else 0

        if current >= limit:
            raise ApiError(400, f"You already have the most you can buy ({limit}) in your cart.")

        new_quantity = current + quantity
        message = "Added to your cart."

        if new_quantity > limit:
            new_quantity = limit
            message = f"Only {limit} available, so your cart now has {limit}."

        set_item_quantity(cart, variant, new_quantity)

    data = build_cart(get_cart(ctx.request))

    return {
        "message": message,
        "cart_count": count_cart_items(ctx.request),
        "subtotal": float(data["subtotal"]),
    }


def change_item(ctx, item_key, quantity):
    item = _get_own_item(ctx.request, item_key)

    if item is None:
        raise ApiError(404, "This item is not in your cart.")

    quantity = _check_quantity(quantity)

    variant = item.variant
    product = variant.product

    if not (variant.is_active and product.is_active and product.category.is_active):
        raise ApiError(400, "This item is no longer available. Please remove it from your cart.")

    limit = item_limit(variant)

    if limit < 1:
        raise ApiError(400, "This item is out of stock.")

    message = ""

    if quantity > limit:
        quantity = limit
        message = f"Only {limit} available."

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])

    data = build_cart(get_cart(ctx.request))

    return {
        "message": message,
        "quantity": quantity,
        "line_total": float(variant.selling_price * quantity),
        "summary": summary_json(data),
        "cart_count": data["unique_count"],
    }


def remove_item(ctx, item_key):
    item = _get_own_item(ctx.request, item_key)

    if item is None:
        raise ApiError(404, "This item is not in your cart.")

    item.delete()

    data = build_cart(get_cart(ctx.request))

    return {
        "empty": not data["lines"],
        "summary": summary_json(data),
        "cart_count": data["unique_count"],
    }
