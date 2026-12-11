"""python manage.py test fastapi_service"""
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.test import override_settings

from accounts.models import User
from audit.models import AuditLog
from orders.models import Order

from .api_testcase import PASSWORD, ApiTestCase, api_settings, needs_fastapi


@needs_fastapi
@api_settings
class AccountsApiTests(ApiTestCase):

    def post(self, url, **body):
        return self.client.post(url, json=body)

    # ---------- who am I / login ----------
    def test_me_when_logged_out(self):
        data = self.client.get("/api/accounts/me").json()

        self.assertEqual((data["logged_in"], data["user"]), (False, None))

    def test_login_logs_in_on_the_session_cookie_and_is_audited(self):
        response = self.post("/api/accounts/login", email="Customer@Example.com", password=PASSWORD)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("sessionid", response.headers.get("set-cookie", ""))
        self.assertEqual(response.json()["user"]["email"], "customer@example.com")
        self.assertTrue(AuditLog.objects.filter(action="login", user_email="customer@example.com").exists())

        me = self.client.get("/api/accounts/me").json()
        self.assertTrue(me["logged_in"])
        self.assertEqual(me["user"]["role"], "customer")
        self.assertTrue(1700 <= me["idle_seconds_left"] <= 1800)

    def test_login_failures(self):
        guest = User.objects.create(name="G", email="g@example.com", password="x", is_guest=True)
        User.objects.create(name="Off", email="off@example.com", password=make_password(PASSWORD), is_active=False)

        self.assertEqual(self.post("/api/accounts/login", email="", password="").status_code, 400)
        self.assertEqual(self.post("/api/accounts/login", email="nobody@example.com", password=PASSWORD).status_code, 401)
        self.assertEqual(self.post("/api/accounts/login", email="customer@example.com", password="wrong").status_code, 401)
        self.assertEqual(self.post("/api/accounts/login", email=guest.email, password=PASSWORD).status_code, 403)
        self.assertEqual(self.post("/api/accounts/login", email="off@example.com", password=PASSWORD).status_code, 403)

        failed = AuditLog.objects.filter(action="login_failed")
        self.assertEqual(failed.count(), 5 - 1)          # the empty form is not a login attempt
        self.assertNotIn(PASSWORD, "".join(failed.values_list("summary", flat=True)))

    @override_settings(ADMIN_HOST="admin.localhost")
    def test_the_admin_address_is_for_admins_only(self):
        headers = {"host": "admin.localhost:8001"}

        shop = self.client.post("/api/accounts/login", headers=headers,
                                json={"email": "customer@example.com", "password": PASSWORD})
        admin = self.client.post("/api/accounts/login", headers=headers,
                                 json={"email": "admin@example.com", "password": PASSWORD})
        register = self.client.post("/api/accounts/register", headers=headers, json={
            "name": "A", "email": "a@example.com", "password": PASSWORD, "confirm_password": PASSWORD})

        self.assertEqual((shop.status_code, admin.status_code, register.status_code), (403, 200, 403))

    def test_a_foreign_origin_cannot_log_in_through_the_browser(self):
        response = self.client.post(
            "/api/accounts/login", headers={"Origin": "http://evil.example"},
            json={"email": "customer@example.com", "password": PASSWORD})

        self.assertEqual(response.status_code, 403)

    # ---------- register / guest ----------
    def test_register(self):
        response = self.post("/api/accounts/register", name="Ann", email="Ann@Example.com",
                             password=PASSWORD, confirm_password=PASSWORD)

        self.assertEqual(response.status_code, 201, response.text)
        user = User.objects.get(email="ann@example.com")
        self.assertEqual((user.role, user.is_guest), ("customer", False))
        self.assertTrue(self.client.get("/api/accounts/me").json()["logged_in"])

    def test_register_checks(self):
        def register(**changes):
            body = {"name": "Ann", "email": "ann@example.com", "password": PASSWORD,
                    "confirm_password": PASSWORD, **changes}
            return self.post("/api/accounts/register", **body)

        self.assertEqual(register(name="").status_code, 400)
        self.assertEqual(register(email="not-an-email").status_code, 400)
        self.assertEqual(register(confirm_password="other").json()["error"], "Passwords do not match.")
        self.assertEqual(register(password="abc", confirm_password="abc").status_code, 400)
        self.assertEqual(register(email="customer@example.com").status_code, 409)
        self.assertFalse(User.objects.filter(email="ann@example.com").exists())

    def test_register_upgrades_an_old_guest_account(self):
        guest = User.objects.create(name="Guest", email="g@example.com", password="x", is_guest=True)

        response = self.post("/api/accounts/register", name="Gina", email="g@example.com",
                             password=PASSWORD, confirm_password=PASSWORD)

        guest.refresh_from_db()
        self.assertEqual((response.status_code, guest.name, guest.is_guest), (201, "Gina", False))

    def test_guest(self):
        response = self.post("/api/accounts/guest", email="visitor@example.com")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["user"]["is_guest"])
        self.assertTrue(self.client.get("/api/accounts/me").json()["user"]["is_guest"])
        self.assertEqual(self.post("/api/accounts/guest", email="customer@example.com").status_code, 409)
        self.assertEqual(self.post("/api/accounts/guest", email="bad").status_code, 400)

    def test_visitor_cart_survives_the_guest_login(self):
        product = self.product("ROG")
        self.client.post("/api/cart/items", json={"variant_id": self.variant(product).pk, "quantity": 1})

        self.post("/api/accounts/guest", email="visitor@example.com")

        self.assertEqual(len(self.client.get("/api/cart").json()["lines"]), 1)

    # ---------- logout ----------
    def test_logout(self):
        self.post("/api/accounts/login", email="customer@example.com", password=PASSWORD)

        response = self.post("/api/accounts/logout")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action="logout", user_email="customer@example.com").exists())
        self.client.cookies.clear()
        self.assertFalse(self.client.get("/api/accounts/me").json()["logged_in"])

    # ---------- profile ----------
    def test_profile_name_and_phone(self):
        self.login(self.customer)

        ok = self.client.put("/api/accounts/profile", json={"name": "New Name", "phone": "+91 98765-43210"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.customer.refresh_from_db()
        self.assertEqual((self.customer.name, self.customer.phone), ("New Name", "9876543210"))
        self.assertEqual(self.customer.email, "customer@example.com")

        self.assertEqual(self.client.put("/api/accounts/profile", json={"name": "", "phone": ""}).status_code, 400)
        self.assertEqual(self.client.put("/api/accounts/profile", json={"name": "A", "phone": "12345"}).status_code, 400)

    def test_a_guest_has_no_profile(self):
        guest = User.objects.create(name="G", email="g@example.com", password="x", is_guest=True)
        self.login(guest, is_guest=True)

        self.assertEqual(self.client.put("/api/accounts/profile", json={"name": "A"}).status_code, 403)
        self.assertEqual(self.client.put("/api/accounts/profile", json={"name": "A"}).status_code, 403)

    def test_change_password(self):
        self.post("/api/accounts/login", email="customer@example.com", password=PASSWORD)
        new = "N3w-Str0ng#Pass!"

        wrong = self.post("/api/accounts/password", current_password="nope", new_password=new, confirm_password=new)
        same = self.post("/api/accounts/password", current_password=PASSWORD, new_password=PASSWORD, confirm_password=PASSWORD)
        weak = self.post("/api/accounts/password", current_password=PASSWORD, new_password="abc", confirm_password="abc")
        ok = self.post("/api/accounts/password", current_password=PASSWORD, new_password=new, confirm_password=new)

        self.assertEqual([wrong.status_code, same.status_code, weak.status_code, ok.status_code], [400, 400, 400, 200])

        # still logged in (new session key), and the new password works
        self.assertTrue(self.client.get("/api/accounts/me").json()["logged_in"])
        self.client.cookies.clear()
        self.assertEqual(self.post("/api/accounts/login", email="customer@example.com", password=new).status_code, 200)

    def test_guest_with_an_order_creates_a_password(self):
        guest = User.objects.create(name="Guest", email="g@example.com", password="x", is_guest=True)
        self.login(guest, is_guest=True)
        body = {"name": "Gina", "phone": "9876543210", "new_password": PASSWORD, "confirm_password": PASSWORD}

        # without an order it is refused
        self.assertEqual(self.client.post("/api/accounts/guest/create-password", json=body).status_code, 403)

        Order.objects.create(
            user=guest, customer_name="Guest", email="g@example.com", phone="9876543210", address="12 Main St",
            city="Pune", state="MH", pincode="411001", payment_method="cod", subtotal=100, total=140)

        ok = self.client.post("/api/accounts/guest/create-password", json=body)

        guest.refresh_from_db()
        self.assertEqual((ok.status_code, guest.is_guest, guest.name), (200, False, "Gina"))
        self.assertFalse(self.client.get("/api/accounts/me").json()["user"]["is_guest"])

    # ---------- admin dashboard ----------
    def test_dashboard_is_admin_only_and_has_sales(self):
        self.assertEqual(self.client.get("/api/accounts/dashboard").status_code, 401)
        self.login(self.customer)
        self.assertEqual(self.client.get("/api/accounts/dashboard").status_code, 403)

        Order.objects.create(
            user=self.customer, customer_name="C", email="c@example.com", phone="9876543210", address="12 Main St",
            city="Pune", state="MH", pincode="411001", payment_method="cod", subtotal=100, total=140)

        self.login(self.admin)
        data = self.client.get("/api/accounts/dashboard").json()

        self.assertEqual(data["ranges"], [15, 30, 60, 90])
        self.assertEqual(len(data["todays_orders"]), 1)
        self.assertEqual(data["sales"]["orders_total"], 1)
        self.assertEqual(data["sales"]["total"], 140.0)

        self.assertEqual(len(self.client.get("/api/accounts/dashboard/sales", params={"days": 30}).json()["labels"]), 30)
        self.assertEqual(len(self.client.get("/api/accounts/dashboard/sales", params={"days": 7}).json()["labels"]), 15)
