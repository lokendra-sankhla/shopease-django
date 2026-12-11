import json
from datetime import timedelta
from decimal import Decimal
from cryptography.fernet import Fernet
from django.contrib.auth.hashers import make_password
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from accounts.models import User
from categories.models import Category
from config.utils import encrypt_pk
from products.models import Product, ProductVariant
from .models import AuditLog


# The encrypted IDs in the URLs need a key while testing
@override_settings(FERNET_KEY=Fernet.generate_key().decode())
class AuditLogTests(TestCase):

    def setUp(self):
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com",
            password=make_password("Admin@1234"), role="admin",
        )
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.category = Category.objects.create(name="Laptops")
        AuditLog.objects.all().delete()      # start every test with an empty log

    # ---------- helpers ----------
    def login(self, email, password):
        return self.client.post(reverse("login"), {"email": email, "password": password})

    def login_admin(self):
        self.login("admin@example.com", "Admin@1234")

    def entries(self, **filters):
        return AuditLog.objects.filter(**filters)

    # ---------- admin only ----------
    def test_only_an_admin_can_open_the_log(self):
        # Not logged in: sent to the login page
        response = self.client.get(reverse("audit_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

        # A customer is sent away
        self.login("customer@example.com", "Cust@1234")
        self.assertRedirects(self.client.get(reverse("audit_list")), reverse("home"))
        self.assertRedirects(self.client.get(reverse("audit_export")), reverse("home"))

        entry = AuditLog.objects.first()
        self.assertRedirects(self.client.get(reverse("audit_detail", args=[encrypt_pk(entry.pk)])), reverse("home"))

        # The admin can
        self.client.post(reverse("logout"))
        self.login_admin()
        self.assertEqual(self.client.get(reverse("audit_list")).status_code, 200)

    def test_the_admin_menu_has_the_link_but_a_customer_does_not(self):
        self.login_admin()
        self.assertContains(self.client.get(reverse("home")), reverse("audit_list"))

        self.client.post(reverse("logout"))
        self.login("customer@example.com", "Cust@1234")
        self.assertNotContains(self.client.get(reverse("home")), reverse("audit_list"))

    # ---------- sign-ins ----------
    def test_login_failed_login_and_logout_are_logged(self):
        self.login("customer@example.com", "Wrong@1234")
        failed = self.entries(action="login_failed").get()
        self.assertEqual(failed.object_repr, "customer@example.com")
        self.assertEqual(failed.user_name, "Visitor")

        self.login("customer@example.com", "Cust@1234")
        login = self.entries(action="login").get()
        self.assertEqual(login.user, self.customer)
        self.assertEqual(login.user_email, "customer@example.com")

        self.client.post(reverse("logout"))
        logout = self.entries(action="logout").get()
        self.assertEqual(logout.user, self.customer)

    def test_the_typed_password_is_never_in_the_log(self):
        self.login("customer@example.com", "Wrong@1234")
        self.login("nobody@example.com", "Secret@9999")

        text = json.dumps(list(AuditLog.objects.values()), default=str)

        self.assertNotIn("Wrong@1234", text)
        self.assertNotIn("Secret@9999", text)

    # ---------- changes to records ----------
    def test_create_update_and_delete_of_a_product_are_logged(self):
        product = Product.objects.create(name="Laptop X", category=self.category, price=Decimal("1000"))

        created = self.entries(action="create", object_type="Product").get()
        self.assertEqual(created.object_repr, "Laptop X")
        self.assertEqual(created.module, "Products")

        product.price = Decimal("900")
        product.save()

        updated = self.entries(action="update", object_type="Product").get()
        self.assertEqual(updated.changes, [{"field": "price", "label": "Price", "old": "1000.00", "new": "900.00"}])
        self.assertIn("Price", updated.summary)

        product.delete()
        self.assertEqual(self.entries(action="delete", object_type="Product").count(), 1)

    def test_a_save_that_changes_nothing_is_not_logged(self):
        product = Product.objects.create(name="Laptop X", category=self.category, price=Decimal("1000"))
        before = AuditLog.objects.count()

        product.save()

        self.assertEqual(AuditLog.objects.count(), before)

    def test_the_rating_update_of_a_product_is_not_logged(self):
        product = Product.objects.create(name="Laptop X", category=self.category, price=Decimal("1000"))
        before = AuditLog.objects.count()

        product.avg_rating = Decimal("4.5")
        product.review_count = 3
        product.save(update_fields=["avg_rating", "review_count", "updated_at"])

        self.assertEqual(AuditLog.objects.count(), before)

    def test_stock_and_sku_changes_are_logged(self):
        product = Product.objects.create(name="Laptop X", category=self.category, price=Decimal("1000"))
        variant = ProductVariant.objects.create(product=product, sku="LAP-1", stock=5)

        variant.stock = 3
        variant.save()

        entry = self.entries(action="update", object_type="Stock / SKU").get()
        self.assertEqual(entry.changes[0]["old"], "5")
        self.assertEqual(entry.changes[0]["new"], "3")

    def test_the_person_who_did_it_is_taken_from_the_request(self):
        product = Product.objects.create(name="Laptop X", category=self.category, price=Decimal("1000"))
        self.login_admin()
        AuditLog.objects.all().delete()

        self.client.post(reverse("toggle_product", args=[encrypt_pk(product.pk)]))

        entry = self.entries(action="update", object_type="Product").get()
        self.assertEqual(entry.user, self.admin)
        self.assertEqual(entry.user_name, "Admin")
        self.assertEqual(entry.user_role, "admin")
        self.assertEqual(entry.changes[0]["new"], "No")
        self.assertTrue(entry.ip_address)

    def test_without_a_request_the_actor_is_system(self):
        Category.objects.create(name="Phones")

        self.assertEqual(self.entries(object_type="Category").get().user_name, "System")

    def test_a_password_change_is_logged_but_the_hash_is_not(self):
        old_hash = self.customer.password
        self.customer.password = make_password("New@12345")
        self.customer.save()

        entry = self.entries(action="update", object_type="User").get()
        self.assertEqual(entry.changes[0]["field"], "password")
        self.assertEqual(entry.changes[0]["new"], "changed")

        text = json.dumps(list(AuditLog.objects.values()), default=str)
        self.assertNotIn(old_hash, text)
        self.assertNotIn(self.customer.password, text)

    # ---------- the entries are fixed ----------
    def test_an_entry_cannot_be_edited(self):
        Category.objects.create(name="Phones")
        entry = AuditLog.objects.first()

        entry.summary = "changed"

        with self.assertRaises(ValueError):
            entry.save()

    def test_the_name_stays_after_the_user_is_deleted(self):
        self.login("customer@example.com", "Cust@1234")
        self.customer.delete()

        entry = self.entries(action="login").get()
        self.assertIsNone(entry.user)
        self.assertEqual(entry.user_name, "Customer")

    # ---------- the pages ----------
    def test_the_list_shows_today_by_default_and_everything_after_clear(self):
        Category.objects.create(name="Phones")
        old = Category.objects.create(name="Old stuff")
        AuditLog.objects.filter(object_repr="Old stuff").update(created_at=timezone.now() - timedelta(days=10))

        self.login_admin()

        response = self.client.get(reverse("audit_list"))
        self.assertEqual(response.context["active_range"], "today")
        # (the category names also appear in the sidebar of every page, so the
        # entries themselves are checked, not the page text)
        today = [e.object_repr for e in response.context["entries"]]
        self.assertIn("Phones", today)
        self.assertNotIn("Old stuff", today)

        response = self.client.get(reverse("audit_list"), {"from": "", "to": ""})
        everything = [e.object_repr for e in response.context["entries"]]
        self.assertIn("Phones", everything)
        self.assertIn("Old stuff", everything)

    def test_filters_by_action_and_module(self):
        Category.objects.create(name="Phones")
        self.login("customer@example.com", "Wrong@1234")
        self.login_admin()

        response = self.client.get(reverse("audit_list"), {"from": "", "to": "", "action": "login_failed"})
        self.assertEqual([e.action for e in response.context["entries"]], ["login_failed"])

        response = self.client.get(reverse("audit_list"), {"from": "", "to": "", "module": "Categories"})
        self.assertEqual({e.module for e in response.context["entries"]}, {"Categories"})

    def test_an_entry_opens_and_a_wrong_id_is_a_404(self):
        Category.objects.create(name="Phones")
        entry = self.entries(object_type="Category").get()
        self.login_admin()

        response = self.client.get(reverse("audit_detail", args=[encrypt_pk(entry.pk)]))
        self.assertContains(response, "Phones")

        self.assertEqual(self.client.get(reverse("audit_detail", args=["not-a-real-id"])).status_code, 404)

    def test_csv_export_is_safe_and_is_logged(self):
        # A name that starts with = would run as a formula in a spreadsheet
        self.admin.name = "=Evil"
        self.admin.save()
        self.login_admin()

        response = self.client.get(reverse("audit_export"), {"from": "", "to": ""})

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])

        text = response.content.decode("utf-8-sig")
        self.assertIn("'=Evil", text)
        self.assertNotIn(",=Evil", text)
        self.assertEqual(self.entries(action="export").count(), 1)


@override_settings(FERNET_KEY=Fernet.generate_key().decode())
class AuditNotificationTests(TestCase):
    """The bell and the pop-ups of the admin."""

    def setUp(self):
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com",
            password=make_password("Admin@1234"), role="admin",
        )
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.category = Category.objects.create(name="Laptops")
        AuditLog.objects.all().delete()

    def login_admin(self):
        self.client.post(reverse("login"), {"email": "admin@example.com", "password": "Admin@1234"})

    def customer_client(self):
        from django.test import Client

        other = Client()
        other.post(reverse("login"), {"email": "customer@example.com", "password": "Cust@1234"})
        return other

    def feed(self, **params):
        return self.client.get(reverse("audit_notifications"), params).json()

    # ---------- who may use it ----------
    def test_only_an_admin_gets_the_feed_and_the_bell(self):
        self.assertEqual(self.client.get(reverse("audit_notifications")).status_code, 302)
        self.assertEqual(self.client.post(reverse("audit_notifications_read")).status_code, 302)

        self.client.post(reverse("login"), {"email": "customer@example.com", "password": "Cust@1234"})
        self.assertEqual(self.client.get(reverse("audit_notifications")).status_code, 302)
        self.assertNotContains(self.client.get(reverse("home")), "audit-bell")
        self.assertNotContains(self.client.get(reverse("home")), "notify.js")

    def test_the_admin_page_has_the_bell_and_the_script(self):
        self.login_admin()

        response = self.client.get(reverse("audit_list"))

        self.assertContains(response, "audit-bell-btn")
        self.assertContains(response, "audit/js/notify.js")

    def test_reading_the_feed_needs_get_and_marking_needs_post(self):
        self.login_admin()

        self.assertEqual(self.client.get(reverse("audit_notifications_read")).status_code, 405)

    # ---------- what is in it ----------
    def test_other_peoples_logins_logouts_failures_and_changes_notify(self):
        self.login_admin()
        self.feed()                                  # the admin has looked: nothing is new yet

        from django.test import Client

        # A wrong password from a visitor who is not logged in
        Client().post(reverse("login"), {"email": "customer@example.com", "password": "Wrong@1234"})

        # Then the customer logs in and out
        customer = self.customer_client()
        customer.post(reverse("logout"))
        Category.objects.create(name="Phones")

        data = self.feed()
        actions = {item["action"] for item in data["items"]}

        self.assertEqual(actions, {"Failed login", "Login", "Logout", "Created"})
        self.assertEqual(data["unread"], len(data["items"]))

    def test_the_admins_own_actions_and_downloads_do_not_notify(self):
        self.login_admin()
        self.feed()

        Category.objects.create(name="Phones")        # made by "System" in a test: counts
        own = AuditLog.objects.filter(user=self.admin)
        self.assertTrue(own.exists())                 # the admin's own login is in the log

        self.client.get(reverse("audit_export"))      # an export is logged too

        data = self.feed()
        titles = [item["action"] for item in data["items"]]

        self.assertNotIn("Exported", titles)
        self.assertNotIn("Login", titles)             # the admin does not hear about themself

    # ---------- unread and mark as read ----------
    def test_unread_count_and_mark_all_as_read(self):
        self.login_admin()
        self.feed()

        Category.objects.create(name="Phones")
        Category.objects.create(name="Tablets")

        self.assertEqual(self.feed()["unread"], 2)
        self.assertTrue(all(item["new"] for item in self.feed()["items"]))

        self.assertEqual(self.client.post(reverse("audit_notifications_read")).json(), {"ok": True})

        data = self.feed()
        self.assertEqual(data["unread"], 0)
        self.assertFalse(any(item["new"] for item in data["items"]))

        Category.objects.create(name="Watches")
        self.assertEqual(self.feed()["unread"], 1)

    def test_a_new_admin_starts_with_nothing_unread(self):
        Category.objects.create(name="Old")
        Category.objects.create(name="Older")

        self.login_admin()

        self.assertEqual(self.feed()["unread"], 0)

    def test_each_admin_has_their_own_marker(self):
        second = User.objects.create(
            name="Second", email="second@example.com",
            password=make_password("Second@1234"), role="admin",
        )
        self.login_admin()
        self.feed()
        Category.objects.create(name="Phones")

        self.client.post(reverse("audit_notifications_read"))
        self.assertEqual(self.feed()["unread"], 0)

        from django.test import Client

        other = Client()
        other.post(reverse("login"), {"email": "second@example.com", "password": "Second@1234"})
        other.get(reverse("audit_notifications"))     # the second admin looks for the first time

        # A new entry is unread for the second admin, whatever the first one has read
        Category.objects.create(name="Tablets")
        self.assertEqual(other.get(reverse("audit_notifications")).json()["unread"], 1)

        # The first admin also hears about the second admin's login, so 2
        self.assertEqual(self.feed()["unread"], 2)

    # ---------- pop-ups ----------
    def test_popups_only_come_with_a_cursor_and_only_for_newer_entries(self):
        self.login_admin()

        first = self.feed()                           # no cursor: no pop-ups
        self.assertEqual(first["fresh"], [])
        cursor = first["newest_id"]

        Category.objects.create(name="Phones")

        data = self.feed(after=cursor)
        self.assertEqual(data["fresh_total"], 1)
        self.assertEqual(data["fresh"][0]["what"], "Category created (Phones)")
        self.assertEqual(self.feed(after=data["newest_id"])["fresh"], [])

    def test_many_new_events_are_counted_but_only_a_few_listed(self):
        self.login_admin()
        cursor = self.feed()["newest_id"]

        for number in range(8):
            Category.objects.create(name=f"Category {number}")

        data = self.feed(after=cursor)

        self.assertEqual(data["fresh_total"], 8)
        self.assertEqual(len(data["fresh"]), 5)
        self.assertEqual(data["fresh"][0]["what"], "Category created (Category 0)")

    def test_a_bad_cursor_is_ignored(self):
        self.login_admin()

        self.assertEqual(self.feed(after="abc")["fresh"], [])
        self.assertEqual(self.feed(after="-1")["fresh"], [])

    def test_the_link_in_a_notice_opens_the_entry(self):
        self.login_admin()
        self.feed()
        Category.objects.create(name="Phones")

        url = self.feed()["items"][0]["url"]

        self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_marker_is_not_part_of_the_audit_trail(self):
        self.login_admin()
        self.feed()
        before = AuditLog.objects.count()

        self.client.post(reverse("audit_notifications_read"))

        self.assertEqual(AuditLog.objects.count(), before)
