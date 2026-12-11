"""Shared helpers for the API tests (not a test file itself)."""
import time
import unittest
from decimal import Decimal

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase, override_settings

from accounts.models import User
from categories.models import Category
from products.models import Product, ProductVariant

try:
    from fastapi.testclient import TestClient
    from .main import app
except ImportError:  # fastapi / httpx / python-multipart not installed
    TestClient = None
    app = None

PASSWORD = "Tr0ub4dor&Z9x!"

needs_fastapi = unittest.skipIf(TestClient is None, "pip install fastapi httpx python-multipart")


def api_settings(cls):
    """Class decorator: a Fernet key for the encrypted ids, online payment off, 30 minute idle logout."""
    return override_settings(
        FERNET_KEY=Fernet.generate_key().decode(),
        SESSION_TIMEOUT_MINUTES=30,
        RAZORPAY_KEY_ID="",
        RAZORPAY_KEY_SECRET="",
        DEMO_GATEWAY=False,
    )(cls)


class ApiTestCase(TransactionTestCase):
    """TransactionTestCase: the API answers from worker threads that must see the data."""

    def setUp(self):
        self.client = TestClient(app)
        self.admin = User.objects.create(
            name="Admin", email="admin@example.com", password=make_password(PASSWORD), role="admin")
        self.customer = User.objects.create(
            name="Customer", email="customer@example.com", password=make_password(PASSWORD), role="customer")
        self.category = Category.objects.create(name="Laptops")

    def product(self, name, category=None, price="1000", stock=5, **extra):
        product = Product.objects.create(
            name=name, category=category or self.category, price=Decimal(price), **extra)
        ProductVariant.objects.create(product=product, stock=stock)
        return product

    def variant(self, product):
        return product.variants.get()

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
