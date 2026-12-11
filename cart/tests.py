from datetime import timedelta
from decimal import Decimal
from io import StringIO
from cryptography.fernet import Fernet
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from accounts.models import User
from categories.models import Category
from config.utils import encrypt_pk
from products.models import Product, ProductVariant, Wishlist
from .models import Cart, CartItem
from .utils import build_cart


# The encrypted IDs in the URLs need a key while testing
@override_settings(FERNET_KEY=Fernet.generate_key().decode())
class CartTests(TestCase):

    def setUp(self):
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )
        self.category = Category.objects.create(name="Clothing")

    # ---------- helpers ----------
    def make_variant(self, name="Shirt", price="1000", discount=None, stock=10):
        product = Product.objects.create(
            name=name,
            category=self.category,
            price=Decimal(price),
            discount_price=Decimal(discount) if discount else None,
        )
        return ProductVariant.objects.create(
            product=product, sku=f"SKU-{name}".upper().replace(" ", "-"), stock=stock
        )

    def add(self, variant, quantity=1):
        return self.client.post(reverse("add_to_cart"), {
            "variant_id": variant.pk, "quantity": quantity,
        })

    def login_customer(self):
        self.client.post(reverse("login"), {
            "email": "customer@example.com", "password": "Cust@1234",
        })

    def visitor_cart(self):
        return Cart.objects.get(pk=self.client.session["cart_id"])

    # ---------- adding ----------
    def test_visitor_can_add_to_cart(self):
        variant = self.make_variant()

        response = self.add(variant, 2)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["cart_count"], 1)   # 2 pieces of one item = 1

        cart = self.visitor_cart()

        self.assertIsNone(cart.user)
        self.assertEqual(cart.items.get().quantity, 2)

    def test_add_answer_has_the_items_subtotal_for_the_view_cart_bar(self):
        shirt = self.make_variant("Shirt", price="1000", discount="800")
        self.make_variant("Jeans", price="500")

        self.add(shirt, 2)                                   # 2 x 800
        response = self.add(self.make_variant("Cap", price="99"))   # + 1 x 99

        self.assertEqual(response.json()["cart_count"], 2)
        self.assertEqual(response.json()["subtotal"], 1699.0)

    def test_cart_count_is_in_every_page(self):
        variant = self.make_variant()
        self.add(variant, 3)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.context["cart_count"], 1)

    def test_adding_same_variant_twice_adds_quantity(self):
        variant = self.make_variant()

        self.add(variant, 1)
        self.add(variant, 2)

        self.assertEqual(CartItem.objects.count(), 1)
        self.assertEqual(CartItem.objects.get().quantity, 3)

    def test_quantity_is_limited_by_stock(self):
        variant = self.make_variant(stock=3)

        response = self.add(variant, 5)

        self.assertTrue(response.json()["ok"])
        self.assertEqual(CartItem.objects.get().quantity, 3)

        # Already at the limit
        response = self.add(variant, 1)

        self.assertFalse(response.json()["ok"])
        self.assertEqual(CartItem.objects.get().quantity, 3)

    def test_quantity_is_limited_to_ten_per_item(self):
        variant = self.make_variant(stock=50)

        self.add(variant, 25)

        self.assertEqual(CartItem.objects.get().quantity, 10)

    def test_out_of_stock_and_inactive_are_refused(self):
        sold_out = self.make_variant(name="Sold Out", stock=0)
        hidden = self.make_variant(name="Hidden")
        hidden.product.is_active = False
        hidden.product.save()

        self.assertFalse(self.add(sold_out).json()["ok"])
        self.assertEqual(self.add(hidden).status_code, 404)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_bad_input_is_refused(self):
        variant = self.make_variant()

        self.assertEqual(self.client.post(reverse("add_to_cart"), {"variant_id": "abc"}).status_code, 400)
        self.assertEqual(self.add(variant, 0).status_code, 400)
        self.assertEqual(self.client.get(reverse("add_to_cart")).status_code, 405)

    # ---------- update and remove ----------
    def test_update_and_remove(self):
        variant = self.make_variant(stock=5)
        self.add(variant, 1)

        item = CartItem.objects.get()
        update_url = reverse("update_cart_item", args=[encrypt_pk(item.pk)])

        response = self.client.post(update_url, {"quantity": 4})

        self.assertEqual(response.json()["quantity"], 4)
        self.assertEqual(response.json()["cart_count"], 1)

        # Above the stock
        response = self.client.post(update_url, {"quantity": 9})

        self.assertEqual(response.json()["quantity"], 5)

        # Zero is not allowed
        self.assertEqual(self.client.post(update_url, {"quantity": 0}).status_code, 400)

        response = self.client.post(reverse("remove_cart_item", args=[encrypt_pk(item.pk)]))

        self.assertTrue(response.json()["ok"])
        self.assertEqual(CartItem.objects.count(), 0)

    def test_typed_quantity_is_checked(self):
        variant = self.make_variant(stock=5)
        self.add(variant, 1)

        item = CartItem.objects.get()
        url = reverse("update_cart_item", args=[encrypt_pk(item.pk)])

        # Things that are not a whole number of 1 or more
        for bad in ["", " ", "0", "-2", "2.5", "abc", "1e3", "٣", "²", "1234567", "5; DROP"]:
            response = self.client.post(url, {"quantity": bad})
            self.assertEqual(response.status_code, 400, bad)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 1)

        # A typed number is kept, and a number above the stock is lowered
        self.assertEqual(self.client.post(url, {"quantity": " 3 "}).json()["quantity"], 3)
        response = self.client.post(url, {"quantity": "999999"})
        self.assertEqual(response.json()["quantity"], 5)
        self.assertIn("Only 5", response.json()["message"])

    def test_typed_quantity_is_limited_to_ten(self):
        variant = self.make_variant(stock=50)
        self.add(variant, 1)

        item = CartItem.objects.get()
        url = reverse("update_cart_item", args=[encrypt_pk(item.pk)])

        self.assertEqual(self.client.post(url, {"quantity": "30"}).json()["quantity"], 10)

    def test_quantity_of_an_inactive_item_cannot_be_changed(self):
        variant = self.make_variant(stock=5)
        self.add(variant, 1)

        item = CartItem.objects.get()
        url = reverse("update_cart_item", args=[encrypt_pk(item.pk)])

        variant.product.is_active = False
        variant.product.save()

        self.assertEqual(self.client.post(url, {"quantity": "2"}).status_code, 400)

    def test_cart_page_has_an_editable_quantity_box(self):
        variant = self.make_variant(stock=5)
        self.add(variant, 2)

        response = self.client.get(reverse("cart_view"))

        self.assertContains(response, 'class="form-control text-center px-0 cart-qty-input"')
        self.assertNotContains(response, "cart-qty-input\" value=\"2\" readonly")

    def test_add_to_cart_refuses_odd_quantities(self):
        variant = self.make_variant(stock=5)

        for bad in ["0", "-1", "1.5", "x", "²", "1234567"]:
            self.assertEqual(self.add(variant, bad).status_code, 400, bad)

        self.assertEqual(CartItem.objects.count(), 0)

    def test_cannot_touch_another_visitors_item(self):
        variant = self.make_variant()
        self.add(variant, 1)
        item = CartItem.objects.get()

        other = self.client_class()

        response = other.post(
            reverse("update_cart_item", args=[encrypt_pk(item.pk)]), {"quantity": 5}
        )
        self.assertEqual(response.status_code, 404)

        response = other.post(reverse("remove_cart_item", args=[encrypt_pk(item.pk)]))
        self.assertEqual(response.status_code, 404)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 1)

    # ---------- totals ----------
    def test_totals_with_free_delivery(self):
        # MRP 1000, selling price 800, two of them
        variant = self.make_variant(price="1000", discount="800")
        self.add(variant, 2)

        data = build_cart(self.visitor_cart())

        self.assertEqual(data["subtotal"], Decimal("1600"))
        self.assertEqual(data["savings"], Decimal("400"))
        self.assertEqual(data["delivery"], Decimal("0"))
        self.assertEqual(data["total"], Decimal("1600"))

    def test_delivery_fee_below_the_free_limit(self):
        variant = self.make_variant(price="300")
        self.add(variant, 1)

        data = build_cart(self.visitor_cart())

        self.assertEqual(data["delivery"], Decimal("40"))
        self.assertEqual(data["total"], Decimal("340"))
        self.assertEqual(data["free_delivery_remaining"], Decimal("200"))

    def test_unavailable_item_is_not_counted(self):
        good = self.make_variant(name="Good", price="600")
        gone = self.make_variant(name="Gone", price="700")
        self.add(good)
        self.add(gone)

        gone.stock = 0
        gone.save()

        data = build_cart(self.visitor_cart())

        self.assertEqual(data["subtotal"], Decimal("600"))
        self.assertEqual(data["count"], 1)
        self.assertTrue(data["has_unavailable"])

    def test_quantity_is_lowered_when_stock_goes_down(self):
        variant = self.make_variant(stock=8)
        self.add(variant, 6)

        variant.stock = 2
        variant.save()

        data = build_cart(self.visitor_cart())

        self.assertEqual(data["count"], 2)
        self.assertEqual(len(data["adjusted"]), 1)

    def test_cart_page_opens(self):
        self.assertEqual(self.client.get(reverse("cart_view")).status_code, 200)

        self.add(self.make_variant())

        response = self.client.get(reverse("cart_view"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Shirt")

    # ---------- merge on login ----------
    def test_visitor_cart_is_merged_on_login(self):
        shared = self.make_variant(name="Shared", stock=10)
        only_visitor = self.make_variant(name="Only Visitor")
        only_user = self.make_variant(name="Only User")

        user_cart = Cart.objects.create(user=self.customer)
        CartItem.objects.create(cart=user_cart, variant=shared, quantity=1)
        CartItem.objects.create(cart=user_cart, variant=only_user, quantity=1)

        self.add(shared, 2)
        self.add(only_visitor, 3)
        visitor_cart_id = self.client.session["cart_id"]

        self.login_customer()

        self.assertNotIn("cart_id", self.client.session)
        self.assertFalse(Cart.objects.filter(pk=visitor_cart_id).exists())

        rows = {row.variant_id: row.quantity for row in user_cart.items.all()}

        # The higher quantity is kept, not added together
        self.assertEqual(rows[shared.pk], 2)
        self.assertEqual(rows[only_visitor.pk], 3)
        self.assertEqual(rows[only_user.pk], 1)

    def test_merge_is_limited_by_stock(self):
        variant = self.make_variant(stock=2)
        self.add(variant, 2)

        self.login_customer()

        self.assertEqual(Cart.objects.get(user=self.customer).items.get().quantity, 2)

    def test_registered_user_cart_is_kept_after_logout(self):
        variant = self.make_variant()
        self.login_customer()
        self.add(variant, 2)

        self.client.post(reverse("logout"))

        self.assertEqual(Cart.objects.get(user=self.customer).items.get().quantity, 2)
        self.assertEqual(self.client.get(reverse("home")).context["cart_count"], 0)

        self.login_customer()

        self.assertEqual(self.client.get(reverse("home")).context["cart_count"], 1)

    def test_guest_cart_is_merged_when_guest_logs_in_as_user(self):
        variant = self.make_variant()

        self.client.post(reverse("guest"), {"email": "guest@example.com"})
        self.add(variant, 2)

        self.login_customer()

        self.assertEqual(Cart.objects.get(user=self.customer).items.get().quantity, 2)
        self.assertFalse(Cart.objects.filter(user__email="guest@example.com").exists())

    # ---------- checkout ----------
    def test_checkout_with_empty_cart_goes_to_cart(self):
        self.assertRedirects(self.client.get(reverse("checkout")), reverse("cart_view"))
        self.assertRedirects(self.client.get(reverse("checkout_options")), reverse("cart_view"))

    def test_visitor_is_asked_to_choose_at_checkout(self):
        self.add(self.make_variant())

        self.assertRedirects(self.client.get(reverse("checkout")), reverse("checkout_options"))

        response = self.client.get(reverse("checkout_options"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("login"))
        self.assertContains(response, reverse("register"))
        self.assertContains(response, reverse("guest"))

    def test_logged_in_user_reaches_checkout(self):
        self.login_customer()
        self.add(self.make_variant())

        self.assertEqual(self.client.get(reverse("checkout")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("checkout_options")), reverse("checkout"))

    def test_checkout_with_unavailable_item_goes_back_to_cart(self):
        variant = self.make_variant()
        self.login_customer()
        self.add(variant)

        variant.stock = 0
        variant.save()

        self.assertRedirects(self.client.get(reverse("checkout")), reverse("cart_view"))

    def test_login_goes_to_checkout(self):
        self.add(self.make_variant())

        response = self.client.post(reverse("login"), {
            "email": "customer@example.com",
            "password": "Cust@1234",
            "next": reverse("checkout"),
        })

        self.assertRedirects(response, reverse("checkout"))

    def test_guest_continues_to_checkout_with_the_cart(self):
        self.add(self.make_variant(), 2)

        response = self.client.post(reverse("guest"), {
            "email": "guest@example.com",
            "next": reverse("checkout"),
        })

        self.assertRedirects(response, reverse("checkout"))

        guest = User.objects.get(email="guest@example.com")

        self.assertTrue(guest.is_guest)
        self.assertEqual(Cart.objects.get(user=guest).items.get().quantity, 2)

    def test_register_goes_to_checkout_with_the_cart(self):
        self.add(self.make_variant(), 1)

        response = self.client.post(reverse("register"), {
            "name": "Maya Rao",
            "email": "maya@example.com",
            "password": "Strong@1234",
            "confirm_password": "Strong@1234",
            "next": reverse("checkout"),
        })

        self.assertRedirects(response, reverse("checkout"))
        self.assertEqual(
            Cart.objects.get(user__email="maya@example.com").items.count(), 1
        )

    def test_unsafe_next_is_ignored(self):
        response = self.client.post(reverse("guest"), {
            "email": "guest@example.com",
            "next": "https://evil.com",
        })

        self.assertRedirects(response, reverse("home"))

    # ---------- wishlist ----------
    def test_wishlist_heart_does_not_touch_the_cart(self):
        variant = self.make_variant()
        self.login_customer()
        self.add(variant, 2)
        url = reverse("toggle_wishlist", args=[encrypt_pk(variant.product.pk)])

        response = self.client.post(url)

        self.assertEqual(response.json(), {"ok": True, "in_wishlist": True})
        self.assertTrue(Wishlist.objects.filter(user=self.customer, product=variant.product).exists())

        # The item is still in the cart, with the same quantity
        self.assertEqual(CartItem.objects.get().quantity, 2)

        # A second click takes it out of the wishlist, and the cart is still the same
        self.assertEqual(self.client.post(url).json()["in_wishlist"], False)
        self.assertFalse(Wishlist.objects.exists())
        self.assertEqual(CartItem.objects.get().quantity, 2)

    def test_cart_page_heart_shows_if_the_product_is_in_the_wishlist(self):
        variant = self.make_variant()
        self.login_customer()
        self.add(variant)

        response = self.client.get(reverse("cart_view"))
        self.assertContains(response, "cart-wishlist-btn")
        self.assertContains(response, "fa-heart-o")
        self.assertNotContains(response, "text-danger\"></i>")

        Wishlist.objects.create(user=self.customer, product=variant.product)

        response = self.client.get(reverse("cart_view"))
        self.assertContains(response, 'aria-pressed="true"')
        self.assertContains(response, "fa fa-heart text-danger")

    def test_guest_has_no_heart_on_the_cart_page(self):
        variant = self.make_variant()
        self.client.post(reverse("guest"), {"email": "guest@example.com"})
        self.add(variant)

        self.assertNotContains(self.client.get(reverse("cart_view")), "cart-wishlist-btn")

    def test_the_old_move_to_wishlist_address_is_gone(self):
        from django.urls import NoReverseMatch

        with self.assertRaises(NoReverseMatch):
            reverse("move_to_wishlist", args=["x"])

    # ---------- product pages ----------
    def test_quick_add_variant(self):
        single = self.make_variant(name="Single")

        self.assertEqual(single.product.quick_add_variant, single)

        single.stock = 0
        single.save()

        self.assertIsNone(single.product.quick_add_variant)

        # Two variants: the customer must choose
        multi = self.make_variant(name="Multi")
        ProductVariant.objects.create(product=multi.product, sku="MULTI-2", size="L", stock=5)

        self.assertIsNone(multi.product.quick_add_variant)

    def test_product_card_has_add_to_cart_button(self):
        variant = self.make_variant(name="Quick Shirt")

        response = self.client.get(reverse("product_list"))

        self.assertContains(response, 'class="btn btn-primary btn-sm w-100 mt-2 add-to-cart-btn"')
        self.assertContains(response, f'data-variant="{variant.pk}"')

    # ---------- clean up ----------
    def test_cleanup_carts_command(self):
        old = Cart.objects.create()
        recent = Cart.objects.create()
        owned = Cart.objects.create(user=self.customer)

        Cart.objects.filter(pk__in=[old.pk, owned.pk]).update(
            updated_at=timezone.now() - timedelta(days=40)
        )

        call_command("cleanup_carts", stdout=StringIO())

        self.assertFalse(Cart.objects.filter(pk=old.pk).exists())
        self.assertTrue(Cart.objects.filter(pk=recent.pk).exists())
        # A registered user's cart is never deleted
        self.assertTrue(Cart.objects.filter(pk=owned.pk).exists())
