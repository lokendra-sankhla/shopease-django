"""
The logic of the orders API. Placing, cancelling and changing the status of an
order are the website's own functions (orders/utils.py), so stock, online payment and
the audit log behave exactly the same. The Razorpay webhook stays on the website.
"""
from datetime import date, timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from cart.utils import build_cart, get_cart
from config.utils import decrypt_pk, encrypt_pk
from orders import payments
from orders.models import (
    PAYMENT_METHOD_CHOICES, PAYMENT_STATUS_CHOICES, STATUS_CHOICES, Order,
)
from orders.pdf import PdfUnavailable, render_pdf
from orders.utils import (
    OrderError, amount_in_words, attach_review_info, cancel_order, change_status,
    clean_address_form, daily_report_data, day_range, last_address_of, place_order,
)
from orders.views import _load_order

from ..cart import services as cart_services
from ..deps import ApiError, site_request

STATUS_LABELS = dict(STATUS_CHOICES)
PAYMENT_STATUS_LABELS = dict(PAYMENT_STATUS_CHOICES)
PAYMENT_METHOD_LABELS = dict(PAYMENT_METHOD_CHOICES)


def status_options():
    return [{"value": value, "label": label} for value, label in STATUS_CHOICES]


# =====================================================
# Turning orders into dictionaries
# =====================================================

def order_row(order):
    return {
        "id": encrypt_pk(order.pk),
        "order_number": order.order_number,
        "status": order.status,
        "status_label": STATUS_LABELS.get(order.status, order.status),
        "payment_method": order.payment_method,
        "payment_method_label": PAYMENT_METHOD_LABELS.get(order.payment_method, order.payment_method),
        "payment_status": order.payment_status,
        "payment_status_label": PAYMENT_STATUS_LABELS.get(order.payment_status, order.payment_status),
        "total": float(order.total),
        "item_count": order.item_count,
        "created_at": order.created_at,
        "customer_name": order.customer_name,
        "email": order.email,
        "can_cancel": order.can_customer_cancel,
        "needs_online_payment": order.needs_online_payment,
        "awaiting_review": bool(getattr(order, "review_json", "")),
    }


def order_detail(order, owner=True):
    items = []

    for item in order.items.all():
        image = item.image
        product = item.variant.product if item.variant else None
        rating = item.my_review.rating if getattr(item, "my_review", None) else None

        items.append({
            "product_name": item.product_name,
            "sku": item.sku,
            "option": item.option_label,
            "quantity": item.quantity,
            "unit_price": float(item.unit_price),
            "mrp": float(item.mrp),
            "line_total": float(item.line_total),
            "image": image.image.url if image else "",
            "product_slug": product.slug if product else "",
            "review_slug": getattr(item, "review_slug", ""),
            "my_rating": rating,
        })

    return {
        **order_row(order),
        "phone": order.phone,
        "address": order.address,
        "city": order.city,
        "state": order.state,
        "pincode": order.pincode,
        "subtotal": float(order.subtotal),
        "savings": float(order.savings),
        "delivery_fee": float(order.delivery_fee),
        "items": items,
        "updated_at": order.updated_at,
        "cancelled_at": order.cancelled_at,
        "paid_at": order.paid_at,
        "can_admin_cancel": order.can_admin_cancel,
        "next_statuses": [{"value": v, "label": label} for v, label in order.next_statuses],
        "owner": owner,
    }


def _customer_order(ctx, key, allow_lookup=False):
    """
    The order of the logged-in user (or, for the view and the invoice, one found
    with its number and email). Anything else is a 404.
    """
    order_id = decrypt_pk(key)
    order = _load_order(order_id) if order_id else None

    if order is None:
        raise ApiError(404, "Order not found.")

    if ctx.user_id and order.user_id == ctx.user_id:
        return order

    if allow_lookup and order.pk in ctx.session.get("lookup_orders", []):
        return order

    raise ApiError(404, "Order not found.")


# =====================================================
# Checkout
# =====================================================

def _methods():
    return ["cod", "stripe"] if payments.stripe_enabled() else ["cod"]


def _checkout_user(ctx):
    if not ctx.user_id:
        raise ApiError(401, "Please login, register or continue as a guest to check out.")

    user = User.objects.filter(pk=ctx.user_id, is_active=True).first()

    if user is None:
        ctx.session.flush()
        raise ApiError(401, "Please login again.")

    return user


def checkout_preview(ctx):
    user = _checkout_user(ctx)
    address = last_address_of(user)

    return {
        "cart": cart_services.get_cart_out(ctx),
        "address": {key: address.get(key, "") or "" for key in (
            "customer_name", "phone", "address", "city", "state", "pincode")},
        "email": user.email,
        "is_guest": user.is_guest,
        "payment_methods": _methods(),
    }


def _payment_url(order):
    """
    Start the online payment (Razorpay) for this order. Returns (url, error text).
    The payment window itself is a page of the website, so the customer is sent there.
    (The method is still called "stripe" in the API: it is the value the website uses.)
    """
    enc = encrypt_pk(order.pk)

    # The Razorpay order is created once and kept (like the website does)
    if not order.stripe_session_id:
        try:
            gateway_order = payments.create_gateway_order(order)
        except payments.PaymentError as error:
            return None, str(error)

        order.stripe_session_id = gateway_order["id"]
        order.save(update_fields=["stripe_session_id", "updated_at"])

    return settings.SITE_URL + reverse("razorpay_checkout", args=[enc]), ""


def place(ctx, form):
    user = _checkout_user(ctx)                 # not logged in: 401, before anything else

    cart = get_cart(ctx.request)
    data = build_cart(cart)

    if not data["lines"]:
        raise ApiError(400, "Your cart is empty.")

    if data["has_unavailable"]:
        raise ApiError(400, "Some items are not available. Please remove them to continue.")

    if data["count"] == 0:
        raise ApiError(400, "There is nothing to buy in your cart.")

    values, errors = clean_address_form(form, is_guest=user.is_guest)

    method = form.get("payment_method", "cod")

    if method not in _methods():
        errors["payment_method"] = "Choose a payment method."

    if errors:
        raise ApiError(400, next(iter(errors.values())), extra={"errors": errors})

    # A guest who skipped the name is shown as "Guest" on the order
    if user.is_guest and not values["customer_name"]:
        values["customer_name"] = "Guest"

    try:
        order = place_order(user, cart, values, payment_method=method)
    except OrderError as error:
        raise ApiError(400, str(error))

    url, error = (None, "")

    if method == "stripe":
        url, error = _payment_url(order)

    order = _load_order(order.pk)

    return {
        "message": f"Order {order.order_number} placed successfully.",
        "order": order_detail(order),
        "payment_url": url,
        "payment_error": (
            f"Order {order.order_number} is saved, but the payment could not be started: {error} "
            "You can try again with the pay endpoint, or cancel the order."
        ) if error else "",
    }


# =====================================================
# Customer
# =====================================================

def my_orders(ctx, status):
    orders = Order.objects.filter(user_id=ctx.user_id).prefetch_related("items__variant__product")

    if status in STATUS_LABELS:
        orders = orders.filter(status=status)
    else:
        status = ""

    orders = list(orders)

    # Review buttons (a real customer, delivered orders only)
    if ctx.is_real_user:
        attach_review_info(orders, ctx.user_id)

    return {
        "status": status,
        "statuses": status_options(),
        "results": [order_row(order) for order in orders],
    }


def get_order(ctx, key):
    order = _customer_order(ctx, key, allow_lookup=True)
    owner = ctx.user_id == order.user_id

    # Review buttons: only the real customer who owns a delivered order
    if owner and ctx.is_real_user:
        attach_review_info([order], order.user_id)

    return {"order": order_detail(order, owner=owner)}


def cancel(ctx, key):
    order = _customer_order(ctx, key)

    try:
        cancel_order(order.pk)
    except OrderError as error:
        raise ApiError(409, str(error))

    return {
        "message": f"Order {order.order_number} has been cancelled.",
        "order": order_detail(_load_order(order.pk)),
    }


def pay_now(ctx, key):
    """Pay (again) for an online-payment order that is still unpaid."""
    order = _customer_order(ctx, key)

    if not order.needs_online_payment:
        raise ApiError(400, "This order does not need a payment.")

    url, error = _payment_url(order)

    return {"payment_url": url, "payment_error": error}


def track(ctx, order_number, email):
    """Find an order with the order number and the email used for it."""
    number = (order_number or "").strip().upper()
    email = (email or "").strip().lower()

    order = None

    if number and email:
        order = Order.objects.filter(order_number=number, email__iexact=email).first()

    if order is None:
        raise ApiError(404, "No order found with these details.")

    found = ctx.session.get("lookup_orders", [])

    if order.pk not in found:
        found.append(order.pk)

    ctx.session["lookup_orders"] = found

    return {"order": order_detail(_load_order(order.pk), owner=ctx.user_id == order.user_id)}


def _pdf(ctx, template, context, filename):
    try:
        content = render_pdf(site_request(ctx), template, context)
    except PdfUnavailable:
        raise ApiError(
            503, "PDF could not be created. WeasyPrint and its system libraries must be installed.")

    return content, filename


def invoice(ctx, key):
    order_id = decrypt_pk(key)

    try:
        order = _customer_order(ctx, key, allow_lookup=True)
    except ApiError:
        # An admin can download any invoice
        if ctx.role != "admin" or not order_id:
            raise

        order = _load_order(order_id)

        if order is None:
            raise

    return _pdf(
        ctx, "orders/invoice.html",
        {"order": order, "amount_words": amount_in_words(order.total)},
        f"invoice-{order.order_number}.pdf",
    )


# =====================================================
# Admin
# =====================================================

def _parse_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def admin_list(date_from, date_to, status):
    """
    No dates sent: today's orders. An empty date means no limit on that side
    (the website's own rule: "Clear" shows every order).
    """
    today = timezone.localdate()

    if date_from is None and date_to is None:
        start = end = today
    else:
        start = _parse_date(date_from)
        end = _parse_date(date_to)

    orders = Order.objects.select_related("user").prefetch_related("items")

    if start:
        orders = orders.filter(created_at__gte=day_range(start)[0])

    if end:
        orders = orders.filter(created_at__lt=day_range(end)[1])

    if status in STATUS_LABELS:
        orders = orders.filter(status=status)
    else:
        status = ""

    orders = list(orders)

    return {
        "total": len(orders),
        "date_from": start.isoformat() if start else "",
        "date_to": end.isoformat() if end else "",
        "status": status,
        "statuses": status_options(),
        "results": [order_row(order) for order in orders],
    }


def admin_get(key):
    order_id = decrypt_pk(key)
    order = _load_order(order_id) if order_id else None

    if order is None:
        raise ApiError(404, "Order not found.")

    return {"order": order_detail(order)}


def admin_update_status(key, new_status):
    order_id = decrypt_pk(key)
    order = Order.objects.filter(pk=order_id).first() if order_id else None

    if order is None:
        raise ApiError(404, "Order not found.")

    try:
        updated = change_status(order.pk, new_status)
    except OrderError as error:
        raise ApiError(409, str(error))

    return {
        "message": f"Order {updated.order_number} is now {updated.get_status_display()}.",
        "order": order_detail(_load_order(updated.pk)),
    }


def report(day_text):
    day = _parse_date(day_text) or timezone.localdate()
    data = daily_report_data(day)

    return day, data


def report_json(day_text):
    day, data = report(day_text)

    return {
        "day": day,
        "orders_count": data["orders_count"],
        "items_sold": data["items_sold"],
        "total_sales": float(data["total_sales"]),
        "paid_amount": float(data["paid_amount"]),
        "cancelled_count": data["cancelled_count"],
        "cancelled_value": float(data["cancelled_value"]),
        "active_orders": [order_row(order) for order in data["active_orders"]],
        "cancelled_orders": [order_row(order) for order in data["cancelled_orders"]],
        "product_summary": [
            {**row, "amount": float(row["amount"])} for row in data["product_summary"]
        ],
        "generated_at": data["generated_at"],
    }


def report_pdf(ctx, day_text):
    day, data = report(day_text)

    return _pdf(ctx, "orders/daily_report.html", data, f"daily-tally-{day.isoformat()}.pdf")
