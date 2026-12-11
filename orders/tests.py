from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth.hashers import make_password
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from accounts.models import User
from cart.models import Cart
from categories.models import Category
from config.utils import decrypt_pk, encrypt_pk
from products.models import Product, ProductVariant
from .models import Order
from .utils import (
    OrderError, amount_in_words, cancel_order, change_status,
    daily_report_data, place_order,
)

ADDRESS = {
    "customer_name": "Asha Verma",
    "phone": "9876543210",
    "address": "12 Station Road",
    "city": "Jodhpur",
    "state": "Rajasthan",
    "pincode": "342001",
}


# The encrypted IDs in the URLs need a key while testing
@override_settings(
    FERNET_KEY=Fernet.generate_key().decode(),
    FREE_DELIVERY_ABOVE=500,
    DELIVERY_FEE=40,
)
class OrderTests(TestCase):

    def setUp(self):
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.other = User.objects.create(
            name="Other", email="other@example.com",
            password=make_password("Other@1234"), role="customer",
        )
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com",
            password=make_password("Admin@1234"), role="admin",
        )
        self.category = Category.objects.create(name="Clothing")

    # ---------- helpers ----------
    def make_variant(self, name="Shirt", price="300", discount=None, stock=10):
        product = Product.objects.create(
            name=name,
            category=self.category,
            price=Decimal(price),
            discount_price=Decimal(discount) if discount else None,
        )
        return ProductVariant.objects.create(
            product=product, sku=f"SKU-{name}".upper().replace(" ", "-"), stock=stock
        )

    def login(self, email, password):
        self.client.post(reverse("login"), {"email": email, "password": password})

    def login_customer(self):
        self.login("customer@example.com", "Cust@1234")

    def login_other(self):
        self.login("other@example.com", "Other@1234")

    def login_admin(self):
        self.login("admin@example.com", "Admin@1234")

    def add(self, variant, quantity=1):
        return self.client.post(reverse("add_to_cart"), {
            "variant_id": variant.pk, "quantity": quantity,
        })

    def place(self, variant, quantity=1, address=None):
        """Add to the cart and check out as the logged-in user."""
        self.add(variant, quantity)

        return self.client.post(reverse("checkout"), address or ADDRESS)

    def order_url(self, name, order):
        return reverse(name, args=[encrypt_pk(order.pk)])

    def assert_goes_to(self, response, name, order):
        """The redirect points to this order (the encrypted id differs on every call)."""
        self.assertEqual(response.status_code, 302)
        token = response.url.rstrip("/").rsplit("/", 1)[-1]
        self.assertEqual(decrypt_pk(token), order.pk)
        self.assertEqual(response.url, reverse(name, args=[token]))

    # ---------- checkout ----------
    def test_checkout_page_opens_with_items(self):
        self.login_customer()
        self.add(self.make_variant())

        self.assertEqual(self.client.get(reverse("checkout")).status_code, 200)

    def test_checkout_creates_order_and_reduces_stock(self):
        variant = self.make_variant(price="300", stock=10)
        self.login_customer()

        response = self.place(variant, 2)

        order = Order.objects.get()
        self.assert_goes_to(response, "order_confirmation", order)

        self.assertEqual(order.user, self.customer)
        self.assertEqual(order.status, "placed")
        self.assertEqual(order.payment_method, "cod")
        self.assertEqual(order.payment_status, "pending")
        self.assertEqual(order.subtotal, Decimal("600"))
        self.assertEqual(order.delivery_fee, Decimal("0"))
        self.assertEqual(order.total, Decimal("600"))
        self.assertEqual(order.email, "customer@example.com")
        self.assertEqual(order.pincode, "342001")

        item = order.items.get()
        self.assertEqual(item.quantity, 2)
        self.assertEqual(item.product_name, "Shirt")

        variant.refresh_from_db()
        self.assertEqual(variant.stock, 8)

        # The cart is emptied
        self.assertEqual(Cart.objects.get(user=self.customer).items.count(), 0)

    def test_delivery_fee_is_added_below_the_free_limit(self):
        self.login_customer()

        self.place(self.make_variant(price="100"))

        order = Order.objects.get()
        self.assertEqual(order.delivery_fee, Decimal("40"))
        self.assertEqual(order.total, Decimal("140"))

    def test_order_keeps_the_price_when_the_product_changes(self):
        variant = self.make_variant(price="1000", discount="800")
        self.login_customer()
        self.place(variant)

        product = variant.product
        product.name = "Renamed"
        product.discount_price = None
        product.save()

        item = Order.objects.get().items.get()
        self.assertEqual(item.product_name, "Shirt")
        self.assertEqual(item.unit_price, Decimal("800"))
        self.assertEqual(item.mrp, Decimal("1000"))
        self.assertEqual(Order.objects.get().savings, Decimal("200"))

    def test_order_survives_when_the_variant_is_deleted(self):
        variant = self.make_variant()
        self.login_customer()
        self.place(variant)

        variant.delete()

        item = Order.objects.get().items.get()
        self.assertIsNone(item.variant)
        self.assertEqual(item.sku, "SKU-SHIRT")

    def test_guest_can_check_out(self):
        self.client.post(reverse("guest"), {"email": "guest@example.com"})

        self.place(self.make_variant())

        order = Order.objects.get()
        self.assertTrue(order.user.is_guest)
        self.assertEqual(order.email, "guest@example.com")

    def test_visitor_is_sent_to_choose_before_checkout(self):
        self.add(self.make_variant())

        self.assertRedirects(self.client.get(reverse("checkout")), reverse("checkout_options"))

    def test_invalid_form_shows_errors_and_creates_nothing(self):
        variant = self.make_variant()
        self.login_customer()

        bad = dict(ADDRESS, phone="12345", pincode="0123")
        response = self.place(variant, address=bad)

        self.assertEqual(response.status_code, 200)
        self.assertIn("phone", response.context["errors"])
        self.assertIn("pincode", response.context["errors"])
        self.assertEqual(Order.objects.count(), 0)

        variant.refresh_from_db()
        self.assertEqual(variant.stock, 10)

    def test_last_address_is_filled_in_next_time(self):
        self.login_customer()
        self.place(self.make_variant())

        self.add(self.make_variant(name="Cap"))
        response = self.client.get(reverse("checkout"))

        self.assertEqual(response.context["values"]["city"], "Jodhpur")

    def test_item_sold_out_meanwhile_goes_back_to_cart(self):
        variant = self.make_variant(stock=5)
        self.login_customer()
        self.add(variant, 2)

        ProductVariant.objects.filter(pk=variant.pk).update(stock=0)

        response = self.client.post(reverse("checkout"), ADDRESS)

        self.assertRedirects(response, reverse("cart_view"))
        self.assertEqual(Order.objects.count(), 0)

    def test_place_order_stops_when_stock_is_too_low(self):
        variant = self.make_variant(stock=5)
        self.login_customer()
        self.add(variant, 3)

        # Someone else bought most of it after the page was shown
        ProductVariant.objects.filter(pk=variant.pk).update(stock=1)

        cart = Cart.objects.get(user=self.customer)

        with self.assertRaises(OrderError):
            place_order(self.customer, cart, dict(ADDRESS))

        variant.refresh_from_db()
        self.assertEqual(variant.stock, 1)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(cart.items.count(), 1)

    def test_order_numbers_count_up_during_the_day(self):
        self.login_customer()

        self.place(self.make_variant(name="One"))
        self.place(self.make_variant(name="Two"))

        numbers = list(Order.objects.order_by("pk").values_list("order_number", flat=True))
        prefix = f"SE-{timezone.localdate():%Y%m%d}-"

        self.assertEqual(numbers, [prefix + "0001", prefix + "0002"])

    # ---------- my orders ----------
    def test_my_orders_shows_only_own_orders(self):
        self.login_customer()
        self.place(self.make_variant(name="Mine"))
        self.client.post(reverse("logout"))

        self.login_other()
        self.place(self.make_variant(name="Theirs"))

        response = self.client.get(reverse("my_orders"))

        self.assertEqual([o.user for o in response.context["orders"]], [self.other])

    def test_my_orders_needs_login(self):
        response = self.client.get(reverse("my_orders"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_my_orders_status_filter(self):
        self.login_customer()
        self.place(self.make_variant(name="One"))
        self.place(self.make_variant(name="Two"))

        first = Order.objects.order_by("pk").first()
        cancel_order(first.pk)

        response = self.client.get(reverse("my_orders"), {"status": "cancelled"})

        self.assertEqual([o.pk for o in response.context["orders"]], [first.pk])

    def test_other_user_cannot_see_an_order(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()
        self.client.post(reverse("logout"))

        self.login_other()

        self.assertEqual(self.client.get(self.order_url("order_detail", order)).status_code, 404)
        self.assertEqual(self.client.get(self.order_url("invoice_pdf", order)).status_code, 404)
        self.assertEqual(self.client.get(self.order_url("order_confirmation", order)).status_code, 404)
        self.assertEqual(self.client.post(self.order_url("cancel_my_order", order)).status_code, 404)

        order.refresh_from_db()
        self.assertEqual(order.status, "placed")

    def test_a_wrong_id_is_a_404(self):
        self.login_customer()

        self.assertEqual(
            self.client.get(reverse("order_detail", args=["not-a-real-id"])).status_code, 404
        )

    # ---------- cancel ----------
    def test_customer_can_cancel_and_stock_comes_back(self):
        variant = self.make_variant(stock=10)
        self.login_customer()
        self.place(variant, 3)
        order = Order.objects.get()

        variant.refresh_from_db()
        self.assertEqual(variant.stock, 7)

        response = self.client.post(self.order_url("cancel_my_order", order))

        self.assert_goes_to(response, "order_detail", order)

        order.refresh_from_db()
        variant.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertIsNotNone(order.cancelled_at)
        self.assertEqual(variant.stock, 10)

    def test_cancelling_twice_does_not_return_stock_twice(self):
        variant = self.make_variant(stock=10)
        self.login_customer()
        self.place(variant, 3)
        order = Order.objects.get()

        self.client.post(self.order_url("cancel_my_order", order))
        self.client.post(self.order_url("cancel_my_order", order))

        variant.refresh_from_db()
        self.assertEqual(variant.stock, 10)

    def test_customer_cannot_cancel_a_shipped_order(self):
        variant = self.make_variant(stock=10)
        self.login_customer()
        self.place(variant)
        order = Order.objects.get()
        change_status(order.pk, "shipped")

        self.client.post(self.order_url("cancel_my_order", order))

        order.refresh_from_db()
        self.assertEqual(order.status, "shipped")

    def test_cancel_needs_post(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        self.assertEqual(self.client.get(self.order_url("cancel_my_order", order)).status_code, 405)

    # ---------- admin: status ----------
    def test_admin_moves_an_order_forward(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()
        self.client.post(reverse("logout"))

        self.login_admin()
        url = self.order_url("admin_update_status", order)

        self.client.post(url, {"status": "confirmed"})
        order.refresh_from_db()
        self.assertEqual(order.status, "confirmed")

        self.client.post(url, {"status": "placed"})        # backwards: refused
        order.refresh_from_db()
        self.assertEqual(order.status, "confirmed")

        self.client.post(url, {"status": "delivered"})
        order.refresh_from_db()
        self.assertEqual(order.status, "delivered")
        self.assertEqual(order.payment_status, "paid")     # Cash on Delivery

    def test_status_cannot_be_changed_after_delivery_or_cancel(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        change_status(order.pk, "delivered")

        with self.assertRaises(OrderError):
            change_status(order.pk, "cancelled")

        with self.assertRaises(OrderError):
            change_status(order.pk, "shipped")

    def test_unknown_status_is_refused(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        with self.assertRaises(OrderError):
            change_status(order.pk, "flying")

    def test_admin_cancel_of_a_shipped_order_returns_stock(self):
        variant = self.make_variant(stock=10)
        self.login_customer()
        self.place(variant, 4)
        order = Order.objects.get()
        change_status(order.pk, "shipped")

        change_status(order.pk, "cancelled")

        variant.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual(variant.stock, 10)

    def test_customer_cannot_use_the_admin_pages(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        for url in (
            reverse("admin_orders"),
            reverse("admin_daily_report"),
            self.order_url("admin_order_detail", order),
        ):
            self.assertRedirects(self.client.get(url), reverse("home"), fetch_redirect_response=False)

        self.client.post(self.order_url("admin_update_status", order), {"status": "shipped"})
        order.refresh_from_db()
        self.assertEqual(order.status, "placed")

    # ---------- admin: list ----------
    def test_admin_list_filters_by_date_and_status(self):
        self.login_customer()
        self.place(self.make_variant(name="Old"))
        self.place(self.make_variant(name="New"))
        old, new = Order.objects.order_by("pk")

        Order.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
        cancel_order(new.pk)
        self.client.post(reverse("logout"))

        self.login_admin()

        # Opening the page shows today's orders with the Today button highlighted
        response = self.client.get(reverse("admin_orders"))
        self.assertEqual([o.pk for o in response.context["orders"]], [new.pk])
        self.assertEqual(response.context["active_range"], "today")
        self.assertEqual(response.context["date_from"], timezone.localdate().isoformat())

        # Empty dates (the Clear link) show every order
        response = self.client.get(reverse("admin_orders"), {"from": "", "to": ""})
        self.assertEqual([o.pk for o in response.context["orders"]], [new.pk, old.pk])
        self.assertEqual(response.context["active_range"], "")

        today = timezone.localdate().isoformat()
        response = self.client.get(reverse("admin_orders"), {"from": today, "to": today})
        self.assertEqual([o.pk for o in response.context["orders"]], [new.pk])

        response = self.client.get(reverse("admin_orders"), {"from": "", "to": "", "status": "placed"})
        self.assertEqual([o.pk for o in response.context["orders"]], [old.pk])

        # A date that makes no sense is ignored
        response = self.client.get(reverse("admin_orders"), {"from": "garbage"})
        self.assertEqual(response.status_code, 200)

    def test_admin_order_detail_opens(self):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()
        self.client.post(reverse("logout"))

        self.login_admin()

        self.assertEqual(self.client.get(self.order_url("admin_order_detail", order)).status_code, 200)

    # ---------- PDFs (WeasyPrint is replaced here) ----------
    @patch("orders.views.render_pdf", return_value=b"%PDF-1.4 test")
    def test_customer_downloads_own_invoice(self, mocked):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        response = self.client.get(self.order_url("invoice_pdf", order))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(order.order_number, response["Content-Disposition"])

        context = mocked.call_args[0][2]
        self.assertEqual(context["order"], order)
        self.assertIn("Rupees", context["amount_words"])

    @patch("orders.views.render_pdf", return_value=b"%PDF-1.4 test")
    def test_admin_downloads_any_invoice(self, mocked):
        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()
        self.client.post(reverse("logout"))

        self.login_admin()

        self.assertEqual(self.client.get(self.order_url("invoice_pdf", order)).status_code, 200)

    @patch("orders.views.render_pdf", return_value=b"%PDF-1.4 test")
    def test_admin_downloads_the_daily_report(self, mocked):
        self.login_customer()
        self.place(self.make_variant())
        self.client.post(reverse("logout"))

        self.login_admin()
        response = self.client.get(reverse("admin_daily_report"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(mocked.call_args[0][1], "orders/daily_report.html")

    def test_missing_pdf_library_shows_a_message(self):
        from .pdf import PdfUnavailable

        self.login_customer()
        self.place(self.make_variant())
        order = Order.objects.get()

        with patch("orders.views.render_pdf", side_effect=PdfUnavailable("no pango")):
            response = self.client.get(self.order_url("invoice_pdf", order))

        self.assert_goes_to(response, "order_detail", order)

    # ---------- daily report numbers ----------
    def test_daily_report_counts_cancelled_orders_separately(self):
        self.login_customer()
        self.place(self.make_variant(name="Shirt", price="300"), 2)      # 600
        self.place(self.make_variant(name="Cap", price="100"), 1)        # 100 + 40
        self.place(self.make_variant(name="Bag", price="900"), 1)        # cancelled
        bag_order = Order.objects.order_by("pk").last()
        cancel_order(bag_order.pk)

        report = daily_report_data(timezone.localdate())

        self.assertEqual(report["orders_count"], 2)
        self.assertEqual(report["items_sold"], 3)
        self.assertEqual(report["total_sales"], Decimal("740"))
        self.assertEqual(report["paid_amount"], Decimal("0"))  # nothing delivered yet
        self.assertEqual(report["cancelled_count"], 1)
        self.assertEqual(report["cancelled_value"], Decimal("900"))
        self.assertEqual(
            [(row["name"], row["quantity"]) for row in report["product_summary"]],
            [("Shirt", 2), ("Cap", 1)],
        )

    def test_daily_report_paid_amount_counts_cod_when_delivered(self):
        self.login_customer()
        self.place(self.make_variant(name="Cap", price="100"), 1)        # 100 + 40
        order = Order.objects.get()

        self.assertEqual(daily_report_data(timezone.localdate())["paid_amount"], Decimal("0"))

        for status in ("confirmed", "shipped", "delivered"):
            change_status(order.pk, status)

        order.refresh_from_db()
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(daily_report_data(timezone.localdate())["paid_amount"], Decimal("140"))

    def test_daily_report_for_another_day_is_empty(self):
        self.login_customer()
        self.place(self.make_variant())

        report = daily_report_data(timezone.localdate() - timedelta(days=3))

        self.assertEqual(report["orders_count"], 0)
        self.assertEqual(report["total_sales"], Decimal("0"))

    # ---------- guest lookup ----------
    @patch("orders.views.render_pdf", return_value=b"%PDF-1.4 test")
    def test_lookup_with_number_and_email(self, mocked):
        self.client.post(reverse("guest"), {"email": "guest@example.com"})
        self.place(self.make_variant())
        order = Order.objects.get()
        self.client.post(reverse("logout"))

        wrong = self.client.post(reverse("guest_lookup"), {
            "order_number": order.order_number, "email": "someone@example.com",
        })
        self.assertContains(wrong, "No order found")
        self.assertEqual(self.client.get(self.order_url("order_detail", order)).status_code, 404)

        right = self.client.post(reverse("guest_lookup"), {
            "order_number": order.order_number.lower(), "email": "GUEST@example.com",
        })
        self.assert_goes_to(right, "order_detail", order)
        self.assertEqual(self.client.get(self.order_url("invoice_pdf", order)).status_code, 200)

        # Looking an order up does not allow cancelling it
        self.client.post(self.order_url("cancel_my_order", order))
        order.refresh_from_db()
        self.assertEqual(order.status, "placed")

    # ---------- small helpers ----------
    def test_amount_in_words(self):
        self.assertEqual(amount_in_words(Decimal("100000")), "Rupees One Lakh Only")
        self.assertEqual(
            amount_in_words(Decimal("1250.50")),
            "Rupees One Thousand Two Hundred Fifty and Fifty Paise Only",
        )
        self.assertEqual(amount_in_words(Decimal("0")), "Rupees Zero Only")
        self.assertEqual(
            amount_in_words(Decimal("12345678")),
            "Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight Only",
        )