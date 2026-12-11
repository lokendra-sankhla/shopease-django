import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth.hashers import make_password
from django.test import TestCase, override_settings
from django.urls import reverse
from accounts.models import User
from categories.models import Category
from config.utils import encrypt_pk
from products.models import Product, ProductVariant
from . import payments
from .models import Order
from .tests import ADDRESS
from .utils import cancel_order

KEY_SECRET = "dummy_secret"
WEBHOOK_SECRET = "whsec_dummy"


def sign(order_id, payment_id):
    return hmac.new(KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


@override_settings(
    FERNET_KEY=Fernet.generate_key().decode(),
    FREE_DELIVERY_ABOVE=500,
    DELIVERY_FEE=40,
    RAZORPAY_KEY_ID="rzp_test_dummy",
    RAZORPAY_KEY_SECRET=KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET=WEBHOOK_SECRET,
)
class RazorpayPaymentTests(TestCase):

    def setUp(self):
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.category = Category.objects.create(name="Clothing")
        product = Product.objects.create(name="Shirt", category=self.category, price=Decimal("300"))
        self.variant = ProductVariant.objects.create(product=product, sku="SKU-SHIRT", stock=10)
        self.client.post(reverse("login"), {"email": "customer@example.com", "password": "Cust@1234"})

    # ---------- helpers ----------
    def checkout_online(self, quantity=2):
        self.client.post(reverse("add_to_cart"), {"variant_id": self.variant.pk, "quantity": quantity})

        with patch.object(payments, "create_gateway_order", return_value={"id": "order_test_1"}) as create:
            response = self.client.post(reverse("checkout"), {**ADDRESS, "payment_method": "stripe"})

        return response, create

    def return_page(self, order, payment_id="pay_test_1", gateway_order="order_test_1", signature=None, paid=True):
        signature = sign(gateway_order, payment_id) if signature is None else signature

        with patch.object(payments, "confirm_payment", return_value=paid):
            return self.client.post(reverse("payment_return", args=[encrypt_pk(order.pk)]), {
                "razorpay_order_id": gateway_order,
                "razorpay_payment_id": payment_id,
                "razorpay_signature": signature,
            })

    def webhook(self, payment, event="payment.captured", signature=None):
        body = json.dumps({"event": event, "payload": {"payment": {"entity": payment}}}).encode()
        signature = signature or hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()

        with patch.object(payments, "refund_payment") as refund:
            response = self.client_class(enforce_csrf_checks=True).post(
                reverse("razorpay_webhook"), data=body, content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
            )

        return response, refund

    # ---------- checkout ----------
    def test_online_checkout_opens_the_payment_page(self):
        response, create = self.checkout_online(quantity=2)
        order = Order.objects.get()

        self.assertRedirects(
            response, reverse("razorpay_checkout", args=[encrypt_pk(order.pk)]), fetch_redirect_response=False
        )
        self.assertEqual(order.payment_method, "stripe")
        self.assertEqual(order.payment_status, "pending")
        self.assertEqual(order.stripe_session_id, "order_test_1")
        self.assertEqual(order.total, Decimal("600"))

        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 8)
        create.assert_called_once()

    def test_payment_page_shows_the_key_and_amount(self):
        self.checkout_online()
        order = Order.objects.get()
        response = self.client.get(reverse("razorpay_checkout", args=[encrypt_pk(order.pk)]))

        self.assertContains(response, "rzp_test_dummy")
        self.assertContains(response, "order_test_1")
        self.assertContains(response, "60000")

    def test_online_choice_is_refused_when_keys_are_missing(self):
        self.client.post(reverse("add_to_cart"), {"variant_id": self.variant.pk, "quantity": 1})

        with override_settings(RAZORPAY_KEY_ID=""):
            response = self.client.post(reverse("checkout"), {**ADDRESS, "payment_method": "stripe"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    def test_order_is_kept_when_razorpay_cannot_start(self):
        self.client.post(reverse("add_to_cart"), {"variant_id": self.variant.pk, "quantity": 1})

        with patch.object(payments, "create_gateway_order", side_effect=payments.PaymentError("down")):
            response = self.client.post(reverse("checkout"), {**ADDRESS, "payment_method": "stripe"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.get().payment_status, "pending")

    def test_cod_still_works(self):
        self.client.post(reverse("add_to_cart"), {"variant_id": self.variant.pk, "quantity": 1})
        self.client.post(reverse("checkout"), ADDRESS)

        self.assertEqual(Order.objects.get().payment_method, "cod")

    # ---------- return page ----------
    def test_return_page_marks_order_paid(self):
        self.checkout_online()
        order = Order.objects.get()

        response = self.return_page(order)

        order.refresh_from_db()
        self.assertRedirects(response, reverse("order_confirmation", args=[encrypt_pk(order.pk)]), fetch_redirect_response=False)
        self.assertEqual(order.payment_status, "paid")
        self.assertEqual(order.stripe_payment_intent, "pay_test_1")
        self.assertIsNotNone(order.paid_at)

    def test_return_page_rejects_a_wrong_signature(self):
        self.checkout_online()
        order = Order.objects.get()

        self.return_page(order, signature="forged")

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    def test_return_page_rejects_another_razorpay_order(self):
        self.checkout_online()
        order = Order.objects.get()

        self.return_page(order, gateway_order="order_other", signature=sign("order_other", "pay_test_1"))

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    def test_return_page_unpaid_payment_stays_pending(self):
        self.checkout_online()
        order = Order.objects.get()

        self.return_page(order, paid=False)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    def test_another_user_cannot_use_the_return_page(self):
        self.checkout_online()
        order = Order.objects.get()
        User.objects.create(name="Other", email="other@example.com", password=make_password("Oth@1234"), role="customer")
        self.client.post(reverse("login"), {"email": "other@example.com", "password": "Oth@1234"})

        response = self.return_page(order)

        order.refresh_from_db()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(order.payment_status, "pending")

    def test_pay_now_reuses_the_razorpay_order(self):
        self.checkout_online()
        order = Order.objects.get()

        with patch.object(payments, "create_gateway_order") as create:
            response = self.client.post(reverse("pay_now", args=[encrypt_pk(order.pk)]))

        create.assert_not_called()
        self.assertRedirects(response, reverse("razorpay_checkout", args=[encrypt_pk(order.pk)]), fetch_redirect_response=False)

    def test_pay_now_is_refused_for_a_paid_order(self):
        self.checkout_online()
        order = Order.objects.get()
        order.payment_status = "paid"
        order.save()

        with patch.object(payments, "create_gateway_order") as create:
            self.client.post(reverse("pay_now", args=[encrypt_pk(order.pk)]))

        create.assert_not_called()

    # ---------- webhook ----------
    def test_webhook_with_bad_signature_is_rejected(self):
        response, _ = self.webhook({"id": "pay_test_1"}, signature="forged")

        self.assertEqual(response.status_code, 400)

    def test_webhook_needs_no_login_or_csrf_token_and_marks_paid(self):
        self.checkout_online()
        order = Order.objects.get()

        response, _ = self.webhook({"id": "pay_test_1", "order_id": "order_test_1", "status": "captured", "amount": 60000})

        order.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(order.payment_status, "paid")

    def test_webhook_payment_is_applied_once(self):
        self.checkout_online()
        order = Order.objects.get()
        payment = {"id": "pay_test_1", "order_id": "order_test_1", "status": "captured", "amount": 60000}

        self.webhook(payment)
        response, refund = self.webhook(payment)

        order.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(order.payment_status, "paid")
        refund.assert_not_called()

    def test_webhook_wrong_amount_is_ignored(self):
        self.checkout_online()
        order = Order.objects.get()

        self.webhook({"id": "pay_test_1", "order_id": "order_test_1", "status": "captured", "amount": 1})

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    def test_payment_after_cancellation_is_refunded(self):
        self.checkout_online()
        order = Order.objects.get()
        cancel_order(order.pk)

        response, refund = self.webhook({"id": "pay_test_1", "order_id": "order_test_1", "status": "captured", "amount": 60000})

        order.refresh_from_db()
        refund.assert_called_once_with("pay_test_1")
        self.assertEqual(order.payment_status, "refunded")
        self.assertEqual(order.status, "cancelled")

    # ---------- cancel ----------
    def test_cancelling_a_paid_order_refunds_it(self):
        self.checkout_online()
        order = Order.objects.get()
        order.payment_status = "paid"
        order.stripe_payment_intent = "pay_test_1"
        order.save()

        with patch.object(payments, "refund_payment") as refund:
            cancel_order(order.pk)

        order.refresh_from_db()
        refund.assert_called_once_with("pay_test_1")
        self.assertEqual(order.payment_status, "refunded")

    # ---------- keys ----------
    def test_signature_check(self):
        self.assertTrue(payments.verify_signature("order_1", "pay_1", sign("order_1", "pay_1")))
        self.assertFalse(payments.verify_signature("order_1", "pay_1", "forged"))
        self.assertFalse(payments.verify_signature("order_1", "", sign("order_1", "")))

    def test_placeholder_or_empty_keys_keep_online_payment_off(self):
        for key in ("", "   ", "rzp_test_...", "your_key_here", "sk_test_abc"):
            with override_settings(RAZORPAY_KEY_ID=key):
                self.assertFalse(payments.razorpay_enabled(), key)

        with override_settings(RAZORPAY_KEY_SECRET=""):
            self.assertFalse(payments.razorpay_enabled())

        self.assertTrue(payments.razorpay_enabled())


@override_settings(
    FERNET_KEY=Fernet.generate_key().decode(),
    FREE_DELIVERY_ABOVE=500,
    DELIVERY_FEE=40,
    DEMO_GATEWAY=True,
    RAZORPAY_KEY_ID="",
    RAZORPAY_KEY_SECRET="",
)
class DemoGatewayTests(TestCase):

    def setUp(self):
        User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        category = Category.objects.create(name="Clothing")
        product = Product.objects.create(name="Shirt", category=category, price=Decimal("300"))
        self.variant = ProductVariant.objects.create(product=product, sku="SKU-SHIRT", stock=10)
        self.client.post(reverse("login"), {"email": "customer@example.com", "password": "Cust@1234"})
        self.client.post(reverse("add_to_cart"), {"variant_id": self.variant.pk, "quantity": 2})
        self.client.post(reverse("checkout"), {**ADDRESS, "payment_method": "stripe"})
        self.order = Order.objects.get()
        self.enc = encrypt_pk(self.order.pk)

    def test_checkout_opens_the_demo_page(self):
        self.assertTrue(self.order.stripe_session_id.startswith("demo_order_"))
        response = self.client.get(reverse("razorpay_checkout", args=[self.enc]))

        self.assertContains(response, "DEMO PAYMENT")

    def test_demo_pay_marks_the_order_paid(self):
        response = self.client.post(reverse("demo_pay", args=[self.enc]), {"result": "pay"})

        self.order.refresh_from_db()
        self.assertRedirects(response, reverse("order_confirmation", args=[self.enc]), fetch_redirect_response=False)
        self.assertEqual(self.order.payment_status, "paid")
        self.assertTrue(self.order.stripe_payment_intent.startswith("demo_pay_"))

    def test_demo_fail_keeps_the_order_payable(self):
        self.client.post(reverse("demo_pay", args=[self.enc]), {"result": "fail"})

        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "failed")
        self.assertTrue(self.order.needs_online_payment)

    def test_cancelling_a_demo_paid_order_refunds_without_razorpay(self):
        self.client.post(reverse("demo_pay", args=[self.enc]), {"result": "pay"})

        cancel_order(self.order.pk)

        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "refunded")

    def test_demo_pay_is_refused_when_the_demo_is_off(self):
        with override_settings(DEMO_GATEWAY=False):
            response = self.client.post(reverse("demo_pay", args=[self.enc]), {"result": "pay"})

        self.order.refresh_from_db()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.order.payment_status, "pending")
