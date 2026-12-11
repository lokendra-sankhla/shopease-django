from cryptography.fernet import Fernet
from django.contrib.auth.hashers import make_password
from django.test import TestCase, override_settings
from django.urls import reverse
from accounts.models import User
from config.utils import encrypt_pk
from .models import Category


# The encrypted IDs in the URLs need a key while testing
@override_settings(FERNET_KEY=Fernet.generate_key().decode())
class CategoryTests(TestCase):

    def setUp(self):
        User.objects.create(
            name="Admin", email="admin@example.com",
            password=make_password("Admin@1234"), role="admin",
        )
        User.objects.create(
            name="Customer", email="customer@example.com",
            password=make_password("Cust@1234"), role="customer",
        )

    def login(self, email, password):
        self.client.post(reverse("login"), {"email": email, "password": password})

    def login_admin(self):
        self.login("admin@example.com", "Admin@1234")

    # ---------- Model ----------
    def test_slug_is_created_and_unique(self):
        a = Category.objects.create(name="Parent A")
        b = Category.objects.create(name="Parent B")
        c1 = Category.objects.create(name="Cases", parent=a)
        c2 = Category.objects.create(name="Cases", parent=b)

        self.assertEqual(c1.slug, "cases")
        self.assertEqual(c2.slug, "cases-2")

    # ---------- Public pages ----------
    def test_public_list_shows_only_active_categories(self):
        Category.objects.create(name="Visible Cat")
        Category.objects.create(name="Secret Cat", is_active=False)

        response = self.client.get(reverse("category_list"))

        self.assertContains(response, "Visible Cat")
        self.assertNotContains(response, "Secret Cat")

    def test_subcategory_is_hidden_when_parent_is_inactive(self):
        parent = Category.objects.create(name="Hidden Parent", is_active=False)
        child = Category.objects.create(name="Child", parent=parent)

        response = self.client.get(reverse("category_detail", args=[child.slug]))

        self.assertEqual(response.status_code, 404)

    # ---------- Admin only ----------
    def test_manage_page_is_for_admin_only(self):
        url = reverse("manage_categories")

        # Not logged in -> login page
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

        # Customer -> sent home
        self.login("customer@example.com", "Cust@1234")
        self.assertRedirects(self.client.get(url), reverse("home"))

        # Admin -> allowed
        self.client.post(reverse("logout"))
        self.login_admin()
        self.assertEqual(self.client.get(url).status_code, 200)

    # ---------- Add / edit ----------
    def test_admin_can_add_category(self):
        self.login_admin()

        response = self.client.post(reverse("add_category"), {
            "name": "Shoes",
            "description": "",
            "is_active": "on",
        })

        self.assertRedirects(response, reverse("manage_categories"))
        self.assertTrue(Category.objects.filter(name="Shoes").exists())

    def test_duplicate_name_under_same_parent_is_rejected(self):
        Category.objects.create(name="Books")
        self.login_admin()

        response = self.client.post(reverse("add_category"), {"name": "books"})

        self.assertContains(response, "already exists")
        self.assertEqual(Category.objects.count(), 1)

    def test_category_cannot_be_moved_under_its_own_child(self):
        parent = Category.objects.create(name="Electronics")
        child = Category.objects.create(name="Mobiles", parent=parent)
        self.login_admin()

        response = self.client.post(
            reverse("edit_category", args=[encrypt_pk(parent.pk)]),
            {"name": "Electronics", "parent": child.pk},
        )

        self.assertContains(response, "own subcategory")
        parent.refresh_from_db()
        self.assertIsNone(parent.parent)

    # ---------- Toggle / delete ----------
    def test_toggle_switches_status(self):
        category = Category.objects.create(name="Toys")
        self.login_admin()

        response = self.client.post(
            reverse("toggle_category", args=[encrypt_pk(category.pk)])
        )

        self.assertEqual(response.json(), {"ok": True, "is_active": False})
        category.refresh_from_db()
        self.assertFalse(category.is_active)

    def test_cannot_delete_category_with_subcategories(self):
        parent = Category.objects.create(name="Home")
        Category.objects.create(name="Kitchen", parent=parent)
        self.login_admin()

        self.client.post(reverse("delete_category", args=[encrypt_pk(parent.pk)]))

        self.assertTrue(Category.objects.filter(pk=parent.pk).exists())

    def test_admin_can_delete_empty_category(self):
        category = Category.objects.create(name="Games")
        self.login_admin()

        self.client.post(reverse("delete_category", args=[encrypt_pk(category.pk)]))

        self.assertFalse(Category.objects.filter(pk=category.pk).exists())


class SidebarProductCountTests(TestCase):
    """The category list in the sidebar shows how many products each category has."""

    def make(self, name, category, **extra):
        from decimal import Decimal
        from products.models import Product

        return Product.objects.create(name=name, category=category, price=Decimal("100"), **extra)

    def test_counts_include_subcategories_and_skip_hidden_products(self):
        from categories.context_processors import category_menu
        from django.test import RequestFactory

        laptops = Category.objects.create(name="Laptops")
        gaming = Category.objects.create(name="Gaming", parent=laptops)
        phones = Category.objects.create(name="Phones")

        self.make("L1", laptops)
        self.make("G1", gaming)
        self.make("G2", gaming)
        self.make("Hidden", gaming, is_active=False)
        self.make("P1", phones)

        request = RequestFactory().get("/")
        request.resolver_match = None

        tree = {node["name"]: node for node in category_menu(request)["category_menu"]}

        self.assertEqual(tree["Laptops"]["product_count"], 3)
        self.assertEqual(tree["Laptops"]["children"][0]["product_count"], 2)
        self.assertEqual(tree["Phones"]["product_count"], 1)

    def test_an_inactive_category_does_not_count(self):
        from categories.context_processors import category_menu
        from django.test import RequestFactory

        phones = Category.objects.create(name="Phones")
        old = Category.objects.create(name="Old", is_active=False)
        self.make("P1", phones)
        self.make("O1", old)

        request = RequestFactory().get("/")
        request.resolver_match = None
        tree = category_menu(request)["category_menu"]

        self.assertEqual([(n["name"], n["product_count"]) for n in tree], [("Phones", 1)])
