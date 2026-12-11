"""
Thin layer over the Razorpay API. Nothing here touches the database;
the order rules live in orders/utils.py.

How a Razorpay payment works:
  1. We create a Razorpay "order" for the amount        -> create_gateway_order()
  2. The browser opens Razorpay's payment window (checkout.js) with that id
  3. After paying, the browser sends back payment id + signature
  4. We check the signature and the payment itself      -> verify_signature(), confirm_payment()
  5. Razorpay also calls our webhook (a safety net)     -> read_webhook()

Note: the Order model still has the old column names (stripe_session_id,
stripe_payment_intent). They now hold the Razorpay order id (order_...) and the
Razorpay payment id (pay_...). Only the names are old; this avoids a database change.
"""
import hashlib
import hmac
import json
import logging
import secrets
from decimal import Decimal
from django.conf import settings

logger = logging.getLogger(__name__)


class PaymentError(Exception):
    """Something went wrong with Razorpay. The message is safe to show."""


def demo_enabled():
    """The fake payment page (settings.DEMO_GATEWAY): no account, keys or real money."""
    return bool(getattr(settings, "DEMO_GATEWAY", False))


def razorpay_enabled():
    """
    Online payment is on when the demo gateway is on, or when real-looking
    Razorpay keys are set. A placeholder such as "rzp_test_..." (copied from
    an example) keeps it off.
    """
    if demo_enabled():
        return True

    key_id = (getattr(settings, "RAZORPAY_KEY_ID", "") or "").strip()
    secret = (getattr(settings, "RAZORPAY_KEY_SECRET", "") or "").strip()

    if not key_id.startswith(("rzp_test_", "rzp_live_")) or not secret:
        return False

    return "..." not in key_id and "..." not in secret


# The checkout code still calls it by its old name
stripe_enabled = razorpay_enabled


def _client():
    """The Razorpay client with the keys set."""
    if not razorpay_enabled():
        raise PaymentError("Online payment is not available right now.")

    try:
        import razorpay
    except ImportError:
        raise PaymentError("Online payment is not available right now.")

    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID.strip(), settings.RAZORPAY_KEY_SECRET.strip()))


def to_minor_units(amount):
    """Rupees to paise (Razorpay wants the smallest unit, as a whole number)."""
    return int((Decimal(amount) * 100).quantize(Decimal("1")))


def create_gateway_order(order):
    """
    A Razorpay order for this shop order (the amount is the order total).
    Returns a dict; its "id" (order_...) is what the payment window needs.
    """
    if demo_enabled():
        return {"id": f"demo_order_{order.pk}_{secrets.token_hex(4)}"}

    client = _client()

    try:
        return client.order.create({
            "amount": to_minor_units(order.total),
            "currency": settings.RAZORPAY_CURRENCY,
            "receipt": order.order_number[:40],
            "notes": {"order_id": str(order.pk), "order_number": order.order_number},
        })
    except Exception:
        logger.exception("Razorpay could not create an order for %s", order.order_number)
        raise PaymentError("We could not start the payment. Please try again.")


def _sign(message):
    secret = settings.RAZORPAY_KEY_SECRET.strip().encode()

    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


def verify_signature(gateway_order_id, payment_id, signature):
    """
    Did Razorpay really send this payment? The signature is
    HMAC-SHA256("<order id>|<payment id>") made with our secret key.
    """
    if not (gateway_order_id and payment_id and signature) or not razorpay_enabled():
        return False

    return hmac.compare_digest(_sign(f"{gateway_order_id}|{payment_id}"), signature)


def confirm_payment(payment_id, gateway_order_id, expected_amount):
    """
    Ask Razorpay about the payment itself. True only when it belongs to this
    Razorpay order, is for exactly the expected amount (in paise) and the
    money is captured. A payment that is only "authorized" is captured here.
    """
    client = _client()

    try:
        payment = client.payment.fetch(payment_id)

        if payment.get("order_id") != gateway_order_id or payment.get("amount") != expected_amount:
            logger.error(
                "Razorpay payment mismatch: %s order %s amount %s (expected %s)",
                payment_id, payment.get("order_id"), payment.get("amount"), expected_amount,
            )
            return False

        if payment.get("status") == "authorized":
            payment = client.payment.capture(payment_id, expected_amount)

        return payment.get("status") == "captured"
    except Exception:
        logger.exception("Razorpay could not check payment %s", payment_id)
        raise PaymentError("We could not check your payment. Please try again.")


def expire_session(gateway_order_id):
    """Razorpay orders do not need closing. Kept so the order code stays the same."""
    return None


def refund_payment(payment_id):
    """Refund the full payment."""
    if str(payment_id).startswith("demo_pay_"):
        return      # a demo payment: nothing to give back

    client = _client()

    try:
        payment = client.payment.fetch(payment_id)

        if payment.get("status") == "refunded":
            return

        client.payment.refund(payment_id, {"amount": payment["amount"]})
    except Exception as error:
        # A payment that was already refunded is fine
        if "already" in str(error).lower() and "refund" in str(error).lower():
            return

        logger.exception("Razorpay refund failed for %s", payment_id)
        raise PaymentError("The refund could not be made. Please try again or refund in the Razorpay dashboard.")


def read_webhook(payload, signature):
    """The verified Razorpay event (a dict), or PaymentError for a forged or broken call."""
    secret = (getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "") or "").strip()

    if not razorpay_enabled() or not secret:
        raise PaymentError("Webhook secret is not set.")

    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()

    if not signature or not hmac.compare_digest(expected, signature):
        raise PaymentError("Invalid webhook.")

    try:
        return json.loads(payload.decode("utf-8"))
    except ValueError:
        raise PaymentError("Invalid webhook.")
