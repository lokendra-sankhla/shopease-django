from django.contrib.auth.hashers import check_password, make_password
from django.test import TestCase
from django.urls import reverse
from decimal import Decimal
from orders.models import Order
from .models import User


class AccountTests(TestCase):

    def setUp(self):
        self.user = User.objects.create(
            name="Test User",
            email="user@example.com",
            password=make_password("Strong@1234"),
        )

    # ---------- Login ----------
    def test_login_works_with_correct_password(self):
        response = self.client.post(reverse("login"), {
            "email": "USER@example.com",
            "password": "Strong@1234",
        })

        self.assertRedirects(response, reverse("home"))
        self.assertEqual(self.client.session["user_id"], self.user.id)

    def test_login_fails_with_wrong_password(self):
        response = self.client.post(reverse("login"), {
            "email": "user@example.com",
            "password": "Wrong@1234",
        })

        self.assertContains(response, "Invalid email or password.")
        self.assertNotIn("user_id", self.client.session)

    def test_inactive_user_cannot_login(self):
        self.user.is_active = False
        self.user.save()

        response = self.client.post(reverse("login"), {
            "email": "user@example.com",
            "password": "Strong@1234",
        })

        self.assertContains(response, "inactive")
        self.assertNotIn("user_id", self.client.session)

    # ---------- Register ----------
    def test_register_creates_user_and_logs_in(self):
        response = self.client.post(reverse("register"), {
            "name": "New Person",
            "email": "new@example.com",
            "password": "Shop@12345",
            "confirm_password": "Shop@12345",
        })

        self.assertRedirects(response, reverse("home"))

        user = User.objects.get(email="new@example.com")
        self.assertTrue(check_password("Shop@12345", user.password))
        self.assertFalse(user.is_guest)
        self.assertEqual(self.client.session["user_id"], user.id)

    def test_register_rejects_weak_password(self):
        response = self.client.post(reverse("register"), {
            "name": "New Person",
            "email": "new@example.com",
            "password": "weakpass",
            "confirm_password": "weakpass",
        })

        self.assertContains(response, "Password must be at least 8 characters")
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_register_rejects_existing_email(self):
        response = self.client.post(reverse("register"), {
            "name": "Someone",
            "email": "user@example.com",
            "password": "Shop@12345",
            "confirm_password": "Shop@12345",
        })

        self.assertContains(response, "already exists")

    # ---------- Guest ----------
    def test_guest_needs_only_an_email(self):
        response = self.client.post(reverse("guest"), {"email": "guest@example.com"})

        self.assertRedirects(response, reverse("home"))

        guest = User.objects.get(email="guest@example.com")
        self.assertTrue(guest.is_guest)
        self.assertTrue(self.client.session["is_guest"])

    def test_guest_cannot_use_a_registered_email(self):
        response = self.client.post(reverse("guest"), {"email": "user@example.com"})

        self.assertContains(response, "registered account")

    def test_guest_can_register_later_with_same_email(self):
        guest = User.objects.create(
            name="Guest",
            email="guest@example.com",
            password=make_password(None),
            is_guest=True,
        )

        self.client.post(reverse("register"), {
            "name": "Real Name",
            "email": "guest@example.com",
            "password": "Shop@12345",
            "confirm_password": "Shop@12345",
        })

        guest.refresh_from_db()
        self.assertFalse(guest.is_guest)
        self.assertEqual(guest.name, "Real Name")
        self.assertEqual(User.objects.filter(email="guest@example.com").count(), 1)

    # ---------- Logout ----------
    def test_logout_only_accepts_post(self):
        self.client.post(reverse("login"), {
            "email": "user@example.com",
            "password": "Strong@1234",
        })

        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

        self.client.post(reverse("logout"))
        self.assertNotIn("user_id", self.client.session)

    # ---------- Edit profile ----------
    def login_user(self):
        self.client.post(reverse("login"), {"email": "user@example.com", "password": "Strong@1234"})

    def test_profile_page_needs_login(self):
        response = self.client.get(reverse("edit_profile"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_user_can_edit_details(self):
        self.login_user()

        response = self.client.post(reverse("edit_profile"), {
            "action": "details",
            "name": "New Name",
            "phone": "9876543210",
        })

        self.assertRedirects(response, reverse("edit_profile"))

        self.user.refresh_from_db()

        self.assertEqual(self.user.name, "New Name")
        self.assertEqual(self.user.email, "user@example.com")
        self.assertEqual(self.user.phone, "9876543210")
        self.assertEqual(self.client.session["username"], "New Name")

    def test_profile_email_cannot_be_changed(self):
        # Even a forged request that sends an email must not change it
        self.login_user()

        response = self.client.post(reverse("edit_profile"), {
            "action": "details",
            "name": "Test User",
            "email": "other@example.com",
            "phone": "",
        })

        self.assertRedirects(response, reverse("edit_profile"))

        self.user.refresh_from_db()

        self.assertEqual(self.user.email, "user@example.com")

    def test_profile_email_field_is_disabled(self):
        self.login_user()

        response = self.client.get(reverse("edit_profile"))

        self.assertContains(response, 'id="email" value="user@example.com" disabled')
        self.assertNotContains(response, 'name="email"')

    def test_password_fields_get_the_strength_checklist(self):
        # Only the fields that set a new password get it, not the current password
        self.login_user()

        html = self.client.get(reverse("edit_profile")).content.decode()

        self.assertIn('name="new_password" autocomplete="new-password" data-strong-password', html)
        self.assertIn('data-match="#new_password"', html)
        self.assertNotIn('name="current_password" autocomplete="current-password" data-strong-password', html)

    def test_register_page_has_the_strength_checklist(self):
        html = self.client.get(reverse("register")).content.decode()

        self.assertIn("data-strong-password", html)
        self.assertIn('data-match="#password"', html)

    def test_user_can_change_password(self):
        self.login_user()

        response = self.client.post(reverse("edit_profile"), {
            "action": "password",
            "current_password": "Strong@1234",
            "new_password": "Better@5678",
            "confirm_password": "Better@5678",
        })

        self.assertRedirects(response, reverse("edit_profile"))

        self.user.refresh_from_db()

        self.assertTrue(check_password("Better@5678", self.user.password))

    def test_password_change_needs_the_current_password(self):
        self.login_user()

        response = self.client.post(reverse("edit_profile"), {
            "action": "password",
            "current_password": "Wrong@1234",
            "new_password": "Better@5678",
            "confirm_password": "Better@5678",
        })

        self.assertContains(response, "Your current password is not correct.")

    # ---------- A guest creates a password after ordering ----------
    def make_guest_with_order(self, payment_method="cod", payment_status="pending"):
        guest = User.objects.create(
            name="Guest",
            email="buyer@example.com",
            password=make_password(None),
            is_guest=True,
        )
        Order.objects.create(
            order_number="SE-20260101-0001", user=guest, customer_name="Ravi Kumar",
            email=guest.email, phone="9876543210", address="12 Main Street",
            city="Pune", state="Maharashtra", pincode="411001",
            payment_method=payment_method, payment_status=payment_status,
            subtotal=Decimal("100"), total=Decimal("140"),
        )

        session = self.client.session
        session["user_id"] = guest.id
        session["username"] = guest.name
        session["role"] = "customer"
        session["is_guest"] = True
        session.save()

        return guest

    def test_guest_with_an_order_can_create_a_password_and_becomes_a_normal_user(self):
        guest = self.make_guest_with_order()

        page = self.client.get(reverse("edit_profile"))

        self.assertContains(page, "Create your password")
        self.assertContains(page, "Ravi Kumar")

        response = self.client.post(reverse("edit_profile"), {
            "name": "Ravi Kumar",
            "new_password": "Strong@1234",
            "confirm_password": "Strong@1234",
        })

        self.assertRedirects(response, reverse("edit_profile"))

        guest.refresh_from_db()

        self.assertFalse(guest.is_guest)
        self.assertEqual(guest.name, "Ravi Kumar")
        self.assertEqual(guest.phone, "9876543210")
        self.assertTrue(check_password("Strong@1234", guest.password))
        self.assertFalse(self.client.session["is_guest"])
        self.assertEqual(guest.orders.count(), 1)

        # The normal profile page is shown now, and the login works
        self.assertContains(self.client.get(reverse("edit_profile")), "Change password")

        self.client.post(reverse("logout"))
        login = self.client.post(reverse("login"), {
            "email": "buyer@example.com", "password": "Strong@1234",
        })
        self.assertRedirects(login, reverse("home"))

    def test_guest_password_must_be_strong_and_match(self):
        guest = self.make_guest_with_order()

        weak = self.client.post(reverse("edit_profile"), {
            "name": "Ravi", "new_password": "weak", "confirm_password": "weak",
        })
        self.assertContains(weak, "alert-danger")

        different = self.client.post(reverse("edit_profile"), {
            "name": "Ravi", "new_password": "Strong@1234", "confirm_password": "Strong@12345",
        })
        self.assertContains(different, "do not match")

        guest.refresh_from_db()
        self.assertTrue(guest.is_guest)

    def test_guest_without_an_order_is_sent_to_register(self):
        guest = User.objects.create(
            name="Guest", email="new@example.com", password=make_password(None), is_guest=True,
        )
        session = self.client.session
        session["user_id"] = guest.id
        session["username"] = "Guest"
        session["role"] = "customer"
        session["is_guest"] = True
        session.save()

        self.assertRedirects(self.client.get(reverse("edit_profile")), reverse("register"))


class LastPageTests(TestCase):
    """The cookie banner and the "last page" cookie."""

    def setUp(self):
        self.user = User.objects.create(
            name="Test User", email="user@example.com", password=make_password("Strong@1234"),
        )
        self.other = User.objects.create(
            name="Other", email="other@example.com", password=make_password("Strong@1234"),
        )

    def login(self, email="user@example.com", **extra):
        return self.client.post(reverse("login"), {"email": email, "password": "Strong@1234", **extra})

    def consent(self, choice):
        self.client.cookies["cookie_consent"] = choice

    # ---------- banner ----------
    def test_banner_shows_until_a_choice_is_made(self):
        self.assertContains(self.client.get(reverse("home")), 'id="cookieBanner"')

        self.consent("yes")
        self.assertNotContains(self.client.get(reverse("home")), 'id="cookieBanner"')

        self.consent("no")
        self.assertNotContains(self.client.get(reverse("home")), 'id="cookieBanner"')

    # ---------- saving ----------
    def test_cookie_is_saved_after_accept_and_lasts_24_hours(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))

        cookie = self.client.cookies["last_page"]
        self.assertEqual(cookie["max-age"], 60 * 60 * 24)
        self.assertTrue(cookie["httponly"])

    def test_cookie_is_not_saved_without_a_choice_or_after_decline(self):
        self.login()
        self.client.get(reverse("edit_profile"))
        self.assertNotIn("last_page", self.client.cookies)

        self.consent("no")
        self.client.get(reverse("edit_profile"))
        self.assertNotIn("last_page", self.client.cookies)

    def test_decline_removes_a_saved_cookie(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))
        self.assertTrue(self.client.cookies["last_page"].value)

        self.consent("no")
        self.client.get(reverse("edit_profile"))
        self.assertEqual(self.client.cookies["last_page"].value, "")

    def test_cookie_is_not_saved_for_visitors_login_page_or_ajax(self):
        self.consent("yes")
        self.client.get(reverse("home"))
        self.client.get(reverse("login"))
        self.assertNotIn("last_page", self.client.cookies)

        self.login()
        self.client.get(reverse("edit_profile"), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertNotIn("last_page", self.client.cookies)

    # ---------- login ----------
    def test_login_opens_the_last_page_when_cookies_were_accepted(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))
        self.client.post(reverse("logout"))

        response = self.login()
        self.assertRedirects(response, reverse("edit_profile"), fetch_redirect_response=False)

    def test_login_opens_home_when_cookies_were_declined(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))
        self.client.post(reverse("logout"))

        self.consent("no")
        response = self.login()
        self.assertRedirects(response, reverse("home"))

    def test_the_page_of_another_user_is_not_opened(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))
        self.client.post(reverse("logout"))

        response = self.login("other@example.com")
        self.assertRedirects(response, reverse("home"))

    def test_a_changed_cookie_is_ignored(self):
        self.consent("yes")
        self.client.cookies["last_page"] = "%s|/profile/" % self.user.id
        self.assertRedirects(self.login(), reverse("home"))

    def test_an_explicit_next_wins(self):
        self.consent("yes")
        self.login()
        self.client.get(reverse("edit_profile"))
        self.client.post(reverse("logout"))

        response = self.login(next=reverse("my_orders"))
        self.assertRedirects(response, reverse("my_orders"), fetch_redirect_response=False)
