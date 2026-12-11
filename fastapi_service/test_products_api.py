"""
Tests of the products API.   python manage.py test fastapi_service

They use TransactionTestCase because the API answers from worker threads that
need to see the data (a plain TestCase keeps its data inside one thread only).
Needs:  pip install fastapi httpx python-multipart
"""
import time
import unittest
from decimal import Decimal
from unittest import mock

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase, override_settings

from accounts.models import User
from audit.models import AuditLog
from categories.models import Category
from config.utils import encrypt_pk
from products.models import Brand, Product, ProductVariant, Review, Wishlist

try:
    from fastapi.testclient import TestClient
    from .main import app
except ImportError:  # fastapi / httpx / python-multipart not installed
    TestClient = None
    app = None


@unittest.skipIf(TestClient is None, "pip install fastapi httpx python-multipart")
@override_settings(FERNET_KEY=Fernet.generate_key().decode(), SESSION_TIMEOUT_MINUTES=30)
class ProductApiTests(TransactionTestCase):

    def setUp(self):
        self.client = TestClient(app)
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com", password=make_password("x"), role="admin")
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com", password=make_password("x"), role="customer")
        self.category = Category.objects.create(name="Laptops")
        self.other = Category.objects.create(name="Shoes")

    # ---------- helpers ----------
    def product(self, name, category=None, price="1000", stock=5, **extra):
        product = Product.objects.create(
            name=name, category=category or self.category, price=Decimal(price), **extra)
        ProductVariant.objects.create(product=product, stock=stock)
        return product

    def login(self, user, minutes_ago=0, is_guest=False):
        session = SessionStore()
        session["user_id"] = user.id
        session["role"] = user.role
        session["is_guest"] = is_guest
        session["last_activity"] = time.time() - minutes_ago * 60
        session.create()
        self.client.cookies.set(settings.SESSION_COOKIE_NAME, session.session_key)
        return session.session_key

    def logout(self):
        self.client.cookies.clear()

    # =====================================================
    # Public
    # =====================================================

    def test_list_with_offset_and_limit(self):
        for number in range(3):
            self.product(f"Item {number}")

        first = self.client.get("/api/products", params={"limit": 2}).json()
        self.assertEqual((first["total"], len(first["results"]), first["has_more"]), (3, 2, True))

        second = self.client.get("/api/products", params={"limit": 2, "offset": 2}).json()
        self.assertEqual((len(second["results"]), second["has_more"]), (1, False))

    def test_card_has_the_fields_the_website_shows(self):
        brand = Brand.objects.create(name="Asus")
        product = self.product("ROG", price="1000", stock=50, brand=brand, discount_price=Decimal("800"))

        card = self.client.get("/api/products").json()["results"][0]

        self.assertEqual(card["name"], "ROG")
        self.assertEqual(card["brand"], "Asus")
        self.assertEqual(card["selling_price"], 800.0)
        self.assertEqual(card["discount_percent"], 20)
        self.assertEqual(card["stock_status"], "in")
        self.assertEqual(card["page_url"], f"/products/{product.slug}/")
        self.assertTrue(card["short_url"].startswith("/p/"))

    def test_search_by_category_name_like_the_website(self):
        self.product("Zeta X", self.category)
        self.product("Runner", self.other)

        names = [p["name"] for p in self.client.get("/api/products", params={"q": "laptops"}).json()["results"]]

        self.assertEqual(names, ["Zeta X"])

    def test_filters_and_sort(self):
        self.product("Cheap", price="100", stock=0)
        self.product("Mid", price="500")
        self.product("Dear", price="900")

        response = self.client.get("/api/products", params={"min_price": "200", "sort": "price_high"}).json()
        self.assertEqual([p["name"] for p in response["results"]], ["Dear", "Mid"])

        response = self.client.get("/api/products", params={"in_stock": "true", "sort": "price_low"}).json()
        self.assertEqual([p["name"] for p in response["results"]], ["Mid", "Dear"])

    def test_category_filter_includes_sub_categories(self):
        gaming = Category.objects.create(name="Gaming", parent=self.category)
        self.product("Rig", gaming)
        self.product("Boot", self.other)

        response = self.client.get("/api/products", params={"category": self.category.slug}).json()

        self.assertEqual([p["name"] for p in response["results"]], ["Rig"])

    def test_inactive_product_and_inactive_category_are_hidden(self):
        self.product("Hidden", is_active=False)
        off = Category.objects.create(name="Off", is_active=False)
        self.product("Also hidden", off)
        shown = self.product("Shown")

        names = [p["name"] for p in self.client.get("/api/products").json()["results"]]

        self.assertEqual(names, ["Shown"])
        self.assertEqual(self.client.get("/api/products/hidden").status_code, 404)
        self.assertEqual(self.client.get(f"/api/products/{shown.slug}").status_code, 200)

    def test_filter_options(self):
        brand = Brand.objects.create(name="Asus")
        self.product("A", brand=brand)

        data = self.client.get("/api/products/search/filters").json()

        self.assertEqual({c["name"] for c in data["categories"]}, {"Laptops", "Shoes"})
        self.assertEqual([b["name"] for b in data["brands"]], ["Asus"])
        self.assertIn("price_low", [s["value"] for s in data["sort_options"]])

    def test_suggest(self):
        self.product("Asus ROG")

        self.assertEqual(self.client.get("/api/products/search/suggest", params={"q": "a"}).json()["results"], [])

        results = self.client.get("/api/products/search/suggest", params={"q": "asu"}).json()["results"]
        self.assertEqual([r["name"] for r in results], ["Asus ROG"])

    def test_detail_and_short_code(self):
        product = self.product("ROG", description="Fast laptop")

        data = self.client.get(f"/api/products/{product.slug}").json()["product"]

        self.assertEqual(data["description"], "Fast laptop")
        self.assertEqual(data["max_quantity"], 5)
        self.assertEqual([b["name"] for b in data["breadcrumbs"]], ["Laptops"])
        self.assertEqual(len(data["rating_rows"]), 5)
        self.assertFalse(data["can_review"])

        by_code = self.client.get(f"/api/products/short/{product.short_code}").json()["product"]
        self.assertEqual(by_code["slug"], product.slug)
        self.assertEqual(self.client.get("/api/products/short/nope").status_code, 404)

    def test_detail_remembers_recently_viewed_for_a_logged_in_user(self):
        product = self.product("ROG")
        key = self.login(self.customer)

        self.client.get(f"/api/products/{product.slug}")

        self.assertEqual(SessionStore(session_key=key)["recently_viewed"], [product.pk])

    # =====================================================
    # Login and safety
    # =====================================================

    def test_wishlist_needs_login(self):
        response = self.client.get("/api/products/wishlist")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"ok": False, "error": "Please login."})

    def test_idle_session_counts_as_logged_out(self):
        self.login(self.customer, minutes_ago=45)

        self.assertEqual(self.client.get("/api/products/wishlist").status_code, 401)
        self.assertTrue(AuditLog.objects.filter(summary__icontains="inactivity").exists())

    def test_wishlist_toggle_list_and_remove(self):
        product = self.product("ROG")
        enc = encrypt_pk(product.pk)
        self.login(self.customer)

        self.assertEqual(self.client.post(f"/api/products/wishlist/{enc}/toggle").json()["in_wishlist"], True)

        data = self.client.get("/api/products/wishlist").json()
        self.assertEqual(data["total"], 1)
        self.assertTrue(data["results"][0]["available"])
        self.assertTrue(data["results"][0]["product"]["in_wishlist"])

        card = self.client.get("/api/products").json()["results"][0]
        self.assertTrue(card["in_wishlist"])

        self.assertEqual(self.client.delete(f"/api/products/wishlist/{enc}").json()["remaining"], 0)
        # removing again is harmless and never adds
        self.assertEqual(self.client.delete(f"/api/products/wishlist/{enc}").json()["remaining"], 0)
        self.assertFalse(Wishlist.objects.exists())

    def test_wishlist_bad_id(self):
        self.login(self.customer)

        self.assertEqual(self.client.post("/api/products/wishlist/garbage/toggle").status_code, 400)

    def test_a_foreign_origin_cannot_change_data(self):
        product = self.product("ROG")
        self.login(self.customer)
        url = f"/api/products/wishlist/{encrypt_pk(product.pk)}/toggle"

        blocked = self.client.post(url, headers={"Origin": "http://evil.example"})
        allowed = self.client.post(url, headers={"Origin": "http://localhost:8000"})

        self.assertEqual(blocked.status_code, 403)
        self.assertFalse(blocked.json()["ok"])
        self.assertEqual(allowed.status_code, 200)

    # =====================================================
    # Reviews
    # =====================================================

    def test_review_rules(self):
        product = self.product("ROG")
        url = f"/api/products/{product.slug}/reviews"
        body = {"rating": 5, "comment": "Great"}

        # guest cannot review
        guest = User.objects.create(name="G", email="g@example.com", password="x", is_guest=True)
        self.login(guest, is_guest=True)
        self.assertEqual(self.client.post(url, json=body).status_code, 403)

        # a customer who did not buy it cannot review
        self.login(self.customer)
        self.assertEqual(self.client.post(url, json=body).status_code, 403)

        with mock.patch("fastapi_service.products.services.has_bought", return_value=True):
            self.assertEqual(self.client.post(url, json={"rating": 9}).status_code, 400)
            self.assertEqual(self.client.post(url, json={"rating": 3, "comment": "x" * 1001}).status_code, 400)

            created = self.client.post(url, json=body)
            self.assertEqual(created.status_code, 201)
            self.assertEqual(created.json()["rating"], 5.0)
            self.assertEqual(created.json()["review_count"], 1)

            # one review per customer, final
            self.assertEqual(self.client.post(url, json=body).status_code, 409)

        data = self.client.get(f"/api/products/{product.slug}").json()["product"]
        self.assertEqual(data["my_review"]["comment"], "Great")
        self.assertTrue(data["reviews"][0]["mine"])

    def test_only_an_admin_can_edit_or_delete_a_review(self):
        product = self.product("ROG")
        review = Review.objects.create(product=product, user=self.customer, rating=5, comment="ok")
        url = f"/api/products/review/{encrypt_pk(review.pk)}"

        self.login(self.customer)
        self.assertEqual(self.client.patch(url, json={"rating": 1}).status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)

        self.login(self.admin)
        edited = self.client.patch(url, json={"rating": 2, "comment": "meh"})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()["rating"], 2.0)

        deleted = self.client.delete(url)
        self.assertEqual(deleted.json()["review_count"], 0)
        self.assertFalse(Review.objects.exists())

    # =====================================================
    # Admin
    # =====================================================

    def test_admin_endpoints_are_admin_only(self):
        self.assertEqual(self.client.get("/api/products/manage").status_code, 401)

        self.login(self.customer)
        self.assertEqual(self.client.get("/api/products/manage").status_code, 403)
        self.assertEqual(self.client.get("/api/products/manage/low-stock").status_code, 403)
        self.assertEqual(self.client.post("/api/products/manage", data={"name": "x"}).status_code, 403)

    def test_admin_adds_a_product_and_it_is_logged(self):
        self.login(self.admin)

        response = self.client.post("/api/products/manage", data={
            "name": "New Laptop", "category": str(self.category.pk),
            "price": "1500", "stock": "7", "sku": "nl-1",
        })

        self.assertEqual(response.status_code, 201, response.text)
        product = Product.objects.get(name="New Laptop")
        self.assertTrue(product.is_active)                       # on by default, like the form
        self.assertEqual(product.variants.get().stock, 7)
        self.assertEqual(product.variants.get().sku, "NL-1")
        self.assertEqual(response.json()["product"]["sku"], "NL-1")
        self.assertTrue(AuditLog.objects.filter(action="create", user_email="admin@example.com").exists())

    def test_admin_add_uses_the_same_checks_as_the_admin_page(self):
        self.login(self.admin)

        bad_price = self.client.post("/api/products/manage", data={
            "name": "X", "category": str(self.category.pk), "price": "0"})
        no_category = self.client.post("/api/products/manage", data={"name": "X", "price": "10"})
        discount = self.client.post("/api/products/manage", data={
            "name": "X", "category": str(self.category.pk), "price": "10", "discount_price": "20"})

        self.assertEqual(bad_price.json()["error"], "Price must be a number greater than 0.")
        self.assertEqual(no_category.json()["error"], "Please select a category.")
        self.assertEqual(discount.json()["error"], "Discount price must be lower than the price.")
        self.assertEqual(Product.objects.count(), 0)

    def test_admin_changes_only_the_sent_fields(self):
        product = self.product("Keep Me", price="1000", discount_price=Decimal("900"))
        enc = encrypt_pk(product.pk)
        self.login(self.admin)

        response = self.client.put(f"/api/products/manage/{enc}", data={"price": "1200"})

        self.assertEqual(response.status_code, 200, response.text)
        product.refresh_from_db()
        self.assertEqual((product.name, product.price, product.is_active), ("Keep Me", Decimal("1200.00"), True))
        self.assertEqual(product.discount_price, Decimal("900.00"))

        self.client.put(f"/api/products/manage/{enc}", data={"remove_discount": "true", "stock": "2"})
        product.refresh_from_db()
        self.assertIsNone(product.discount_price)
        self.assertEqual(product.variants.get().stock, 2)

    def test_admin_toggle_list_low_stock_and_delete(self):
        product = self.product("Low One", stock=1)
        enc = encrypt_pk(product.pk)
        self.login(self.admin)

        low = self.client.get("/api/products/manage/low-stock").json()
        self.assertEqual([row["name"] for row in low["results"]], ["Low One"])

        self.assertEqual(self.client.post(f"/api/products/manage/{enc}/toggle").json()["is_active"], False)
        self.assertEqual(self.client.get("/api/products").json()["total"], 0)      # hidden from customers

        listing = self.client.get("/api/products/manage").json()                    # but the admin still sees it
        self.assertEqual([row["name"] for row in listing["results"]], ["Low One"])
        self.assertFalse(listing["results"][0]["is_active"])

        self.assertEqual(self.client.delete(f"/api/products/manage/{enc}").status_code, 200)
        self.assertFalse(Product.objects.exists())
        self.assertEqual(self.client.delete(f"/api/products/manage/{enc}").status_code, 404)

    def test_bad_ids_are_a_clean_400(self):
        self.login(self.admin)

        self.assertEqual(self.client.delete("/api/products/manage/garbage").status_code, 400)
        self.assertEqual(self.client.patch("/api/products/review/garbage", json={"rating": 3}).status_code, 400)

    def test_health(self):
        self.assertTrue(self.client.get("/api/health").json()["ok"])
