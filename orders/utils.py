import json
import re
from collections import OrderedDict
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from cart.utils import item_limit
from products.models import ProductVariant
from . import payments
from .models import Order, OrderItem


class OrderError(Exception):
    """A problem the customer or admin should be told about."""


# =====================================================
# CHECKOUT FORM CHECKS
# =====================================================

def clean_address_form(data, is_guest=False):
    """
    Check the checkout form.
    Returns (cleaned values, dict of errors by field name).
    """
    name = data.get("customer_name", "").strip()
    phone = re.sub(r"[\s\-]", "", data.get("phone", "")).removeprefix("+91")
    address = data.get("address", "").strip()
    city = data.get("city", "").strip()
    state = data.get("state", "").strip()
    pincode = data.get("pincode", "").strip()

    errors = {}

    # A guest may leave name and mobile empty (still checked if filled in)
    if not (is_guest and not name):
        if len(name) < 2 or len(name) > 100:
            errors["customer_name"] = "Enter your full name (2 to 100 characters)."

    if not (is_guest and not phone):
        if not re.fullmatch(r"[6-9]\d{9}", phone):
            errors["phone"] = "Enter a valid 10-digit mobile number."

    if len(address) < 5 or len(address) > 255:
        errors["address"] = "Enter your full address (5 to 255 characters)."

    if len(city) < 2 or len(city) > 60:
        errors["city"] = "Enter your city."

    if len(state) < 2 or len(state) > 60:
        errors["state"] = "Enter your state."

    if not re.fullmatch(r"[1-9]\d{5}", pincode):
        errors["pincode"] = "Enter a valid 6-digit PIN code."

    cleaned = {
        "customer_name": name,
        "phone": phone,
        "address": address,
        "city": city,
        "state": state,
        "pincode": pincode,
    }

    return cleaned, errors


def last_address_of(user):
    """The details of the user's latest order, used to fill the checkout form."""
    last = Order.objects.filter(user=user).order_by("-created_at", "-pk").first()

    if last is None:
        return {
            "customer_name": "" if user.is_guest else user.name,
            "phone": user.phone,
        }

    return {
        # A guest who left the name empty was saved as "Guest": keep the box empty
        "customer_name": "" if user.is_guest and last.customer_name == "Guest" else last.customer_name,
        "phone": last.phone,
        "address": last.address,
        "city": last.city,
        "state": last.state,
        "pincode": last.pincode,
    }


# =====================================================
# ORDER NUMBER
# =====================================================

def _next_order_number():
    """SE-20261029-0001: the date and a number that restarts every day."""
    prefix = f"SE-{timezone.localdate():%Y%m%d}-"

    last = (
        Order.objects
        .filter(order_number__startswith=prefix)
        .order_by("-order_number")
        .first()
    )

    sequence = int(last.order_number[-4:]) + 1 if last else 1

    return f"{prefix}{sequence:04d}"


def _create_order_row(**fields):
    """Create the order. Two orders at the same moment may get the same
    number, so a clash is retried with the next number."""
    for _ in range(5):
        try:
            with transaction.atomic():
                return Order.objects.create(order_number=_next_order_number(), **fields)
        except IntegrityError:
            continue

    raise OrderError("Could not create your order. Please try again.")


# =====================================================
# PLACE / CANCEL / CHANGE STATUS
# =====================================================

@transaction.atomic
def place_order(user, cart, details, payment_method="cod"):
    """
    Turn the cart into an order.
    A Stripe order keeps its items in stock while the customer pays; the
    stock goes back if the order is cancelled or the payment page expires.
    The stock is checked again while the variants are locked, so two
    customers cannot buy the last piece at the same time.
    Raises OrderError (and saves nothing) when something cannot be bought.
    """
    items = list(cart.items.select_related("variant").order_by("variant_id")) if cart else []

    if not items:
        raise OrderError("Your cart is empty.")

    locked = {
        variant.pk: variant
        for variant in (
            ProductVariant.objects
            .select_for_update(of=("self",))
            .select_related("product__category")
            .filter(pk__in=[item.variant_id for item in items])
            .order_by("pk")
        )
    }

    lines = []
    subtotal = Decimal("0")
    mrp_total = Decimal("0")

    for item in items:
        variant = locked.get(item.variant_id)

        if variant is None:
            raise OrderError("Some items are no longer available. Please check your cart.")

        product = variant.product

        if not (variant.is_active and product.is_active and product.category.is_active):
            raise OrderError(f"{product.name} is no longer available. Please remove it from your cart.")

        if variant.stock <= 0:
            raise OrderError(f"{product.name} is out of stock. Please remove it from your cart.")

        if item.quantity > item_limit(variant):
            raise OrderError(
                f"{product.name}: only {item_limit(variant)} available. Please update your cart."
            )

        lines.append((item, variant, product))
        subtotal += variant.selling_price * item.quantity
        mrp_total += variant.mrp * item.quantity

    free_above = Decimal(str(getattr(settings, "FREE_DELIVERY_ABOVE", 500)))
    fee = Decimal(str(getattr(settings, "DELIVERY_FEE", 40)))
    delivery = Decimal("0") if subtotal >= free_above else fee

    order = _create_order_row(
        user=user,
        email=user.email,
        payment_method=payment_method,
        payment_status="pending",
        subtotal=subtotal,
        savings=mrp_total - subtotal,
        delivery_fee=delivery,
        total=subtotal + delivery,
        **details,
    )

    for item, variant, product in lines:
        OrderItem.objects.create(
            order=order,
            variant=variant,
            product_name=product.name,
            sku=variant.sku,
            size=variant.size,
            color=variant.color,
            unit_price=variant.selling_price,
            mrp=variant.mrp,
            quantity=item.quantity,
        )

        variant.stock -= item.quantity
        variant.save(update_fields=["stock"])

    cart.items.all().delete()

    return order


def _return_stock(order):
    for item in order.items.all():
        if item.variant_id:
            ProductVariant.objects.filter(pk=item.variant_id).update(
                stock=F("stock") + item.quantity
            )


@transaction.atomic
def cancel_order(order_id, by_admin=False):
    """Cancel an order and put its items back in stock."""
    order = Order.objects.select_for_update().get(pk=order_id)

    allowed = order.can_admin_cancel if by_admin else order.can_customer_cancel

    if not allowed:
        raise OrderError(f"Order {order.order_number} can no longer be cancelled.")

    payment_status = order.payment_status

    if order.payment_method == "stripe":
        if order.payment_status == "paid" and order.stripe_payment_intent:
            # The customer already paid: give the money back first.
            # If the refund fails nothing is cancelled.
            try:
                payments.refund_payment(order.stripe_payment_intent)
            except payments.PaymentError as error:
                raise OrderError(str(error))

            payment_status = "refunded"

        elif order.payment_status in ("pending", "failed"):
            # Make sure the payment page cannot be paid any more
            payments.expire_session(order.stripe_session_id)

    _return_stock(order)

    order.status = "cancelled"
    order.payment_status = payment_status
    order.cancelled_at = timezone.now()
    order.save(update_fields=["status", "payment_status", "cancelled_at", "updated_at"])

    return order


# =====================================================
# STRIPE: PAYMENT RESULT
# =====================================================

@transaction.atomic
def mark_paid(order_id, payment_intent_id=""):
    """
    Stripe says this order is paid. Safe to call many times (the customer's
    return page and the webhook both call it).
    """
    order = Order.objects.select_for_update().filter(pk=order_id).first()

    if order is None or order.payment_method != "stripe":
        return None

    if order.payment_status in ("paid", "refunded"):
        return order

    if order.status == "cancelled":
        # The money arrived after the order was cancelled (or the page expired
        # at the same moment): give it back.
        if payment_intent_id:
            payments.refund_payment(payment_intent_id)
            order.stripe_payment_intent = payment_intent_id
            order.payment_status = "refunded"
            order.save(update_fields=["stripe_payment_intent", "payment_status", "updated_at"])

        return order

    order.payment_status = "paid"
    order.paid_at = timezone.now()
    order.stripe_payment_intent = payment_intent_id or order.stripe_payment_intent
    order.save(update_fields=["payment_status", "stripe_payment_intent", "paid_at", "updated_at"])

    return order


@transaction.atomic
def mark_payment_failed(order_id):
    order = Order.objects.select_for_update().filter(pk=order_id).first()

    if order and order.payment_method == "stripe" and order.payment_status == "pending":
        order.payment_status = "failed"
        order.save(update_fields=["payment_status", "updated_at"])


@transaction.atomic
def cancel_unpaid_stripe_order(order_id):
    """The payment page expired and nothing was paid: release the stock."""
    order = Order.objects.select_for_update().filter(pk=order_id).first()

    if (
        order
        and order.payment_method == "stripe"
        and order.payment_status in ("pending", "failed")
        and order.status == "placed"
    ):
        cancel_order(order.pk, by_admin=True)


@transaction.atomic
def change_status(order_id, new_status):
    """Move an order forward, or cancel it. Never backwards."""
    order = Order.objects.select_for_update().get(pk=order_id)

    if new_status == "cancelled":
        return cancel_order(order.pk, by_admin=True)

    allowed = [value for value, label in order.next_statuses]

    if new_status not in allowed:
        raise OrderError(
            f"Order {order.order_number} cannot be moved from "
            f"{order.get_status_display()} to {new_status}."
        )

    order.status = new_status

    # Cash on Delivery is paid when the parcel is handed over
    if new_status == "delivered" and order.payment_method == "cod":
        order.payment_status = "paid"
        order.paid_at = timezone.now()

    order.save(update_fields=["status", "payment_status", "paid_at", "updated_at"])

    return order


# =====================================================
# AMOUNT IN WORDS (Indian system: lakh, crore)
# =====================================================

_ONES = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_hundred(number):
    if number < 20:
        return _ONES[number]

    return (_TENS[number // 10] + " " + _ONES[number % 10]).strip()


def _below_thousand(number):
    words = ""

    if number >= 100:
        words = _ONES[number // 100] + " Hundred"
        number %= 100

        if number:
            words += " "

    return words + _below_hundred(number)


def _integer_in_words(number):
    if number == 0:
        return "Zero"

    parts = []

    for size, name in ((10000000, "Crore"), (100000, "Lakh"), (1000, "Thousand")):
        if number >= size:
            parts.append(_below_hundred(number // size) + " " + name)
            number %= size

    if number:
        parts.append(_below_thousand(number))

    return " ".join(parts)


def amount_in_words(amount):
    """Decimal('1250.50') -> 'Rupees One Thousand Two Hundred Fifty and Fifty Paise Only'"""
    amount = Decimal(amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rupees = int(amount)
    paise = int((amount - rupees) * 100)

    words = "Rupees " + _integer_in_words(rupees)

    if paise:
        words += " and " + _integer_in_words(paise) + " Paise"

    return words + " Only"


# =====================================================
# DAILY REPORT
# =====================================================

def day_range(day):
    """Start and end (aware datetimes) of a calendar day in the shop's time zone."""
    zone = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), zone)

    return start, start + timedelta(days=1)


def daily_report_data(day):
    """
    Everything the daily tally PDF shows.
    Cancelled orders are listed on their own and are not counted in the sales.
    """
    start, end = day_range(day)

    orders = list(
        Order.objects
        .filter(created_at__gte=start, created_at__lt=end)
        .select_related("user")
        .prefetch_related("items")
        .order_by("created_at", "pk")
    )

    active = [order for order in orders if order.status != "cancelled"]
    cancelled = [order for order in orders if order.status == "cancelled"]

    # Money received on this day (COD: when delivered, Stripe: when paid)
    paid_orders = Order.objects.filter(
        payment_status="paid", paid_at__gte=start, paid_at__lt=end
    )
    paid_amount = sum((order.total for order in paid_orders), Decimal("0"))

    products = OrderedDict()

    for order in active:
        for item in order.items.all():
            key = (item.product_name, item.sku)
            row = products.setdefault(key, {
                "name": item.product_name,
                "sku": item.sku,
                "option": item.option_label,
                "quantity": 0,
                "amount": Decimal("0"),
            })
            row["quantity"] += item.quantity
            row["amount"] += item.line_total

    return {
        "day": day,
        "active_orders": active,
        "cancelled_orders": cancelled,
        "orders_count": len(active),
        "items_sold": sum(order.item_count for order in active),
        "total_sales": sum((order.total for order in active), Decimal("0")),
        "paid_amount": paid_amount,
        "cancelled_count": len(cancelled),
        "cancelled_value": sum((order.total for order in cancelled), Decimal("0")),
        "product_summary": sorted(products.values(), key=lambda row: (-row["quantity"], row["name"])),
        "generated_at": timezone.localtime(),
    }


# =====================================================
# DASHBOARD: SALES PER DAY
# =====================================================

def sales_by_day(days):
    """
    Sales of the last `days` days (today included), one point per day.
    Cancelled orders are not counted (same rule as the daily report).
    Days without an order are 0, so the chart has no gaps.
    """
    today = timezone.localdate()
    first = today - timedelta(days=days - 1)

    rows = (
        Order.objects
        .filter(created_at__gte=day_range(first)[0])
        .exclude(status="cancelled")
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(amount=Sum("total"), orders=Count("pk"))
        .order_by()
    )
    by_day = {row["day"]: row for row in rows}

    labels, amounts, counts = [], [], []

    for number in range(days):
        day = first + timedelta(days=number)
        row = by_day.get(day)

        labels.append(f"{day:%d %b}")
        amounts.append(float(row["amount"]) if row else 0)
        counts.append(row["orders"] if row else 0)

    return {
        "days": days,
        "labels": labels,
        "amounts": amounts,
        "orders": counts,
        "total": round(sum(amounts), 2),
        "orders_total": sum(counts),
    }


def attach_review_info(orders, user_id):
    """
    Work out which products of the customer's orders can be reviewed.
    Only a DELIVERED order can: its items get review_slug and review_json
    (used by the Review button) and the order gets review_json for all of them.
    The orders need their items prefetched with items__variant__product.
    """
    from products.models import Review

    orders = list(orders)
    product_ids = set()

    for order in orders:
        if order.status != "delivered":
            continue

        for item in order.items.all():
            if item.variant and item.variant.product.is_active:
                product_ids.add(item.variant.product_id)

    reviews = {
        review.product_id: review
        for review in Review.objects.filter(user_id=user_id, product_id__in=product_ids)
    }

    def choice(product):
        review = reviews.get(product.pk)
        return {
            "slug": product.slug,
            "name": product.name,
            "rating": review.rating if review else 0,
            "comment": review.comment if review else "",
        }

    for order in orders:
        order.review_json = ""
        order.reviewed_all = False
        choices = []
        seen = set()

        for item in order.items.all():
            item.review_slug = ""
            item.review_json = ""
            item.my_review = None

            if order.status != "delivered" or item.variant is None:
                continue

            product = item.variant.product

            if not product.is_active:
                continue

            item.review_slug = product.slug
            item.my_review = reviews.get(product.pk)
            item.review_json = json.dumps([choice(product)])

            if product.pk not in seen:
                seen.add(product.pk)
                if product.pk not in reviews:
                    choices.append(choice(product))   # a finished review cannot be edited

            if product.pk in reviews:
                # Reviewed: shown read-only, no button
                item.review_slug = ""
                item.review_json = ""

        # review_json = products still waiting for a review; reviewed_all = nothing left
        order.review_json = json.dumps(choices) if choices else ""
        order.reviewed_all = bool(seen) and not choices

    return orders
