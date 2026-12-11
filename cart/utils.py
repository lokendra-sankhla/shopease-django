from decimal import Decimal
from django.conf import settings
from django.db import IntegrityError
from django.db.models import Q, Sum
from .models import Cart, CartItem


def max_per_item():
    return getattr(settings, "CART_MAX_QUANTITY", 10)


def get_cart(request, create=False):
    """
    The cart of the visitor or of the logged-in user.
    Returns None when there is no cart yet and create is False.
    """
    user_id = request.session.get("user_id")

    if user_id:
        cart = Cart.objects.filter(user_id=user_id).first()

        if cart is None and create:
            cart = Cart.objects.create(user_id=user_id)

        return cart

    # A visitor: the cart id is kept in the session
    cart = None
    cart_id = request.session.get("cart_id")

    if cart_id:
        cart = Cart.objects.filter(pk=cart_id, user__isnull=True).first()

    if cart is None and create:
        cart = Cart.objects.create()
        request.session["cart_id"] = cart.pk

    return cart


def count_cart_items(request):
    """Number of different items in the cart (only items that can be bought)."""
    cart = get_cart(request)

    if cart is None:
        return 0

    # One number per different item: the same laptop 10 times counts as 1
    return cart.items.filter(
        variant__is_active=True,
        variant__stock__gt=0,
        variant__product__is_active=True,
        variant__product__category__is_active=True,
    ).count()


def item_limit(variant):
    """The most a customer may have of this variant in the cart."""
    return min(variant.stock, max_per_item())


def set_item_quantity(cart, variant, quantity):
    """Create the cart row, or change its quantity."""
    item = cart.items.filter(variant=variant).first()

    if item is None:
        try:
            return CartItem.objects.create(cart=cart, variant=variant, quantity=quantity)
        except IntegrityError:
            # Two clicks at the same moment: the row was just created
            item = cart.items.get(variant=variant)

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])

    return item


def build_cart(cart):
    """
    Everything the cart page, the checkout and the AJAX answers need:
    the lines, the totals and the delivery fee.
    A line that cannot be bought (out of stock, product switched off) is
    marked unavailable and is not counted in the totals.
    A quantity above the stock is lowered here.
    """
    free_delivery_above = Decimal(str(getattr(settings, "FREE_DELIVERY_ABOVE", 500)))
    delivery_fee = Decimal(str(getattr(settings, "DELIVERY_FEE", 40)))

    lines = []
    adjusted = []
    subtotal = Decimal("0")
    mrp_total = Decimal("0")
    count = 0
    unique_count = 0
    has_unavailable = False

    items = []

    if cart is not None:
        items = (
            cart.items
            .select_related("variant__product__category")
            .prefetch_related("variant__product__images")
        )

    for item in items:

        variant = item.variant
        product = variant.product

        available = (
            variant.is_active
            and product.is_active
            and product.category.is_active
            and variant.stock > 0
        )

        limit = item_limit(variant) if available else 0

        # The stock went down after the item was added
        if available and item.quantity > limit:
            item.quantity = limit
            item.save(update_fields=["quantity", "updated_at"])
            adjusted.append(f"{product.name}: only {limit} available, quantity changed.")

        unit_price = variant.selling_price
        mrp = variant.mrp

        if available:
            subtotal += unit_price * item.quantity
            mrp_total += mrp * item.quantity
            count += item.quantity
            unique_count += 1
        else:
            has_unavailable = True

        if available:
            reason = ""
        elif variant.stock <= 0 and variant.is_active and product.is_active:
            reason = "Out of stock"
        else:
            reason = "No longer available"

        lines.append({
            "item": item,
            "variant": variant,
            "product": product,
            "image": product.main_image,
            "quantity": item.quantity,
            "unit_price": unit_price,
            "mrp": mrp,
            "line_total": unit_price * item.quantity,
            "available": available,
            "max_quantity": limit,
            "reason": reason,
        })

    if subtotal == 0 or subtotal >= free_delivery_above:
        delivery = Decimal("0")
    else:
        delivery = delivery_fee

    free_delivery_remaining = Decimal("0")

    if subtotal > 0 and delivery > 0:
        free_delivery_remaining = free_delivery_above - subtotal

    return {
        "lines": lines,
        "count": count,
        "unique_count": unique_count,
        "subtotal": subtotal,
        "savings": mrp_total - subtotal,
        "delivery": delivery,
        "total": subtotal + delivery,
        "free_delivery_remaining": free_delivery_remaining,
        "free_delivery_above": free_delivery_above,
        "has_unavailable": has_unavailable,
        "adjusted": adjusted,
    }


def summary_json(data):
    """The totals as plain numbers for the AJAX answers."""
    return {
        "count": data["count"],
        "subtotal": float(data["subtotal"]),
        "savings": float(data["savings"]),
        "delivery": float(data["delivery"]),
        "total": float(data["total"]),
        "free_delivery_remaining": float(data["free_delivery_remaining"]),
    }


def _move_items(old_cart, user_cart):
    """Move the items of old_cart into user_cart, then delete old_cart."""
    for item in old_cart.items.select_related("variant"):

        existing = user_cart.items.filter(variant=item.variant).first()

        if existing is None:
            item.cart = user_cart
            item.save(update_fields=["cart", "updated_at"])
        else:
            # Same product in both carts: keep the higher quantity (up to the stock)
            quantity = max(existing.quantity, item.quantity)
            quantity = min(quantity, max(item_limit(item.variant), 1))
            set_item_quantity(user_cart, item.variant, quantity)

    old_cart.delete()


def merge_session_cart(request, user, previous_guest_id=None):
    """
    After login / register / guest: move the visitor's cart into the user's cart.
    previous_guest_id: a guest who was logged in before and now logs in as
    someone else (the guest's cart is moved too).
    """
    cart_id = request.session.pop("cart_id", None)

    old_carts = []

    if cart_id:
        old_carts += list(Cart.objects.filter(pk=cart_id, user__isnull=True))

    if previous_guest_id and previous_guest_id != user.id:
        old_carts += list(Cart.objects.filter(user_id=previous_guest_id))

    if not old_carts:
        return

    user_cart, created = Cart.objects.get_or_create(user=user)

    for old_cart in old_carts:
        _move_items(old_cart, user_cart)
