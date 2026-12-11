import tempfile
import time
from pathlib import Path

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.test import TestCase, override_settings
from openpyxl import load_workbook

from accounts.models import User
from audit.models import AuditLog
from categories.models import Category
from products.models import Product, ProductVariant

from .excel_export import export_catalog, file_name
from .session_cleanup import clean_sessions


@override_settings(SESSION_TIMEOUT_MINUTES=30)
class IdleLogoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(name="Ann", email="ann@example.com", password="x", role="customer")

    def _login(self, minutes_ago, **extra):
        session = self.client.session
        session["user_id"] = self.user.id
        session["role"] = "customer"
        session["is_guest"] = False
        session["last_activity"] = time.time() - minutes_ago * 60
        session.update(extra)
        session.save()

    def test_active_user_stays_logged_in_and_is_stamped(self):
        self._login(5)
        self.client.get("/")
        self.assertEqual(self.client.session.get("user_id"), self.user.id)

    def test_idle_user_is_logged_out_and_audited(self):
        self._login(31)
        self.client.get("/")
        self.assertNotIn("user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(
            action="logout", summary__icontains="inactivity", user_email="ann@example.com").exists())

    def test_admin_magic_session_is_never_idle_logged_out(self):
        self._login(60 * 24, no_idle_timeout=True)
        self.client.get("/")
        self.assertEqual(self.client.session.get("user_id"), self.user.id)

    def test_switched_off_with_zero(self):
        with override_settings(SESSION_TIMEOUT_MINUTES=0):
            self._login(500)
            self.client.get("/")
            self.assertEqual(self.client.session.get("user_id"), self.user.id)

    def test_bell_polling_does_not_count_as_activity(self):
        self._login(29)
        old = self.client.session["last_activity"]
        self.client.get("/audit/notifications/")
        self.assertEqual(self.client.session["last_activity"], old)


@override_settings(SESSION_TIMEOUT_MINUTES=30)
class CleanupJobTests(TestCase):
    def _session(self, minutes_ago, **extra):
        store = SessionStore()
        store["user_id"] = extra.pop("user_id", 1)
        store["last_activity"] = time.time() - minutes_ago * 60
        store.update(extra)
        store.create()
        return store.session_key

    def test_idle_session_removed_active_kept_exempt_kept(self):
        idle = self._session(45)
        active = self._session(2)
        magic = self._session(45 * 60, no_idle_timeout=True)

        removed = clean_sessions()

        self.assertEqual(removed, 1)
        self.assertFalse(Session.objects.filter(pk=idle).exists())
        self.assertTrue(Session.objects.filter(pk=active).exists())
        self.assertTrue(Session.objects.filter(pk=magic).exists())

    def test_account_is_not_deleted(self):
        user = User.objects.create(name="Bob", email="bob@example.com", password="x")
        self._session(45, user_id=user.id)
        clean_sessions()
        self.assertTrue(User.objects.filter(pk=user.pk).exists())


class ExcelExportTests(TestCase):
    def test_file_name_is_year_first_with_am_pm(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        when = datetime(2026, 11, 11, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.assertEqual(file_name(when), "2026-11-11_02-00_PM.xlsx")

    def test_export_has_tree_and_products(self):
        master = Category.objects.create(name="Electronics")
        sub = Category.objects.create(name="Laptops", parent=master)
        product = Product.objects.create(name="Asus Rog", category=sub, price=1000)
        ProductVariant.objects.create(product=product, stock=3)

        with tempfile.TemporaryDirectory() as folder, override_settings(EXCEL_EXPORT_DIR=folder):
            path = export_catalog()
            self.assertTrue(Path(path).exists())
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

            wb = load_workbook(path)
            self.assertEqual(wb.sheetnames, ["Summary", "Catalog", "Categories", "Products"])

            names = [row[0].value for row in wb["Catalog"].iter_rows(min_row=2)]
            self.assertEqual(names, ["Electronics", "Laptops", "Asus Rog"])

            row = [c.value for c in wb["Products"][2]]
            self.assertEqual(row[1:5], ["Asus Rog", "Laptops", "Electronics", "Electronics > Laptops"])

            catalog_rows = [[c.value for c in r][:3] for r in wb["Catalog"].iter_rows(min_row=2)]
            self.assertEqual(catalog_rows[2], ["Asus Rog", "Laptops", "Product"])
