"""python manage.py test fastapi_service"""
from django.contrib.auth.hashers import make_password

from accounts.models import User
from cart.models import Cart

from .api_testcase import PASSWORD, ApiTestCase, api_settings, needs_fastapi


@needs_fastapi
@api_settings
class CartApiTests(ApiTestCase):

    def add(self, product, quantity=1):
        return self.client.post("/api/cart/items", json={
            "variant_id": self.variant(product).pk, "quantity": quantity})

    def test_visitor_cart_works_and_a_session_cookie_is_sent(self):
        product = self.product("ROG", price="300")

        response = self.add(product, 2)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("sessionid", response.headers.get("set-cookie", ""))
        self.assertEqual(response.json()["cart_count"], 1)

        cart = self.client.get("/api/cart").json()
        self.assertEqual(len(cart["lines"]), 1)
        self.assertEqual(cart["lines"][0]["quantity"], 2)
        self.assertEqual(cart["summary"]["subtotal"], 600.0)
        self.assertEqual(cart["summary"]["delivery"], 0.0)             # free above 500
        self.assertEqual(self.client.get("/api/cart/count").json()["cart_count"], 1)

    def test_delivery_fee_below_the_limit(self):
        self.add(self.product("Cheap", price="100"))

        summary = self.client.get("/api/cart").json()["summary"]

        self.assertEqual((summary["delivery"], summary["total"]), (40.0, 140.0))
        self.assertEqual(summary["free_delivery_remaining"], 400.0)

    def test_limits_and_checks(self):
        product = self.product("Few", stock=3)
        gone = self.product("Gone", stock=0)

        self.assertEqual(self.add(product, 0).status_code, 400)
        self.assertEqual(self.client.post("/api/cart/items", json={"variant_id": 1, "quantity": "x"}).status_code, 422)
        self.assertEqual(self.add(gone).json()["error"], "Sorry, this product is out of stock.")
        self.assertEqual(self.client.post("/api/cart/items", json={"variant_id": 99999}).status_code, 404)

        again = self.add(product, 5)                 # only 3 in stock
        self.assertEqual(again.json()["message"], "Only 3 available, so your cart now has 3.")
        self.assertEqual(self.add(product).status_code, 400)           # already the most

    def test_change_and_remove(self):
        product = self.product("ROG", stock=4)
        self.add(product)
        line = self.client.get("/api/cart").json()["lines"][0]

        changed = self.client.patch(f"/api/cart/items/{line['id']}", json={"quantity": 9})
        self.assertEqual((changed.json()["quantity"], changed.json()["message"]), (4, "Only 4 available."))

        self.assertEqual(self.client.patch(f"/api/cart/items/{line['id']}", json={"quantity": 0}).status_code, 400)

        removed = self.client.delete(f"/api/cart/items/{line['id']}")
        self.assertEqual((removed.json()["empty"], removed.json()["cart_count"]), (True, 0))
        self.assertEqual(self.client.delete(f"/api/cart/items/{line['id']}").status_code, 404)

    def test_a_cart_row_of_somebody_else_is_404(self):
        product = self.product("ROG")
        self.login(self.customer)
        self.add(product)
        line = self.client.get("/api/cart").json()["lines"][0]

        other = User.objects.create(
            name="Other", email="other@example.com", password=make_password(PASSWORD), role="customer")
        self.login(other)

        self.assertEqual(self.client.delete(f"/api/cart/items/{line['id']}").status_code, 404)
        self.assertEqual(self.client.patch(f"/api/cart/items/{line['id']}", json={"quantity": 2}).status_code, 404)
        self.assertEqual(Cart.objects.get(user=self.customer).items.count(), 1)

    def test_visitor_cart_moves_into_the_users_cart_at_login(self):
        product = self.product("ROG")
        self.add(product, 2)

        login = self.client.post("/api/accounts/login", json={
            "email": "customer@example.com", "password": PASSWORD})
        self.assertEqual(login.status_code, 200, login.text)

        cart = self.client.get("/api/cart").json()
        self.assertEqual(cart["lines"][0]["quantity"], 2)
        self.assertEqual(Cart.objects.filter(user=self.customer).count(), 1)
        self.assertFalse(Cart.objects.filter(user__isnull=True).exists())

    def test_wishlist_flag_on_a_line(self):
        from products.models import Wishlist

        product = self.product("ROG")
        self.login(self.customer)
        self.add(product)
        Wishlist.objects.create(user=self.customer, product=product)

        cart = self.client.get("/api/cart").json()

        self.assertTrue(cart["can_use_wishlist"])
        self.assertTrue(cart["lines"][0]["wishlisted"])

    def test_unavailable_line_is_marked_and_not_counted(self):
        product = self.product("ROG", price="1000")
        self.add(product)
        variant = self.variant(product)
        variant.stock = 0
        variant.save()

        cart = self.client.get("/api/cart").json()

        self.assertFalse(cart["lines"][0]["available"])
        self.assertEqual(cart["lines"][0]["reason"], "Out of stock")
        self.assertTrue(cart["summary"]["has_unavailable"])
        self.assertEqual(cart["summary"]["subtotal"], 0.0)

