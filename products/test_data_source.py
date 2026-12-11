"""
Tests of the DATA_SOURCE switch (db / api) on the product and category pages.
The API is faked: api_get is replaced, so these tests need no running uvicorn.

    python manage.py test products.test_data_source
"""
from decimal import Decimal
from unittest import mock

from cryptography.fernet import Fernet
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse

from categories.models import Category
from config.data_source import ApiUnavailable
from config.utils import encrypt_pk

from .models import Product, ProductVariant


def fake_card(name="Api Laptop", slug="api-laptop", **extra):
    card = {
        "id": "ENCRYPTED", "slug": slug, "short_code": None, "name": name, "brand": "ASUS",
        "category": "Laptops", "category_slug": "laptops", "price": 50000.0,
        "selling_price": 45000.0, "discount_percent": 10, "rating": 4.0, "review_count": 1,
        "image": "/media/products/a.jpg", "is_3d": False, "stock": 7, "stock_status": "in",
        "quick_add_variant_id": 11, "is_featured": False, "in_wishlist": False,
        "page_url": f"/products/{slug}/", "short_url": None,
    }
    card.update(extra)

    return card


def fake_api(card):
    """api_get replacement: answers by address."""
    def answer(request, path, params=None):
        if path == "/api/products":
            return {"ok": True, "total": 1, "offset": 0, "limit": 10, "has_more": False, "results": [card]}

        if path == "/api/products/search/filters":
            return {
                "ok": True,
                "categories": [
                    {"id": 1, "name": "Electronics", "slug": "electronics", "parent_id": None},
                    {"id": 2, "name": "Laptops", "slug": "laptops", "parent_id": 1},
                ],
                "brands": [{"id": 1, "name": "ASUS", "slug": "asus"}],
                "sort_options": [{"value": "newest", "label": "Newest first"}],
            }

        if path == "/api/categories":
            return {"ok": True, "results": [{
                "id": 1, "name": "Electronics", "slug": "electronics", "description": "Gadgets",
                "image": "", "children": [
                    {"id": 2, "name": "Laptops", "slug": "laptops", "description": "", "image": "", "children": []},
                ],
            }]}

        if path.startswith("/api/categories/c/"):
            return {
                "ok": True,
                "category": {"id": 2, "name": "Laptops", "slug": "laptops", "description": "", "image": ""},
                "breadcrumbs": [
                    {"id": 1, "name": "Electronics", "slug": "electronics"},
                    {"id": 2, "name": "Laptops", "slug": "laptops"},
                ],
                "subcategories": [], "product_count": 1, "offset": 0, "limit": 10,
                "has_more": False, "products": [card],
            }

        raise Http404("Not found")

    return answer


@override_settings(FERNET_KEY=Fernet.generate_key().decode(), DATA_SOURCE="db")
class DataSourceTests(TestCase):

    def setUp(self):
        self.category = Category.objects.create(name="Laptops")
        self.product = Product.objects.create(name="Db Laptop", category=self.category, price=Decimal("1000"))
        ProductVariant.objects.create(product=self.product, sku="DB-1", stock=5)

    def patch_api(self, **kwargs):
        return mock.patch("products.api_views.api_get", **kwargs)

    # ---------- the switch ----------
    def test_db_is_the_default(self):
        response = self.client.get(reverse("product_list"))

        self.assertEqual(response["X-Data-Source"], "db")
        self.assertContains(response, "Db Laptop")

    @override_settings(DATA_SOURCE="api")
    def test_env_setting_api(self):
        with self.patch_api(side_effect=fake_api(fake_card())):
            response = self.client.get(reverse("product_list"))

        self.assertEqual(response["X-Data-Source"], "api")
        self.assertContains(response, "Api Laptop")
        self.assertNotContains(response, "Db Laptop")

    @override_settings(DATA_SOURCE="api")
    def test_query_string_overrides_env(self):
        response = self.client.get(reverse("product_list") + "?source=db")

        self.assertEqual(response["X-Data-Source"], "db")
        self.assertContains(response, "Db Laptop")

    def test_query_string_api(self):
        with self.patch_api(side_effect=fake_api(fake_card())):
            response = self.client.get(reverse("product_list") + "?source=api")

        self.assertEqual(response["X-Data-Source"], "api")

    # ---------- the list in API mode ----------
    def test_list_card_and_filters_render(self):
        with self.patch_api(side_effect=fake_api(fake_card())):
            response = self.client.get(reverse("product_list") + "?source=api")

        self.assertContains(response, "₹45,000")          # selling price, Indian grouping
        self.assertContains(response, "10% OFF")
        self.assertContains(response, 'data-variant="11"')   # the cart icon
        self.assertContains(response, "Electronics &gt; Laptops")  # category path in the filter box
        self.assertContains(response, "1 product found")

    def test_list_sends_the_filters_to_the_api(self):
        with self.patch_api(side_effect=fake_api(fake_card())) as fake:
            self.client.get(
                reverse("product_list") + "?source=api&q=lap&brand=asus&in_stock=1&sort=price_low&min_price=100"
            )

        params = fake.call_args_list[0].args[2]

        self.assertEqual(params["q"], "lap")
        self.assertEqual(params["brand"], ["asus"])
        self.assertEqual(params["in_stock"], "true")
        self.assertEqual(params["sort"], "price_low")
        self.assertEqual(params["min_price"], "100")
        self.assertNotIn("source", params)

    def test_load_more_in_api_mode(self):
        with self.patch_api(side_effect=fake_api(fake_card())) as fake:
            response = self.client.get(reverse("product_list") + "?source=api&ajax=1&offset=10")

        self.assertEqual(response["X-Data-Source"], "api")
        self.assertIn("Api Laptop", response.json()["html"])
        self.assertEqual(fake.call_args_list[0].args[2]["offset"], 10)
        self.assertEqual(fake.call_count, 1)             # no filter box call for "Load more"

    # ---------- the product page in API mode ----------
    def test_detail_in_api_mode(self):
        detail = fake_card(
            id=encrypt_pk(self.product.pk), name="Api Laptop", model_3d="", images=[
                {"id": 1, "url": "/media/products/a.jpg", "is_primary": True},
            ], variant_id=11, sku="API-1", max_quantity=7, cart_max_quantity=10, low_stock_limit=5,
            breadcrumbs=[{"id": 1, "name": "Electronics", "slug": "electronics"},
                         {"id": 2, "name": "Laptops", "slug": "laptops"}],
            reviews=[{"id": "RID", "user": "Asha", "rating": 4, "comment": "Nice one",
                      "created_at": "2026-11-05T06:19:00+05:30", "mine": False}],
            rating_rows=[{"stars": n, "count": 0, "percent": 0} for n in range(5, 0, -1)],
            my_review=None, can_review=False, related=[], short_description="", description="A laptop",
        )

        def answer(request, path, params=None):
            return {"ok": True, "product": detail}

        with self.patch_api(side_effect=answer):
            response = self.client.get(reverse("product_detail", args=["api-laptop"]) + "?source=api")

        self.assertEqual(response["X-Data-Source"], "api")
        self.assertContains(response, "SKU: API-1")
        self.assertContains(response, 'data-variant="11"')
        self.assertContains(response, "Nice one")
        self.assertEqual(self.client.session["recently_viewed"], [self.product.pk])

    def test_api_404_is_a_404(self):
        with self.patch_api(side_effect=Http404("Not found")):
            response = self.client.get(reverse("product_detail", args=["nothing"]) + "?source=api")

        self.assertEqual(response.status_code, 404)

    # ---------- the API is down ----------
    def test_falls_back_to_the_database_with_a_notice(self):
        with self.patch_api(side_effect=ApiUnavailable("down")):
            response = self.client.get(reverse("product_list") + "?source=api")

        self.assertEqual(response["X-Data-Source"], "db")
        self.assertContains(response, "Db Laptop")
        self.assertContains(response, "loaded from the database")

    def test_load_more_fallback_has_no_notice(self):
        with self.patch_api(side_effect=ApiUnavailable("down")):
            response = self.client.get(reverse("product_list") + "?source=api&ajax=1")

        self.assertEqual(response["X-Data-Source"], "db")
        self.assertNotIn("loaded from the database", response.json()["html"])

    # ---------- categories ----------
    def test_category_pages_in_api_mode(self):
        with self.patch_api(side_effect=fake_api(fake_card())), \
                mock.patch("categories.api_views.api_get", side_effect=fake_api(fake_card())):
            listing = self.client.get(reverse("category_list") + "?source=api")
            detail = self.client.get(reverse("category_detail", args=["laptops"]) + "?source=api")

        self.assertEqual(listing["X-Data-Source"], "api")
        self.assertContains(listing, "Electronics")
        self.assertContains(listing, "Laptops")           # a sub category badge

        self.assertEqual(detail["X-Data-Source"], "api")
        self.assertContains(detail, "Api Laptop")
        self.assertNotContains(detail, "View all 1 product")   # not a top level category
