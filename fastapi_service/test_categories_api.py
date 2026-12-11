"""python manage.py test fastapi_service"""
from decimal import Decimal

from categories.models import Category
from config.utils import encrypt_pk
from products.models import Product

from .api_testcase import ApiTestCase, api_settings, needs_fastapi


@needs_fastapi
@api_settings
class CategoriesApiTests(ApiTestCase):

    def test_tree_is_nested_and_hides_inactive(self):
        gaming = Category.objects.create(name="Gaming", parent=self.category)
        Category.objects.create(name="Old", parent=self.category, is_active=False)
        off = Category.objects.create(name="Off", is_active=False)
        Category.objects.create(name="Under off", parent=off)

        tree = self.client.get("/api/categories").json()["results"]

        self.assertEqual([c["name"] for c in tree], ["Laptops"])
        self.assertEqual([c["name"] for c in tree[0]["children"]], ["Gaming"])
        self.assertEqual(tree[0]["children"][0]["id"], gaming.pk)

    def test_detail_has_products_of_sub_categories_breadcrumbs_and_paging(self):
        gaming = Category.objects.create(name="Gaming", parent=self.category)
        self.product("Rig", gaming)
        self.product("Plain", self.category)
        self.product("Boots", Category.objects.create(name="Shoes"))

        data = self.client.get(f"/api/categories/c/{gaming.slug}").json()
        self.assertEqual([b["name"] for b in data["breadcrumbs"]], ["Laptops", "Gaming"])
        self.assertEqual([p["name"] for p in data["products"]], ["Rig"])

        top = self.client.get(f"/api/categories/c/{self.category.slug}", params={"limit": 1}).json()
        self.assertEqual((top["product_count"], len(top["products"]), top["has_more"]), (2, 1, True))
        self.assertEqual([s["name"] for s in top["subcategories"]], ["Gaming"])

    def test_inactive_category_or_inactive_parent_is_404(self):
        child = Category.objects.create(name="Child", parent=self.category)
        self.category.is_active = False
        self.category.save()

        self.assertEqual(self.client.get(f"/api/categories/c/{child.slug}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/categories/c/{self.category.slug}").status_code, 404)

    def test_admin_only(self):
        self.assertEqual(self.client.get("/api/categories/manage").status_code, 401)
        self.login(self.customer)
        self.assertEqual(self.client.get("/api/categories/manage").status_code, 403)
        self.assertEqual(self.client.post("/api/categories/manage", data={"name": "X"}).status_code, 403)

    def test_admin_add_change_toggle_delete(self):
        self.login(self.admin)

        added = self.client.post("/api/categories/manage", data={
            "name": "Phones", "description": "All phones", "parent": str(self.category.pk)})
        self.assertEqual(added.status_code, 201, added.text)
        row = added.json()["category"]
        self.assertEqual((row["name"], row["parent"], row["is_active"]), ("Phones", "Laptops", True))
        key = row["key"]

        changed = self.client.put(f"/api/categories/manage/{key}", data={"name": "Mobiles"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["category"]["parent"], "Laptops")      # not sent = unchanged
        self.assertEqual(changed.json()["category"]["description"], "All phones")

        top = self.client.put(f"/api/categories/manage/{key}", data={"no_parent": "true"})
        self.assertIsNone(top.json()["category"]["parent_id"])

        self.assertEqual(self.client.post(f"/api/categories/manage/{key}/toggle").json()["is_active"], False)
        self.assertEqual(self.client.delete(f"/api/categories/manage/{key}").status_code, 200)
        self.assertFalse(Category.objects.filter(name="Mobiles").exists())

    def test_admin_checks_are_the_admin_pages_checks(self):
        gaming = Category.objects.create(name="Gaming", parent=self.category)
        self.login(self.admin)

        self.assertEqual(self.client.post("/api/categories/manage", data={}).json()["error"],
                         "Category name is required.")
        self.assertEqual(self.client.post("/api/categories/manage", data={"name": "laptops"}).json()["error"],
                         "A category with this name already exists at this level.")

        own = self.client.put(f"/api/categories/manage/{encrypt_pk(self.category.pk)}",
                              data={"parent": str(gaming.pk)})
        self.assertEqual(own.json()["error"], "A category cannot be placed under its own subcategory.")

    def test_delete_is_refused_with_children_or_products(self):
        child = Category.objects.create(name="Child", parent=self.category)
        self.product("Item", child)
        self.login(self.admin)

        with_children = self.client.delete(f"/api/categories/manage/{encrypt_pk(self.category.pk)}")
        with_products = self.client.delete(f"/api/categories/manage/{encrypt_pk(child.pk)}")

        self.assertEqual((with_children.status_code, with_products.status_code), (409, 409))
        self.assertEqual(Category.objects.count(), 2)
        self.assertEqual(self.client.delete("/api/categories/manage/garbage").status_code, 400)
