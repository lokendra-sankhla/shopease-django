import logging
import secrets
from datetime import date, timedelta
from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from accounts.decorators import admin_required, login_required
from accounts.models import User
from cart.utils import build_cart, get_cart
from config.utils import decrypt_pk, encrypt_pk
from . import payments
from .models import Order, STATUS_CHOICES
from .pdf import PdfUnavailable, render_pdf
from .utils import (
    OrderError, amount_in_words, attach_review_info, cancel_order,
    change_status, clean_address_form, daily_report_data, day_range,
    last_address_of, mark_paid, mark_payment_failed, place_order,
)

logger = logging.getLogger(__name__)



def _load_order(order_id):
    return (
        Order.objects
        .select_related("user")
        .prefetch_related("items__variant__product__images")
        .filter(pk=order_id)
        .first()
    )


def _get_customer_order(request, pk, allow_lookup=False):
    """
    The order with this encrypted id, but only when it belongs to the
    logged-in user (or, for the view and the invoice, was found with the
    order number and email). Anything else is None, shown as 404.
    """
    order_id = decrypt_pk(pk)

    if order_id is None:
        return None

    order = _load_order(order_id)

    if order is None:
        return None

    user_id = request.session.get("user_id")

    if user_id and order.user_id == user_id:
        return order

    if allow_lookup and order.pk in request.session.get("lookup_orders", []):
        return order

    return None


def _not_found(request):
    return render(request, "orders/not_found.html", status=404)


def _pdf_response(request, template_name, context, filename):
    """The PDF as a download, or None after an error message was set."""
    try:
        content = render_pdf(request, template_name, context)
    except PdfUnavailable:
        messages.error(
            request,
            "PDF could not be created. WeasyPrint and its system libraries must be installed (see SETUP.md).",
        )
        return None

    response = HttpResponse(content, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    return response


# =====================================================
# CHECKOUT
# =====================================================

def checkout(request):
    cart = get_cart(request)
    data = build_cart(cart)

    if not data["lines"]:
        messages.info(request, "Your cart is empty.")
        return redirect("cart_view")

    if not request.session.get("user_id"):
        return redirect("checkout_options")

    # Items that cannot be bought must be removed first
    if data["has_unavailable"]:
        messages.error(request, "Some items are not available. Please remove them to continue.")
        return redirect("cart_view")

    if data["count"] == 0:
        messages.error(request, "There is nothing to buy in your cart.")
        return redirect("cart_view")

    user = User.objects.filter(pk=request.session["user_id"]).first()

    if user is None or not user.is_active:
        request.session.flush()
        messages.error(request, "Please login again.")
        return redirect("login")

    stripe_on = payments.razorpay_enabled()   # (name kept: the template uses it)

    if request.method == "POST":

        values, errors = clean_address_form(request.POST, is_guest=user.is_guest)

        method = request.POST.get("payment_method", "cod")

        if method not in ("cod", "stripe") or (method == "stripe" and not stripe_on):
            errors["payment_method"] = "Choose a payment method."

        if not errors:
            # A guest who skipped the name is shown as "Guest" on the order
            if user.is_guest and not values["customer_name"]:
                values["customer_name"] = "Guest"

            try:
                order = place_order(user, cart, values, payment_method=method)
            except OrderError as error:
                messages.error(request, str(error))
                return redirect("cart_view")

            enc = encrypt_pk(order.pk)

            if method == "stripe":
                # The order is saved (and its items held) while the customer pays
                return _start_online_payment(request, order, enc)

            messages.success(request, f"Order {order.order_number} placed successfully.")

            return redirect("order_confirmation", pk=enc)

        # Open the first section that has an error (1 contact, 2 address, 3 payment)
        if errors.get("customer_name") or errors.get("phone"):
            open_step = 1
        elif any(errors.get(f) for f in ("address", "city", "state", "pincode")):
            open_step = 2
        else:
            open_step = 3

        return render(request, "orders/checkout.html", {
            "data": data, "values": values, "errors": errors, "email": user.email,
            "stripe_on": stripe_on, "method": method, "open_step": open_step,
            "demo_gateway": payments.demo_enabled(),
        })

    return render(request, "orders/checkout.html", {
        "data": data, "values": last_address_of(user), "errors": {}, "email": user.email,
        "stripe_on": stripe_on, "method": "cod", "open_step": 1,
        "demo_gateway": payments.demo_enabled(),
    })


# =====================================================
# ONLINE PAYMENT (Razorpay)
# =====================================================
# The Order columns are still called stripe_session_id / stripe_payment_intent:
# they now hold the Razorpay order id (order_...) and payment id (pay_...).

def _start_online_payment(request, order, enc):
    """Create the Razorpay order (once) and open the payment page."""
    if not order.stripe_session_id:
        try:
            gateway_order = payments.create_gateway_order(order)
        except payments.PaymentError:
            messages.error(
                request,
                f"Order {order.order_number} is saved, but the payment could not be started. "
                "You can try again from this page, or cancel the order.",
            )
            return redirect("order_detail", pk=enc)

        order.stripe_session_id = gateway_order["id"]
        order.save(update_fields=["stripe_session_id", "updated_at"])

    return redirect("razorpay_checkout", pk=enc)


@login_required
def razorpay_checkout(request, pk):
    """The page that opens Razorpay's payment window for this order."""
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    if not order.needs_online_payment or not order.stripe_session_id:
        messages.info(request, "This order does not need a payment.")
        return redirect("order_detail", pk=pk)

    # The fake gateway (settings.DEMO_GATEWAY): a page with Pay / Fail buttons
    if payments.demo_enabled() and order.stripe_session_id.startswith("demo_order_"):
        return render(request, "orders/demo_payment.html", {"order": order, "enc": pk})

    return render(request, "orders/razorpay_checkout.html", {
        "order": order,
        "enc": pk,
        "key_id": settings.RAZORPAY_KEY_ID.strip(),
        "gateway_order_id": order.stripe_session_id,
        "amount": payments.to_minor_units(order.total),
        "currency": settings.RAZORPAY_CURRENCY,
        "shop_name": getattr(settings, "SHOP_NAME", "Online Shop"),
    })


@require_POST
@login_required
def demo_pay(request, pk):
    """The Pay / Fail buttons of the demo payment page. Only works while DEMO_GATEWAY is on."""
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    if not payments.demo_enabled() or not order.stripe_session_id.startswith("demo_order_"):
        return _not_found(request)

    if not order.needs_online_payment:
        messages.info(request, "This order does not need a payment.")
        return redirect("order_detail", pk=pk)

    if request.POST.get("result") == "pay":
        mark_paid(order.pk, "demo_pay_" + secrets.token_hex(6))
        messages.success(request, f"Demo payment received for order {order.order_number}.")
        return redirect("order_confirmation", pk=pk)

    mark_payment_failed(order.pk)
    messages.warning(
        request,
        f"The demo payment for order {order.order_number} failed. You can pay again or cancel the order.",
    )

    return redirect("order_detail", pk=pk)


@require_POST
@login_required
def pay_now(request, pk):
    """Pay (again) for an online order that is still unpaid."""
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    if not order.needs_online_payment:
        messages.info(request, "This order does not need a payment.")
        return redirect("order_detail", pk=pk)

    return _start_online_payment(request, order, pk)


def payment_return(request, pk):
    """
    The payment window sends the payment id and signature here (a POST from
    razorpay_checkout.html). Nothing is trusted until the signature and the
    payment itself have been checked with Razorpay.
    """
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    if order.payment_status == "paid":
        return redirect("order_confirmation", pk=pk)

    if request.method == "POST":
        gateway_order_id = request.POST.get("razorpay_order_id", "")
        payment_id = request.POST.get("razorpay_payment_id", "")
        signature = request.POST.get("razorpay_signature", "")

        if (
            gateway_order_id == order.stripe_session_id
            and payments.verify_signature(gateway_order_id, payment_id, signature)
        ):
            try:
                paid = payments.confirm_payment(
                    payment_id, gateway_order_id, payments.to_minor_units(order.total)
                )

                if paid:
                    mark_paid(order.pk, payment_id)
            except payments.PaymentError as error:
                messages.error(request, str(error))
                return redirect("order_detail", pk=pk)

            if paid:
                messages.success(request, f"Payment received for order {order.order_number}.")
                return redirect("order_confirmation", pk=pk)

    messages.warning(
        request,
        "We have not received your payment yet. If money was taken from your account "
        "it will show here shortly.",
    )

    return redirect("order_detail", pk=pk)


def payment_cancelled(request, pk):
    """The customer closed the payment window without paying."""
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    messages.warning(
        request,
        f"Payment for order {order.order_number} was not completed. "
        "You can pay now or cancel the order.",
    )

    return redirect("order_detail", pk=pk)


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    """Razorpay tells us here when a payment is captured (safety net for the return page)."""
    try:
        event = payments.read_webhook(
            request.body, request.META.get("HTTP_X_RAZORPAY_SIGNATURE", "")
        )
    except payments.PaymentError:
        return HttpResponse(status=400)

    if event.get("event") not in ("payment.captured", "order.paid"):
        return HttpResponse(status=200)

    payment = ((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
    gateway_order_id = payment.get("order_id")

    order = Order.objects.filter(stripe_session_id=gateway_order_id).first() if gateway_order_id else None

    if order is None:
        return HttpResponse(status=200)

    # An error here gives a 500, so Razorpay tries again later
    if (
        payment.get("status") == "captured"
        and payment.get("amount") == payments.to_minor_units(order.total)
    ):
        mark_paid(order.pk, payment.get("id", ""))
    else:
        logger.error("Razorpay webhook ignored for order %s (status/amount mismatch)", order.order_number)

    return HttpResponse(status=200)


def order_confirmation(request, pk):
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    return render(request, "orders/confirmation.html", {
        "order": order, "enc": encrypt_pk(order.pk),
    })


# =====================================================
# CUSTOMER: MY ORDERS, DETAIL, CANCEL, INVOICE
# =====================================================

@login_required
def my_orders(request):
    orders = Order.objects.filter(user_id=request.session["user_id"]).prefetch_related("items__variant__product")

    status = request.GET.get("status", "")

    if status in dict(STATUS_CHOICES):
        orders = orders.filter(status=status)
    else:
        status = ""

    # All of the user's orders: the table (DataTables) does the search, sorting and paging
    orders = list(orders)

    # Review buttons (a real customer, delivered orders only)
    if not request.session.get("is_guest"):
        attach_review_info(orders, request.session["user_id"])

    for order in orders:
        order.enc = encrypt_pk(order.pk)

    return render(request, "orders/my_orders.html", {
        "orders": orders, "status": status, "statuses": STATUS_CHOICES,
    })


def order_detail(request, pk):
    order = _get_customer_order(request, pk, allow_lookup=True)

    if order is None:
        return _not_found(request)

    owner = request.session.get("user_id") == order.user_id

    # Review buttons: only the real customer who owns a delivered order
    can_review = owner and not request.session.get("is_guest")

    if can_review:
        attach_review_info([order], order.user_id)

    return render(request, "orders/order_detail.html", {
        "order": order, "enc": encrypt_pk(order.pk), "owner": owner, "can_review": can_review,
    })


@require_POST
@login_required
def cancel_my_order(request, pk):
    order = _get_customer_order(request, pk)

    if order is None:
        return _not_found(request)

    try:
        cancel_order(order.pk)
        messages.success(request, f"Order {order.order_number} has been cancelled.", extra_tags="delete")
    except OrderError as error:
        messages.error(request, str(error))

    return redirect("order_detail", pk=pk)


def invoice_pdf(request, pk):
    order = _get_customer_order(request, pk, allow_lookup=True)

    # An admin can download any invoice
    if order is None and request.session.get("role") == "admin":
        order_id = decrypt_pk(pk)
        order = _load_order(order_id) if order_id else None

    if order is None:
        return _not_found(request)

    response = _pdf_response(
        request,
        "orders/invoice.html",
        {"order": order, "amount_words": amount_in_words(order.total)},
        f"invoice-{order.order_number}.pdf",
    )

    return response or redirect("order_detail", pk=pk)


def guest_lookup(request):
    """Find an order with the order number and the email used for it."""
    if request.method == "POST":

        number = request.POST.get("order_number", "").strip().upper()
        email = request.POST.get("email", "").strip().lower()

        order = None

        if number and email:
            order = Order.objects.filter(order_number=number, email__iexact=email).first()

        if order is None:
            return render(request, "orders/guest_lookup.html", {
                "error": "No order found with these details.",
                "order_number": number, "email": email,
            })

        found = request.session.get("lookup_orders", [])

        if order.pk not in found:
            found.append(order.pk)

        request.session["lookup_orders"] = found

        return redirect("order_detail", pk=encrypt_pk(order.pk))

    return render(request, "orders/guest_lookup.html")


# =====================================================
# ADMIN: ORDER LIST, DETAIL, STATUS, REPORT
# =====================================================

def _parse_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


@admin_required
def admin_orders(request):
    orders = Order.objects.select_related("user").prefetch_related("items")

    today = timezone.localdate()

    # Opening the page (no date filter in the address) shows today's orders.
    # "Clear" sends empty dates, which means every order.
    if "from" not in request.GET and "to" not in request.GET:
        date_from = date_to = today
    else:
        date_from = _parse_date(request.GET.get("from"))
        date_to = _parse_date(request.GET.get("to"))

    status = request.GET.get("status", "")

    if date_from:
        orders = orders.filter(created_at__gte=day_range(date_from)[0])

    if date_to:
        orders = orders.filter(created_at__lt=day_range(date_to)[1])

    if status in dict(STATUS_CHOICES):
        orders = orders.filter(status=status)
    else:
        status = ""

    orders = list(orders)

    for order in orders:
        order.enc = encrypt_pk(order.pk)

    yesterday = today - timedelta(days=1)
    month_start = today.replace(day=1)

    # Which quick button matches the dates in the filter (it is shown highlighted)
    active_range = ""

    if date_from and date_to:
        if date_from == date_to == today:
            active_range = "today"
        elif date_from == date_to == yesterday:
            active_range = "yesterday"
        elif date_from == month_start and date_to == today:
            active_range = "month"

    return render(request, "orders/admin_orders.html", {
        "orders": orders,
        "statuses": STATUS_CHOICES,
        "status": status,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "today": today.isoformat(),
        "yesterday": yesterday.isoformat(),
        "month_start": month_start.isoformat(),
        "active_range": active_range,
    })


@admin_required
def admin_order_detail(request, pk):
    order_id = decrypt_pk(pk)
    order = _load_order(order_id) if order_id else None

    if order is None:
        return _not_found(request)

    return render(request, "orders/admin_order_detail.html", {
        "order": order, "enc": encrypt_pk(order.pk),
    })


@require_POST
@admin_required
def admin_update_status(request, pk):
    order_id = decrypt_pk(pk)
    order = Order.objects.filter(pk=order_id).first() if order_id else None

    if order is None:
        return _not_found(request)

    try:
        updated = change_status(order.pk, request.POST.get("status", ""))
        messages.success(request, f"Order {updated.order_number} is now {updated.get_status_display()}.")
    except OrderError as error:
        messages.error(request, str(error))

    return redirect("admin_order_detail", pk=pk)


@admin_required
def admin_daily_report(request):
    day = _parse_date(request.GET.get("date")) or timezone.localdate()

    response = _pdf_response(
        request,
        "orders/daily_report.html",
        daily_report_data(day),
        f"daily-tally-{day.isoformat()}.pdf",
    )

    return response or redirect("admin_orders")
