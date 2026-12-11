import io
import shutil
import tempfile
import zipfile
from decimal import Decimal
from cryptography.fernet import Fernet
from PIL import Image
from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from accounts.models import User
from categories.models import Category
from config.utils import encrypt_pk
from .models import (
    Brand, Product, ProductImage, ProductVariant, Review, Wishlist, update_product_rating,
)
from .views import CSV_COLUMNS


# The encrypted IDs in the URLs need a key while testing
@override_settings(FERNET_KEY=Fernet.generate_key().decode())
class ProductTests(TestCase):

    def setUp(self):
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com",
            password=make_password("Admin@1234"), role="admin",
        )
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.category = Category.objects.create(name="Clothing")

    # ---------- helpers ----------
    def login(self, email, password):
        self.client.post(reverse("login"), {"email": email, "password": password})

    def login_admin(self):
        self.login("admin@example.com", "Admin@1234")

    def login_customer(self):
        self.login("customer@example.com", "Cust@1234")

    def make_product(self, name="Shirt", price="1000", discount=None, category=None,
                     brand=None, stock=10, sku=None, **extra):
        product = Product.objects.create(
            name=name,
            category=category or self.category,
            brand=brand,
            price=Decimal(price),
            discount_price=Decimal(discount) if discount else None,
            **extra
        )
        ProductVariant.objects.create(
            product=product, sku=sku or f"SKU-{name}".upper().replace(" ", "-"), stock=stock
        )
        return product

    def names(self, response):
        return [product.name for product in response.context["products"]]

    # ---------- model ----------
    def test_price_and_discount_percent(self):
        product = self.make_product(price="1000", discount="750")

        self.assertEqual(product.selling_price, Decimal("750"))
        self.assertEqual(product.discount_percent, 25)

        no_discount = self.make_product(name="Plain", price="500")

        self.assertEqual(no_discount.selling_price, Decimal("500"))
        self.assertEqual(no_discount.discount_percent, 0)

    def test_database_rejects_discount_not_lower_than_price(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    name="Bad", category=self.category,
                    price=Decimal("100"), discount_price=Decimal("100"),
                )

    def test_slug_is_unique_and_never_a_reserved_word(self):
        first = self.make_product(name="Red Shirt", sku="A1")
        second = self.make_product(name="Red Shirt", category=Category.objects.create(name="Other"), sku="A2")
        reserved = self.make_product(name="Manage", sku="A3")

        self.assertEqual(first.slug, "red-shirt")
        self.assertEqual(second.slug, "red-shirt-2")
        self.assertEqual(reserved.slug, "manage-2")

    def test_variant_label_and_extra_price(self):
        product = self.make_product(price="1000", discount="800")
        variant = ProductVariant.objects.create(
            product=product, size="XL", color="Black", sku="XL-BLACK", extra_price=Decimal("100"), stock=3,
        )

        self.assertEqual(variant.label, "XL / Black")
        self.assertEqual(variant.selling_price, Decimal("900"))
        self.assertEqual(variant.mrp, Decimal("1100"))

    def test_stock_status(self):
        self.assertEqual(self.make_product(name="A", stock=0, sku="S1").stock_status, "out")
        self.assertEqual(self.make_product(name="B", stock=2, sku="S2").stock_status, "low")
        self.assertEqual(self.make_product(name="C", stock=50, sku="S3").stock_status, "in")

    # ---------- shop list: search, filters, sorting, pagination ----------
    def test_list_shows_only_active_products(self):
        self.make_product(name="Visible", sku="V1")
        self.make_product(name="Hidden", sku="H1", is_active=False)

        response = self.client.get(reverse("product_list"))

        self.assertEqual(self.names(response), ["Visible"])

    def test_search_by_name_brand_and_sku(self):
        brand = Brand.objects.create(name="Urban Co")
        self.make_product(name="Denim Jacket", brand=brand, sku="JKT-001")
        self.make_product(name="Cotton Shirt", sku="SHT-777")

        self.assertEqual(self.names(self.client.get(reverse("product_list"), {"q": "denim"})), ["Denim Jacket"])
        self.assertEqual(self.names(self.client.get(reverse("product_list"), {"q": "urban"})), ["Denim Jacket"])
        self.assertEqual(self.names(self.client.get(reverse("product_list"), {"q": "sht-777"})), ["Cotton Shirt"])

    def test_search_by_category_includes_subcategories(self):
        laptops = Category.objects.create(name="Laptops")
        gaming = Category.objects.create(name="Gaming", parent=laptops)
        deep = Category.objects.create(name="RGB", parent=gaming)
        phones = Category.objects.create(name="Phones")

        self.make_product(name="Asus Office", category=laptops, sku="S1")
        self.make_product(name="Asus ROG", category=gaming, sku="S2")
        self.make_product(name="Asus Strix", category=deep, sku="S3")
        self.make_product(name="Pixel", category=phones, sku="S4")

        def search(text):
            return sorted(self.names(self.client.get(reverse("product_list"), {"q": text})))

        # The parent category finds everything below it
        self.assertEqual(search("laptops"), ["Asus Office", "Asus ROG", "Asus Strix"])

        # A subcategory finds its own products and the ones below it
        self.assertEqual(search("gaming"), ["Asus ROG", "Asus Strix"])

        # Singular and plural both work, and capital letters do not matter
        self.assertEqual(search("LAPTOP"), ["Asus Office", "Asus ROG", "Asus Strix"])
        self.assertEqual(search("phone"), ["Pixel"])
        self.assertEqual(search("phones"), ["Pixel"])

        # Every word must match: a category and a product name together
        self.assertEqual(search("laptops strix"), ["Asus Strix"])
        self.assertEqual(search("laptops pixel"), [])

        # Brand and name searches still work
        self.assertEqual(search("asus"), ["Asus Office", "Asus ROG", "Asus Strix"])

    def test_search_does_not_use_inactive_categories(self):
        old = Category.objects.create(name="Laptops", is_active=False)
        self.make_product(name="Hidden Laptop Item", category=old, sku="S5")

        self.assertEqual(self.names(self.client.get(reverse("product_list"), {"q": "laptops"})), [])

    def test_suggestions_find_category_products(self):
        laptops = Category.objects.create(name="Laptops")
        gaming = Category.objects.create(name="Gaming", parent=laptops)
        self.make_product(name="Asus ROG", category=gaming, sku="S6")

        response = self.client.get(reverse("search_suggest"), {"q": "laptops"})

        self.assertEqual([r["name"] for r in response.json()["results"]], ["Asus ROG"])

    def test_category_filter_includes_subcategories(self):
        child = Category.objects.create(name="Shirts", parent=self.category)
        other = Category.objects.create(name="Books")
        self.make_product(name="Blue Shirt", category=child, sku="B1")
        self.make_product(name="Novel", category=other, sku="B2")

        response = self.client.get(reverse("product_list"), {"category": self.category.slug})

        self.assertEqual(self.names(response), ["Blue Shirt"])

    def test_brand_price_rating_stock_and_sale_filters(self):
        nike = Brand.objects.create(name="Nike")
        cheap = self.make_product(name="Cheap", price="500", brand=nike, sku="F1")
        self.make_product(name="Pricey", price="3000", discount="2500", sku="F2")
        self.make_product(name="Empty", price="800", stock=0, sku="F3")

        url = reverse("product_list")

        self.assertEqual(self.names(self.client.get(url, {"brand": "nike"})), ["Cheap"])
        # the price filter uses the price the customer pays (2500 for Pricey)
        self.assertEqual(self.names(self.client.get(url, {"min_price": "2000"})), ["Pricey"])
        self.assertEqual(self.names(self.client.get(url, {"max_price": "600"})), ["Cheap"])
        self.assertEqual(self.names(self.client.get(url, {"on_sale": "1"})), ["Pricey"])
        self.assertNotIn("Empty", self.names(self.client.get(url, {"in_stock": "1"})))

        Review.objects.create(product=cheap, user=self.customer, rating=5)
        update_product_rating(cheap)

        self.assertEqual(self.names(self.client.get(url, {"rating": "4"})), ["Cheap"])

    def test_sorting_by_price(self):
        self.make_product(name="Mid", price="1000", sku="O1")
        self.make_product(name="Low", price="1500", discount="400", sku="O2")
        self.make_product(name="High", price="2000", sku="O3")

        url = reverse("product_list")

        self.assertEqual(self.names(self.client.get(url, {"sort": "price_low"})), ["Low", "Mid", "High"])
        self.assertEqual(self.names(self.client.get(url, {"sort": "price_high"})), ["High", "Mid", "Low"])

    def test_list_shows_10_and_load_more_gives_the_next_10(self):
        for number in range(23):
            self.make_product(name=f"Shirt {number:02d}", sku=f"P{number}")

        url = reverse("product_list")

        first = self.client.get(url, {"q": "shirt"})

        self.assertEqual(len(first.context["products"]), 10)
        self.assertEqual(first.context["total_count"], 23)
        self.assertTrue(first.context["has_more"])
        self.assertEqual(first.context["query_string"], "q=shirt")
        self.assertContains(first, "load-more-btn")

        second = self.client.get(url, {"q": "shirt", "ajax": "1", "offset": "10"})

        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["has_more"])
        self.assertEqual(second.content.decode().count("product-col"), 10)

        third = self.client.get(url, {"q": "shirt", "ajax": "1", "offset": "20"})

        self.assertFalse(third.json()["has_more"])
        self.assertEqual(third.content.decode().count("product-col"), 3)

    def test_no_load_more_button_when_everything_is_shown(self):
        for number in range(10):
            self.make_product(name=f"Shirt {number}", sku=f"P{number}")

        response = self.client.get(reverse("product_list"))

        self.assertFalse(response.context["has_more"])
        self.assertNotContains(response, "load-more-btn")

    # ---------- search autocomplete ----------
    def test_suggest_needs_two_letters(self):
        self.make_product(name="Laptop One", sku="L1")

        response = self.client.get(reverse("search_suggest"), {"q": "l"})

        self.assertEqual(response.json()["results"], [])

    def test_suggest_finds_products_and_puts_names_starting_with_text_first(self):
        self.make_product(name="Gaming Laptop", sku="L1")
        self.make_product(name="Laptop Bag", sku="L2")

        response = self.client.get(reverse("search_suggest"), {"q": "lap"})
        names = [row["name"] for row in response.json()["results"]]

        self.assertEqual(names, ["Laptop Bag", "Gaming Laptop"])
        self.assertTrue(response.json()["results"][0]["url"].startswith("/products/"))

    def test_suggest_hides_inactive_products_and_is_limited_to_six(self):
        hidden = self.make_product(name="Laptop Hidden", sku="H1")
        hidden.is_active = False
        hidden.save()

        for number in range(8):
            self.make_product(name=f"Laptop {number}", sku=f"S{number}")

        results = self.client.get(reverse("search_suggest"), {"q": "laptop"}).json()["results"]

        self.assertEqual(len(results), 6)
        self.assertNotIn("Laptop Hidden", [row["name"] for row in results])

    # ---------- product page ----------
    def test_detail_page_and_recently_viewed(self):
        product = self.make_product(name="Watch", sku="W1")

        response = self.client.get(reverse("product_detail", args=[product.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Watch")
        self.assertEqual(self.client.session["recently_viewed"], [product.pk])

    def test_inactive_product_gives_404(self):
        product = self.make_product(name="Old", sku="O9", is_active=False)

        response = self.client.get(reverse("product_detail", args=[product.slug]))

        self.assertEqual(response.status_code, 404)

    # ---------- short share link ----------
    def test_every_product_gets_its_own_short_code(self):
        from .models import SHORT_CODE_CHARS, SHORT_CODE_LENGTH

        products = [self.make_product(name=f"Item {n}", sku=f"SC-{n}") for n in range(15)]
        codes = [product.short_code for product in products]

        self.assertEqual(len(set(codes)), 15)

        for code in codes:
            self.assertEqual(len(code), SHORT_CODE_LENGTH)
            self.assertTrue(set(code) <= set(SHORT_CODE_CHARS))

    def test_the_short_code_never_changes(self):
        product = self.make_product(name="Old Name", sku="SC-A")
        code = product.short_code

        product.name = "New Name"
        product.save()
        product.refresh_from_db()

        self.assertEqual(product.short_code, code)

        # A save that only touches some fields (the rating update) keeps it too
        product.save(update_fields=["avg_rating", "updated_at"])
        product.refresh_from_db()
        self.assertEqual(product.short_code, code)

    def test_a_product_without_a_code_gets_one_when_saved(self):
        product = self.make_product(sku="SC-B")
        Product.objects.filter(pk=product.pk).update(short_code=None)
        product.refresh_from_db()
        self.assertIsNone(product.short_code)

        product.save(update_fields=["avg_rating", "updated_at"])
        product.refresh_from_db()

        self.assertTrue(product.short_code)

    def test_short_link_goes_to_the_product_page(self):
        product = self.make_product(name="Asus ROG", sku="SC-C")

        response = self.client.get(reverse("product_short", args=[product.short_code]))

        self.assertRedirects(
            response, reverse("product_detail", args=[product.slug]), fetch_redirect_response=False
        )

        # It still works after the product is renamed and its page address changes
        old_code = product.short_code
        Product.objects.filter(pk=product.pk).update(slug="renamed-product")
        response = self.client.get(reverse("product_short", args=[old_code]))
        self.assertEqual(response.url, reverse("product_detail", args=["renamed-product"]))

    def test_short_link_is_a_404_for_unknown_and_hidden_products(self):
        product = self.make_product(sku="SC-D")
        url = reverse("product_short", args=[product.short_code])

        self.assertEqual(self.client.get(reverse("product_short", args=["nope12"])).status_code, 404)

        product.is_active = False
        product.save()
        self.assertEqual(self.client.get(url).status_code, 404)

        product.is_active = True
        product.save()
        self.assertEqual(self.client.get(url).status_code, 302)

        self.category.is_active = False
        self.category.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_share_buttons_use_the_short_link(self):
        product = self.make_product(sku="SC-E")

        response = self.client.get(reverse("product_detail", args=[product.slug]))

        self.assertContains(
            response, f'data-share-path="{reverse("product_short", args=[product.short_code])}"'
        )

    def test_product_page_still_opens_without_a_short_code(self):
        product = self.make_product(sku="SC-F")
        Product.objects.filter(pk=product.pk).update(short_code=None)

        response = self.client.get(reverse("product_detail", args=[product.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-share-path=""')

    # ---------- reviews ----------
    def deliver(self, product, user=None, status="delivered"):
        """An order of this product (the customer's own, delivered unless told otherwise)."""
        from orders.models import Order, OrderItem

        user = user or self.customer
        order = Order.objects.create(
            order_number=f"T-{Order.objects.count() + 1:04d}", user=user, customer_name="C",
            email=user.email, phone="9876543210", address="Street", city="City", state="State",
            pincode="342001", status=status, subtotal=Decimal("1000"), total=Decimal("1000"),
        )
        variant = product.variants.first()
        OrderItem.objects.create(
            order=order, variant=variant, product_name=product.name, sku=variant.sku,
            unit_price=Decimal("1000"), mrp=Decimal("1000"), quantity=1,
        )
        return order

    def test_review_is_final_and_one_per_customer(self):
        product = self.make_product(sku="R1")
        self.deliver(product)
        self.login_customer()
        url = reverse("submit_review", args=[product.slug])

        self.client.post(url, {"rating": "4", "comment": "Good"})
        self.client.post(url, {"rating": "2", "comment": "Changed my mind"})

        product.refresh_from_db()

        self.assertEqual(Review.objects.filter(product=product).count(), 1)
        self.assertEqual(product.review_count, 1)
        # The second submit is refused: the first review stays as it was
        self.assertEqual(product.avg_rating, Decimal("4.00"))
        self.assertEqual(Review.objects.get(product=product).comment, "Good")

    def test_only_a_buyer_of_a_delivered_order_can_review(self):
        product = self.make_product(sku="R9")
        url = reverse("submit_review", args=[product.slug])
        self.login_customer()

        # Never bought it
        self.client.post(url, {"rating": "5"})
        self.assertEqual(Review.objects.count(), 0)

        # Ordered but not delivered, or cancelled
        order = self.deliver(product, status="shipped")
        self.client.post(url, {"rating": "5"})
        self.assertEqual(Review.objects.count(), 0)

        order.status = "cancelled"
        order.save()
        self.client.post(url, {"rating": "5"})
        self.assertEqual(Review.objects.count(), 0)

        # Somebody else's delivered order does not count
        other = User.objects.create(name="O", email="o@example.com", password=make_password("Oo@12345"))
        self.deliver(product, user=other)
        self.client.post(url, {"rating": "5"})
        self.assertEqual(Review.objects.count(), 0)

        # Delivered to this customer
        order.status = "delivered"
        order.save()
        self.client.post(url, {"rating": "5"})
        self.assertEqual(Review.objects.count(), 1)

    def test_review_input_is_checked(self):
        product = self.make_product(sku="R10")
        self.deliver(product)
        self.login_customer()
        url = reverse("submit_review", args=[product.slug])

        for rating in ["", "0", "6", "x", "4.5"]:
            self.client.post(url, {"rating": rating})

        self.client.post(url, {"rating": "4", "comment": "x" * 1001})

        self.assertEqual(Review.objects.count(), 0)

    def test_review_from_my_orders_goes_back_there(self):
        product = self.make_product(sku="R11")
        order = self.deliver(product)
        self.login_customer()
        url = reverse("submit_review", args=[product.slug])

        response = self.client.post(url, {"rating": "5", "back": "orders"})
        self.assertRedirects(response, reverse("my_orders"), fetch_redirect_response=False)

        enc = encrypt_pk(order.pk)
        response = self.client.post(url, {"rating": "4", "back": "order", "order": enc})
        self.assertEqual(response.url, reverse("order_detail", args=[enc]))

        # An odd value never sends the visitor anywhere else
        response = self.client.post(url, {"rating": "4", "back": "order", "order": "a/b"})
        self.assertEqual(response.url, reverse("product_detail", args=[product.slug]))

    def test_review_button_in_my_orders_only_for_delivered(self):
        product = self.make_product(sku="R12")
        order = self.deliver(product, status="shipped")
        self.login_customer()

        response = self.client.get(reverse("my_orders"))
        self.assertNotContains(response, "review-btn")

        order.status = "delivered"
        order.save()

        response = self.client.get(reverse("my_orders"))
        self.assertContains(response, "review-btn")
        self.assertContains(response, 'title="Write a review"')

        Review.objects.create(product=product, user=self.customer, rating=3)

        # Reviewed: no button any more, only a read-only note
        response = self.client.get(reverse("my_orders"))
        self.assertNotContains(response, "review-btn")

        response = self.client.get(reverse("order_detail", args=[encrypt_pk(order.pk)]))
        self.assertNotContains(response, "Edit your review")
        self.assertNotContains(response, "review-btn")
        self.assertContains(response, "You reviewed this")

    def test_product_page_review_form_only_for_buyers(self):
        product = self.make_product(sku="R13")
        self.login_customer()
        page = reverse("product_detail", args=[product.slug])

        response = self.client.get(page)
        self.assertNotContains(response, "Submit review")
        self.assertContains(response, "after your order with it is delivered")

        self.deliver(product)

        self.assertContains(self.client.get(page), "Submit review")

        # After reviewing, the form is gone and the review is shown without edit/delete
        Review.objects.create(product=product, user=self.customer, rating=4, comment="Nice")
        response = self.client.get(page)
        self.assertNotContains(response, "Submit review")
        self.assertNotContains(response, "Update review")
        self.assertNotContains(response, "Delete</button>")
        self.assertContains(response, "Nice")

    def test_guest_cannot_review(self):
        product = self.make_product(sku="R2")
        self.client.post(reverse("guest"), {"email": "guest@example.com"})

        self.client.post(reverse("submit_review", args=[product.slug]), {"rating": "5"})

        self.assertEqual(Review.objects.count(), 0)

    def test_customer_cannot_delete_a_review_not_even_own(self):
        product = self.make_product(sku="R3")
        review = Review.objects.create(product=product, user=self.customer, rating=5)
        update_product_rating(product)

        self.login_customer()
        self.client.post(reverse("delete_review", args=[encrypt_pk(review.pk)]))

        self.assertTrue(Review.objects.filter(pk=review.pk).exists())

    def test_only_admin_can_edit_a_review(self):
        product = self.make_product(sku="R4")
        review = Review.objects.create(product=product, user=self.customer, rating=5, comment="Great")
        update_product_rating(product)
        url = reverse("edit_review", args=[encrypt_pk(review.pk)])

        # The customer who wrote it cannot edit it
        self.login_customer()
        self.client.post(url, {"rating": "1", "comment": "Hacked"})
        review.refresh_from_db()
        self.assertEqual((review.rating, review.comment), (5, "Great"))

        # An admin can, and the average follows
        self.client.get(reverse("logout"))
        self.login_admin()
        self.client.post(url, {"rating": "2", "comment": "Edited"})
        review.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual((review.rating, review.comment), (2, "Edited"))
        self.assertEqual(product.avg_rating, Decimal("2.00"))

    # ---------- wishlist ----------
    def test_wishlist_toggle_and_page(self):
        product = self.make_product(name="Cap", sku="WL1")
        url = reverse("toggle_wishlist", args=[encrypt_pk(product.pk)])

        # not logged in
        self.assertEqual(self.client.post(url).status_code, 403)

        self.login_customer()

        self.assertEqual(self.client.post(url).json(), {"ok": True, "in_wishlist": True})
        self.assertContains(self.client.get(reverse("wishlist_list")), "Cap")

        self.assertEqual(self.client.post(url).json(), {"ok": True, "in_wishlist": False})
        self.assertEqual(Wishlist.objects.count(), 0)

    def wish(self, product, user=None):
        return Wishlist.objects.create(user=user or self.customer, product=product)

    def test_wishlist_rows_show_price_sku_and_add_to_cart(self):
        product = self.make_product(name="Cap", price="1000", discount="750", sku="WL-A")
        self.wish(product)
        self.login_customer()

        response = self.client.get(reverse("wishlist_list"))
        variant = product.variants.get()

        self.assertContains(response, "Cap")
        self.assertContains(response, "SKU WL-A")
        self.assertContains(response, "750")
        self.assertContains(response, f'data-variant="{variant.pk}"')
        self.assertContains(response, f'data-url="{reverse("add_to_cart")}"')
        self.assertContains(response, "wishlist-remove-btn")
        self.assertNotContains(response, "Your wishlist is empty")

    def test_add_to_cart_from_the_wishlist_keeps_the_wishlist(self):
        from cart.models import CartItem

        product = self.make_product(name="Cap", sku="WL-B")
        self.wish(product)
        self.login_customer()

        variant = product.variants.get()
        response = self.client.post(reverse("add_to_cart"), {"variant_id": variant.pk, "quantity": "1"})

        self.assertTrue(response.json()["ok"])
        self.assertEqual(CartItem.objects.count(), 1)
        self.assertEqual(Wishlist.objects.count(), 1)

    def test_wishlist_shows_why_an_item_cannot_be_bought(self):
        sold_out = self.make_product(name="Sold Out Cap", stock=0, sku="WL-C")
        gone = self.make_product(name="Gone Cap", sku="WL-D", category=Category.objects.create(name="Hidden", is_active=False))
        hidden = self.make_product(name="Hidden Cap", sku="WL-E", is_active=False)

        for product in (sold_out, gone, hidden):
            self.wish(product)

        self.login_customer()
        response = self.client.get(reverse("wishlist_list"))

        self.assertContains(response, "Sold Out Cap")
        self.assertContains(response, "Out of stock")
        self.assertContains(response, "Gone Cap")
        self.assertContains(response, "No longer available")

        # A switched-off product is not listed at all, and nothing here can be added to the cart
        self.assertNotContains(response, "Hidden Cap")
        self.assertNotContains(response, "wishlist-add-cart-btn")

    def test_empty_wishlist_and_other_peoples_items(self):
        other = User.objects.create(name="O", email="o@example.com", password=make_password("Oo@12345"))
        self.wish(self.make_product(name="Not Mine", sku="WL-F"), user=other)

        self.login_customer()
        response = self.client.get(reverse("wishlist_list"))

        self.assertContains(response, "Your wishlist is empty")
        self.assertNotContains(response, "Not Mine")

    def test_remove_from_wishlist_only_removes(self):
        product = self.make_product(name="Cap", sku="WL-G")
        keep = self.make_product(name="Keep", sku="WL-H")
        other = User.objects.create(name="O", email="o@example.com", password=make_password("Oo@12345"))
        self.wish(product)
        self.wish(keep)
        self.wish(product, user=other)
        url = reverse("remove_from_wishlist", args=[encrypt_pk(product.pk)])

        self.assertEqual(self.client.post(url).status_code, 403)       # not logged in
        self.login_customer()

        self.assertEqual(self.client.get(url).status_code, 405)         # needs POST
        self.assertEqual(self.client.post(url).json(), {"ok": True, "remaining": 1})

        # Doing it again does not add it back
        self.assertEqual(self.client.post(url).json(), {"ok": True, "remaining": 1})
        self.assertFalse(Wishlist.objects.filter(user=self.customer, product=product).exists())
        self.assertTrue(Wishlist.objects.filter(user=self.customer, product=keep).exists())
        self.assertTrue(Wishlist.objects.filter(user=other, product=product).exists())

        self.assertEqual(self.client.post(reverse("remove_from_wishlist", args=["bad"])).status_code, 400)

    def test_wishlist_loads_ten_rows_and_then_more(self):
        for number in range(12):
            self.wish(self.make_product(name=f"Cap {number}", sku=f"WL-{number:02d}"))

        self.login_customer()

        response = self.client.get(reverse("wishlist_list"))
        self.assertEqual(response.content.decode().count('class="wishlist-line'), 10)
        self.assertContains(response, "load-more-btn")

        more = self.client.get(reverse("wishlist_list"), {"ajax": "1", "offset": "10"}).json()

        self.assertTrue(more["ok"])
        self.assertFalse(more["has_more"])
        self.assertEqual(more["html"].count('class="wishlist-line'), 2)

        # Every product is shown once: the two parts do not overlap and together are all 12
        import re

        first = set(re.findall(r"Cap \d+", response.content.decode()))
        second = set(re.findall(r"Cap \d+", more["html"]))

        self.assertEqual(len(first), 10)
        self.assertEqual(len(second), 2)
        self.assertEqual(first & second, set())

    # ---------- home and category pages ----------
    def test_home_is_only_a_search_box(self):
        self.make_product(name="Star Product", sku="HF1", is_featured=True)

        response = self.client.get(reverse("home"))

        self.assertContains(response, 'name="q"')
        self.assertNotContains(response, "Star Product")

    def test_category_page_lists_its_products(self):
        self.make_product(name="Linen Shirt", sku="CP1")

        response = self.client.get(reverse("category_detail", args=[self.category.slug]))

        self.assertContains(response, "Linen Shirt")

    # ---------- admin pages ----------
    def test_manage_pages_are_for_admin_only(self):
        for name in ("manage_products", "add_product", "low_stock", "bulk_import_products"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response.url)

        self.login_customer()
        self.assertRedirects(self.client.get(reverse("manage_products")), reverse("home"))

        self.client.post(reverse("logout"))
        self.login_admin()
        self.assertEqual(self.client.get(reverse("manage_products")).status_code, 200)

    def product_post(self, **changes):
        data = {
            "name": "Sneaker",
            "category": self.category.pk,
            "brand": "",
            "new_brand": "Nike",
            "short_description": "Light shoe",
            "description": "",
            "price": "1000",
            "discount_price": "800",
            "is_active": "on",
            "sku": "SNK-8",
            "stock": "12",
        }
        data.update(changes)
        return data

    def test_admin_can_add_product_with_one_stock_and_sku(self):
        self.login_admin()

        response = self.client.post(reverse("add_product"), self.product_post())

        self.assertRedirects(response, reverse("manage_products"))

        product = Product.objects.get(name="Sneaker")

        self.assertEqual(product.brand.name, "Nike")
        self.assertEqual(product.variants.count(), 1)
        self.assertEqual(product.variants.get().sku, "SNK-8")
        self.assertEqual(product.total_stock, 12)

    def test_empty_sku_is_created_automatically(self):
        self.login_admin()

        self.client.post(reverse("add_product"), self.product_post(sku=""))

        product = Product.objects.get(name="Sneaker")

        self.assertTrue(product.variants.get().sku.startswith("SKU-"))

    def test_discount_price_must_be_lower_than_price(self):
        self.login_admin()

        response = self.client.post(reverse("add_product"), self.product_post(discount_price="1000"))

        self.assertContains(response, "must be lower than the price")
        self.assertEqual(Product.objects.count(), 0)

    def test_duplicate_sku_is_rejected(self):
        self.make_product(name="Other", sku="SNK-8")
        self.login_admin()

        response = self.client.post(reverse("add_product"), self.product_post())

        self.assertContains(response, "already belongs to another product")
        self.assertFalse(Product.objects.filter(name="Sneaker").exists())

    def test_edit_changes_the_stock_and_keeps_only_one_variant(self):
        product = self.make_product(name="Sneaker", sku="SNK-8")
        ProductVariant.objects.create(product=product, size="9", sku="SNK-9", stock=3)
        keep = product.variants.get(sku="SNK-8")
        self.login_admin()

        response = self.client.post(
            reverse("edit_product", args=[encrypt_pk(product.pk)]),
            self.product_post(sku="SNK-8", stock="20", new_brand=""),
        )

        self.assertRedirects(response, reverse("manage_products"))
        self.assertEqual(product.variants.count(), 1)
        keep.refresh_from_db()
        self.assertEqual(keep.stock, 20)

    # ---------- 3D model ----------
    def glb(self, name="laptop.glb", content=b"glTF" + b"\x00" * 20):
        return SimpleUploadedFile(name, content, content_type="model/gltf-binary")

    def post_with_model(self, uploaded):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.login_admin()

        with override_settings(MEDIA_ROOT=media):
            return self.client.post(
                reverse("add_product"), self.product_post(model_3d=uploaded)
            )

    def test_admin_can_upload_one_3d_model(self):
        response = self.post_with_model(self.glb())

        self.assertRedirects(response, reverse("manage_products"))
        self.assertTrue(Product.objects.get(name="Sneaker").model_3d.name.endswith(".glb"))

    def test_3d_model_must_be_a_real_glb_file(self):
        wrong_type = self.post_with_model(self.glb(name="laptop.obj"))
        self.assertContains(wrong_type, "must be a .glb file")

        fake = self.post_with_model(self.glb(content=b"not a model"))
        self.assertContains(fake, "not a valid .glb file")

        self.assertEqual(Product.objects.count(), 0)

    @override_settings(MAX_MODEL_MB=1)
    def test_3d_model_size_limit(self):
        big = self.glb(content=b"glTF" + b"\x00" * (1024 * 1024))

        response = self.post_with_model(big)

        self.assertContains(response, "larger than 1 MB")
        self.assertEqual(Product.objects.count(), 0)

    # ---------- several pictures together with the 3D model ----------
    def picture(self, name="photo.png", color="red"):
        buffer = io.BytesIO()
        Image.new("RGB", (20, 20), color).save(buffer, "PNG")
        return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")

    def save_with(self, url, **post):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.login_admin()

        with override_settings(MEDIA_ROOT=media):
            return self.client.post(url, post)

    def test_admin_can_add_several_pictures_and_a_model(self):
        response = self.save_with(reverse("add_product"), **self.product_post(
            model_3d=self.glb(),
            images=[self.picture("a.png"), self.picture("b.png"), self.picture("c.png")],
        ))

        self.assertRedirects(response, reverse("manage_products"))

        product = Product.objects.get(name="Sneaker")
        self.assertTrue(product.model_3d.name.endswith(".glb"))
        self.assertEqual(product.images.count(), 3)
        self.assertEqual(product.images.filter(is_primary=True).count(), 1)

    def test_picture_limit_per_product(self):
        pictures = [self.picture("p%d.png" % i) for i in range(9)]

        response = self.save_with(reverse("add_product"), **self.product_post(images=pictures))

        self.assertContains(response, "at most 8 pictures")
        self.assertEqual(Product.objects.count(), 0)

    def test_pictures_must_be_images(self):
        fake = SimpleUploadedFile("x.png", b"not an image", content_type="image/png")

        response = self.save_with(reverse("add_product"), **self.product_post(images=[fake]))

        self.assertContains(response, "x.png")
        self.assertEqual(Product.objects.count(), 0)

    def test_edit_removes_adds_and_changes_the_main_picture(self):
        self.save_with(reverse("add_product"), **self.product_post(
            images=[self.picture("a.png"), self.picture("b.png")],
        ))
        product = Product.objects.get(name="Sneaker")
        first, second = list(product.images.order_by("sort_order", "pk"))

        self.assertTrue(first.is_primary)

        response = self.save_with(
            reverse("edit_product", args=[encrypt_pk(product.pk)]),
            **self.product_post(
                new_brand="",
                brand=product.brand_id,
                sku=product.variants.first().sku,
                primary_image=second.pk,
                remove_images=[first.pk],
                images=[self.picture("c.png")],
            )
        )

        self.assertRedirects(response, reverse("manage_products"))

        images = list(product.images.order_by("sort_order", "pk"))
        self.assertEqual(len(images), 2)
        self.assertFalse(ProductImage.objects.filter(pk=first.pk).exists())
        self.assertEqual([i.is_primary for i in images], [True, False])
        self.assertEqual(images[0].pk, second.pk)

    def test_product_page_shows_thumbnails_for_model_and_pictures(self):
        product = self.make_product(name="Laptop", sku="LAP-1")
        product.model_3d = "products/models/laptop.glb"
        product.save()
        ProductImage.objects.create(product=product, image="products/a.png", is_primary=True)
        ProductImage.objects.create(product=product, image="products/b.png", sort_order=1)

        response = self.client.get(reverse("product_detail", args=[product.slug]))

        self.assertContains(response, 'id="galleryThumbs"')
        self.assertContains(response, 'id="modelThumb"')
        self.assertContains(response, "<model-viewer")

    def test_toggle_and_delete_product(self):
        product = self.make_product(name="Temp", sku="TMP1")
        self.login_admin()

        toggle = self.client.post(reverse("toggle_product", args=[encrypt_pk(product.pk)]))
        self.assertEqual(toggle.json(), {"ok": True, "is_active": False})

        self.client.post(reverse("delete_product", args=[encrypt_pk(product.pk)]))
        self.assertFalse(Product.objects.filter(pk=product.pk).exists())

    def test_category_with_products_cannot_be_deleted(self):
        self.make_product(name="Keeps Category", sku="KC1")
        self.login_admin()

        self.client.post(reverse("delete_category", args=[encrypt_pk(self.category.pk)]))

        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

    def test_low_stock_page(self):
        self.make_product(name="Almost Gone", stock=2, sku="LS1")
        self.make_product(name="Plenty", stock=50, sku="LS2")
        self.login_admin()

        response = self.client.get(reverse("low_stock"))

        self.assertContains(response, "Almost Gone")
        self.assertNotContains(response, "Plenty")

    # ---------- bulk import ----------
    def csv_file(self, rows):
        text = ",".join(CSV_COLUMNS) + "\n" + "\n".join(rows) + "\n"
        return SimpleUploadedFile("products.csv", text.encode(), content_type="text/csv")

    def test_bulk_import_groups_rows_into_variants(self):
        self.login_admin()

        file = self.csv_file([
            f"Polo,{self.category.slug},Urban Co,999,699,Soft,Cotton polo,POLO-M,M,Black,25,0,1,0",
            f"Polo,{self.category.slug},,,,,,POLO-L,L,Black,10,50,,",
        ])

        response = self.client.post(reverse("bulk_import_products"), {"csv_file": file})

        self.assertRedirects(response, reverse("manage_products"))

        product = Product.objects.get(name="Polo")

        self.assertEqual(Product.objects.count(), 1)
        self.assertEqual(product.variants.count(), 2)
        self.assertEqual(product.brand.name, "Urban Co")
        self.assertEqual(product.discount_price, Decimal("699"))

    def test_bulk_import_imports_nothing_when_a_row_is_wrong(self):
        self.login_admin()

        file = self.csv_file([
            f"Good,{self.category.slug},,100,,,,GOOD-1,,,5,0,,",
            "Bad,no-such-category,,100,,,,BAD-1,,,5,0,,",
        ])

        response = self.client.post(reverse("bulk_import_products"), {"csv_file": file})

        self.assertContains(response, "does not exist")
        self.assertEqual(Product.objects.count(), 0)

    # ---------- bulk import: images ----------
    def png_bytes(self, color="red"):
        buffer = io.BytesIO()
        Image.new("RGB", (20, 20), color).save(buffer, "PNG")
        return buffer.getvalue()

    def images_zip(self, names):
        buffer = io.BytesIO()

        with zipfile.ZipFile(buffer, "w") as archive:
            for name in names:
                archive.writestr(name, self.png_bytes())

        return SimpleUploadedFile("images.zip", buffer.getvalue(), content_type="application/zip")

    def test_bulk_import_adds_images_from_zip(self):
        self.login_admin()

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)

        with override_settings(MEDIA_ROOT=media):
            file = self.csv_file([
                f"Polo,{self.category.slug},,999,,,,POLO-M,M,,5,0,,,polo-1.jpg|POLO-2.png",
                f"Polo,{self.category.slug},,,,,,POLO-L,L,,5,0,,,",
            ])

            response = self.client.post(reverse("bulk_import_products"), {
                "csv_file": file,
                "images_zip": self.images_zip(["photos/polo-1.jpg", "polo-2.png", "__MACOSX/x.jpg"]),
            })

        self.assertRedirects(response, reverse("manage_products"))

        product = Product.objects.get(name="Polo")
        images = list(product.images.all())

        self.assertEqual(len(images), 2)
        self.assertTrue(images[0].is_primary)
        self.assertFalse(images[1].is_primary)

    def test_bulk_import_stops_when_an_image_is_missing(self):
        self.login_admin()

        file = self.csv_file([
            f"Polo,{self.category.slug},,999,,,,POLO-M,,,5,0,,,missing.jpg",
        ])

        response = self.client.post(reverse("bulk_import_products"), {
            "csv_file": file,
            "images_zip": self.images_zip(["other.jpg"]),
        })

        self.assertContains(response, "was not uploaded")
        self.assertEqual(Product.objects.count(), 0)

    def test_bulk_import_rejects_a_fake_image(self):
        self.login_admin()

        file = self.csv_file([
            f"Polo,{self.category.slug},,999,,,,POLO-M,,,5,0,,,fake.jpg",
        ])

        buffer = io.BytesIO()

        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("fake.jpg", b"this is not a picture")

        response = self.client.post(reverse("bulk_import_products"), {
            "csv_file": file,
            "images_zip": SimpleUploadedFile("images.zip", buffer.getvalue()),
        })

        self.assertContains(response, "fake.jpg")
        self.assertEqual(Product.objects.count(), 0)

    def test_bulk_import_rejects_a_bad_zip(self):
        self.login_admin()

        file = self.csv_file([f"Polo,{self.category.slug},,999,,,,POLO-M,,,5,0,,,"])

        response = self.client.post(reverse("bulk_import_products"), {
            "csv_file": file,
            "images_zip": SimpleUploadedFile("images.zip", b"not a zip"),
        })

        self.assertContains(response, "not a valid ZIP")
        self.assertEqual(Product.objects.count(), 0)
