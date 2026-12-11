"""python manage.py test fastapi_service"""
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.hashers import make_password

from accounts.models import User
from orders.models import Order

from .api_testcase import PASSWORD, ApiTestCase, api_settings, needs_fastapi

ADDRESS = {
    "customer_name": "Ann Lee", "phone": "9876543210", "address": "12 Main Street",
    "city": "Pune", "state": "Maharashtra", "pincode": "411001",
}


@needs_fastapi
@api_settings
class OrdersApiTests(ApiTestCase):

    def fill_cart(self, product, quantity=1):
        return self.client.post("/api/cart/items", json={
            "variant_id": self.variant(product).pk, "quantity": quantity})

    def place(self, **changes):
        return self.client.post("/api/orders/checkout", json={**ADDRESS, **changes})

    def order_of(self, response):
        return response.json()["order"]

    # =====================================================
    # Checkout
    # =====================================================

    def test_checkout_needs_a_login_or_guest(self):
        self.assertEqual(self.client.get("/api/orders/checkout").status_code, 401)
        self.assertEqual(self.client.post("/api/orders/checkout", json=ADDRESS).status_code, 401)

    def test_preview_has_the_cart_the_address_and_the_payment_methods(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG", price="800"))
        self.place()                                      # an earlier order: its address fills the form
        self.fill_cart(self.product("Mouse", price="900"))

        data = self.client.get("/api/orders/checkout").json()

        self.assertEqual(data["cart"]["summary"]["subtotal"], 900.0)
        self.assertEqual(data["address"]["city"], "Pune")
        self.assertEqual(data["payment_methods"], ["cod"])
        self.assertEqual(data["email"], "customer@example.com")

    def test_cod_order_is_placed_stock_goes_down_and_the_cart_is_emptied(self):
        product = self.product("ROG", price="300", stock=5)
        self.login(self.customer)
        self.fill_cart(product, 2)

        response = self.place()

        self.assertEqual(response.status_code, 201, response.text)
        order = self.order_of(response)
        self.assertTrue(order["order_number"].startswith("SE-"))
        self.assertEqual((order["total"], order["subtotal"], order["delivery_fee"]), (600.0, 600.0, 0.0))
        self.assertEqual((order["status"], order["payment_method"], order["payment_status"]), ("placed", "cod", "pending"))
        self.assertEqual(order["items"][0]["quantity"], 2)
        self.assertIsNone(response.json()["payment_url"])

        self.assertEqual(self.variant(product).stock, 3)
        self.assertEqual(self.client.get("/api/cart").json()["lines"], [])
        self.assertEqual(Order.objects.get().user, self.customer)

    def test_checks(self):
        self.login(self.customer)

        self.assertEqual(self.place().json()["error"], "Your cart is empty.")

        self.fill_cart(self.product("ROG"))
        bad = self.place(pincode="12", phone="123", city="")

        self.assertEqual(bad.status_code, 400)
        self.assertEqual(set(bad.json()["errors"]), {"pincode", "phone", "city"})
        self.assertEqual(self.place(payment_method="stripe").json()["errors"]["payment_method"], "Choose a payment method.")
        self.assertFalse(Order.objects.exists())

    def test_an_unavailable_item_blocks_the_order(self):
        product = self.product("ROG")
        self.login(self.customer)
        self.fill_cart(product)
        variant = self.variant(product)
        variant.stock = 0
        variant.save()

        self.assertEqual(self.place().status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_a_guest_may_leave_name_and_phone_empty(self):
        self.client.post("/api/accounts/guest", json={"email": "visitor@example.com"})
        self.fill_cart(self.product("ROG"))

        response = self.place(customer_name="", phone="")

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.order_of(response)["customer_name"], "Guest")

    def test_online_order_gets_a_payment_url_and_can_be_paid_again(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))

        with mock.patch("orders.payments.razorpay_enabled", return_value=True), \
                mock.patch("orders.payments.create_gateway_order", return_value={"id": "order_test_1"}) as create:
            self.assertEqual(self.client.get("/api/orders/checkout").json()["payment_methods"], ["cod", "stripe"])

            response = self.place(payment_method="stripe")
            order = self.order_of(response)

            self.assertEqual(response.status_code, 201, response.text)
            self.assertIn("/orders/pay/", response.json()["payment_url"])
            self.assertTrue(response.json()["payment_url"].endswith("/checkout/"))
            self.assertTrue(order["needs_online_payment"])
            self.assertEqual(Order.objects.get().stripe_session_id, "order_test_1")

            again = self.client.post(f"/api/orders/{order['id']}/pay")
            self.assertEqual(again.json()["payment_url"], response.json()["payment_url"])
            self.assertEqual(create.call_count, 1)     # the Razorpay order is made once

    def test_payment_failure_keeps_the_order_and_says_so(self):
        from orders import payments

        self.login(self.customer)
        self.fill_cart(self.product("ROG"))

        with mock.patch("orders.payments.razorpay_enabled", return_value=True), \
                mock.patch("orders.payments.create_gateway_order", side_effect=payments.PaymentError("Gateway is down.")):
            response = self.place(payment_method="stripe")

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()["payment_url"])
        self.assertIn("Gateway is down.", response.json()["payment_error"])
        self.assertEqual(Order.objects.count(), 1)

    def test_cod_order_needs_no_payment(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())

        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/pay").status_code, 400)

    # =====================================================
    # Customer
    # =====================================================

    def test_my_orders_detail_and_other_peoples_orders(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())

        listing = self.client.get("/api/orders").json()
        self.assertEqual([o["order_number"] for o in listing["results"]], [order["order_number"]])
        self.assertEqual(self.client.get("/api/orders", params={"status": "delivered"}).json()["results"], [])

        detail = self.client.get(f"/api/orders/{order['id']}").json()["order"]
        self.assertEqual(detail["items"][0]["product_name"], "ROG")
        self.assertTrue(detail["owner"])

        other = User.objects.create(
            name="Other", email="other@example.com", password=make_password(PASSWORD), role="customer")
        self.login(other)
        self.assertEqual(self.client.get(f"/api/orders/{order['id']}").status_code, 404)
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/cancel").status_code, 404)
        self.assertEqual(self.client.get("/api/orders").json()["results"], [])
        self.assertEqual(self.client.get("/api/orders/garbage").status_code, 404)

    def test_cancel_puts_the_stock_back_and_cannot_be_repeated(self):
        product = self.product("ROG", stock=5)
        self.login(self.customer)
        self.fill_cart(product, 2)
        order = self.order_of(self.place())
        self.assertEqual(self.variant(product).stock, 3)

        cancelled = self.client.post(f"/api/orders/{order['id']}/cancel")

        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["order"]["status"], "cancelled")
        self.assertEqual(self.variant(product).stock, 5)
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/cancel").status_code, 409)

    def test_delivered_order_shows_what_can_be_reviewed(self):
        product = self.product("ROG")
        self.login(self.customer)
        self.fill_cart(product)
        order = self.order_of(self.place())
        Order.objects.filter(pk=Order.objects.get().pk).update(status="delivered")

        detail = self.client.get(f"/api/orders/{order['id']}").json()["order"]
        listing = self.client.get("/api/orders").json()["results"][0]

        self.assertEqual(detail["items"][0]["review_slug"], product.slug)
        self.assertTrue(listing["awaiting_review"])

    def test_track_an_order_as_a_visitor(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())

        self.logout()
        number = order["order_number"]

        self.assertEqual(self.client.post("/api/orders/track", json={
            "order_number": number, "email": "wrong@example.com"}).status_code, 404)
        self.assertEqual(self.client.get(f"/api/orders/{order['id']}").status_code, 404)

        found = self.client.post("/api/orders/track", json={"order_number": number.lower(), "email": "CUSTOMER@example.com"})
        self.assertEqual(found.status_code, 200, found.text)
        self.assertFalse(found.json()["order"]["owner"])

        # the visitor got a session: the order can be opened again, but not cancelled
        self.assertEqual(self.client.get(f"/api/orders/{order['id']}").status_code, 200)
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/cancel").status_code, 401)

    def test_invoice_without_weasyprint_is_a_clear_503_and_foreign_is_404(self):
        from orders.pdf import PdfUnavailable

        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())

        with mock.patch("fastapi_service.orders.services.render_pdf", side_effect=PdfUnavailable("no")):
            self.assertEqual(self.client.get(f"/api/orders/{order['id']}/invoice").status_code, 503)

        with mock.patch("fastapi_service.orders.services.render_pdf", return_value=b"%PDF-1.4 test"):
            ok = self.client.get(f"/api/orders/{order['id']}/invoice")
            self.assertEqual(ok.headers["content-type"], "application/pdf")
            self.assertIn("invoice-SE-", ok.headers["content-disposition"])
            self.assertEqual(ok.content, b"%PDF-1.4 test")

            self.login(self.admin)                        # an admin can download any invoice
            self.assertEqual(self.client.get(f"/api/orders/{order['id']}/invoice").status_code, 200)

            self.logout()
            self.assertEqual(self.client.get(f"/api/orders/{order['id']}/invoice").status_code, 404)

    # =====================================================
    # Admin
    # =====================================================

    def test_admin_endpoints_are_admin_only(self):
        self.assertEqual(self.client.get("/api/orders/manage").status_code, 401)
        self.login(self.customer)

        for url in ("/api/orders/manage", "/api/orders/manage/report", "/api/orders/manage/report/pdf"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_admin_list_defaults_to_today_and_filters(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())

        self.login(self.admin)

        today = self.client.get("/api/orders/manage").json()
        self.assertEqual(today["total"], 1)
        self.assertEqual(today["date_from"], today["date_to"])

        everything = self.client.get("/api/orders/manage", params={"from": "", "to": ""}).json()
        self.assertEqual((everything["total"], everything["date_from"]), (1, ""))

        old = self.client.get("/api/orders/manage", params={"from": "2020-01-01", "to": "2020-01-31"}).json()
        self.assertEqual(old["total"], 0)

        by_status = self.client.get("/api/orders/manage", params={"status": "shipped", "from": "", "to": ""}).json()
        self.assertEqual(by_status["total"], 0)
        self.assertEqual(self.client.get(f"/api/orders/manage/{order['id']}").json()["order"]["customer_name"], "Ann Lee")

    def test_admin_moves_an_order_forward_and_cod_is_paid_on_delivery(self):
        self.login(self.customer)
        self.fill_cart(self.product("ROG"))
        order = self.order_of(self.place())
        self.login(self.admin)
        url = f"/api/orders/manage/{order['id']}/status"

        self.assertEqual(self.client.post(url, json={"status": "confirmed"}).json()["order"]["status"], "confirmed")
        self.assertEqual(self.client.post(url, json={"status": "bogus"}).status_code, 409)
        done = self.client.post(url, json={"status": "delivered"}).json()["order"]

        self.assertEqual((done["status"], done["payment_status"]), ("delivered", "paid"))
        self.assertIsNotNone(done["paid_at"])
        self.assertEqual(self.client.post(url, json={"status": "placed"}).status_code, 409)         # never backwards

    def test_admin_cancels_and_stock_returns(self):
        product = self.product("ROG", stock=5)
        self.login(self.customer)
        self.fill_cart(product, 2)
        order = self.order_of(self.place())
        self.login(self.admin)

        cancelled = self.client.post(f"/api/orders/manage/{order['id']}/status", json={"status": "cancelled"})

        self.assertEqual(cancelled.json()["order"]["status"], "cancelled")
        self.assertEqual(self.variant(product).stock, 5)

    def test_daily_report(self):
        product = self.product("ROG", price="700")
        self.login(self.customer)
        self.fill_cart(product, 2)
        self.place()
        self.fill_cart(product, 1)
        keep = self.order_of(self.place())
        self.login(self.admin)
        self.client.post(f"/api/orders/manage/{keep['id']}/status", json={"status": "cancelled"})

        report = self.client.get("/api/orders/manage/report").json()

        self.assertEqual((report["orders_count"], report["items_sold"], report["cancelled_count"]), (1, 2, 1))
        self.assertEqual(report["total_sales"], 1400.0)
        self.assertEqual(report["cancelled_value"], 700.0)
        self.assertEqual(report["product_summary"][0]["quantity"], 2)

        with mock.patch("fastapi_service.orders.services.render_pdf", return_value=b"%PDF-1.4"):
            pdf = self.client.get("/api/orders/manage/report/pdf", params={"date": report["day"]})
            self.assertEqual(pdf.status_code, 200)
            self.assertIn("daily-tally-", pdf.headers["content-disposition"])
