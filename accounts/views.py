import re
import secrets

from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.core.signing import BadSignature, SignatureExpired
from .decorators import admin_required, login_required
from .middleware import CONSENT_COOKIE, COOKIE_NAME, COOKIE_SALT, is_admin_site
from .models import User
from config.utils import check_password_strength, encrypt_pk
from cart.utils import merge_session_cart
from orders.models import Order, has_successful_order
from orders.utils import day_range, sales_by_day
from audit.utils import log_event


def _start_session(request, user):
    """Log the user in by saving their details in the session."""

    # A guest who logs in as someone else brings the guest cart along
    previous_guest_id = None

    if request.session.get("is_guest"):
        previous_guest_id = request.session.get("user_id")

    # New session id on every login (protects against session fixation)
    request.session.cycle_key()

    request.session["user_id"] = user.id
    request.session["username"] = user.name
    request.session["role"] = user.role
    request.session["is_guest"] = user.is_guest

    # The cart of the visitor goes into the cart of the user
    merge_session_cart(request, user, previous_guest_id)

    log_event(
        "login", "Security",
        summary="Continued as a guest" if user.is_guest else "Logged in",
        object_type="User", object_id=user.id, object_repr=f"{user.name} ({user.email})",
        user=user,
    )


def _log_failed_login(email, reason):
    """A failed sign-in (the password that was typed is never recorded)."""
    log_event(
        "login_failed", "Security", summary=f"Failed login: {reason}",
        object_type="User", object_repr=email[:200],
    )


def _is_valid_email(email):
    try:
        validate_email(email)
        return True
    except ValidationError:
        return False


def _safe_next(request, next_url):
    """Return next_url only if it points to this website, else home."""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url

    return "home"


def _last_page_url(request, user):
    """
    The page this user was on last time, from the signed cookie. Only when cookies
    were accepted. Empty when the cookie is missing, old, changed, belongs to
    another user, or does not point to this website.
    """
    if request.COOKIES.get(CONSENT_COOKIE) != "yes":
        return ""

    try:
        value = request.get_signed_cookie(
            COOKIE_NAME, salt=COOKIE_SALT, max_age=settings.LAST_PAGE_COOKIE_AGE,
        )
    except (KeyError, BadSignature, SignatureExpired):
        return ""

    user_id, _, url = value.partition("|")

    if user_id == str(user.id) and url.startswith("/") and _safe_next(request, url) == url:
        return url

    return ""


def _is_real_user_logged_in(request):
    """True for a registered user. A guest can still log in or register."""
    return bool(request.session.get("user_id")) and not request.session.get("is_guest")


def home(request):
    # The admin address has no shop front: go to the dashboard (or the login)
    if is_admin_site(request):
        if request.session.get("user_id") and request.session.get("role") == "admin":
            return redirect("dashboard")

        return redirect("login")

    # The home page is only a search box (it sends the search to the products page)
    return render(request, "home.html")


SALES_RANGES = (15, 30, 60, 90)   # days the sales chart can show (the first is the default)


@admin_required
def dashboard(request):
    """Admin home: sales chart and today's orders."""
    start, end = day_range(timezone.localdate())

    orders = list(
        Order.objects
        .filter(created_at__gte=start, created_at__lt=end)
        .select_related("user")
        .prefetch_related("items")
    )

    for order in orders:
        order.enc = encrypt_pk(order.pk)

    return render(request, "dashboard.html", {
        "orders": orders,
        "ranges": SALES_RANGES,
        "default_range": SALES_RANGES[0],
        "sales": sales_by_day(SALES_RANGES[0]),
    })


@admin_required
def dashboard_sales(request):
    """The sales chart data for 15, 30, 60 or 90 days (JSON)."""
    days = request.GET.get("days", "")
    days = int(days) if days.isdigit() and int(days) in SALES_RANGES else SALES_RANGES[0]

    return JsonResponse(sales_by_day(days))


def admin_magic_login(request, token):
    """
    A private link for the admin (ADMIN_HOST/secret-login/<TOKEN>/). The link
    itself only proves it is really the admin opening the page; a wrong or
    missing token looks like any other unknown page (404), so it does not
    reveal whether the feature even exists. The password is still asked for
    once, as usual, but a successful login here is kept signed in for
    ADMIN_MAGIC_SESSION_DAYS instead of the normal 1 day.
    """
    valid_token = getattr(settings, "ADMIN_MAGIC_TOKEN", "")

    if not valid_token or not secrets.compare_digest(token, valid_token):
        raise Http404

    return login_view(request, extend_session=True)


def login_view(request, extend_session=False):
    # A registered user is already logged in
    if _is_real_user_logged_in(request):
        return redirect(_safe_next(request, request.GET.get("next", "")))

    next_url = request.POST.get("next") or request.GET.get("next", "")

    if request.method == "POST":

        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")

        if not email or not password:
            return render(request, "accounts/login.html", {
                "error": "Please enter email and password.",
                "email": email,
                "next": next_url,
            })

        user = User.objects.filter(email__iexact=email).first()

        if user is None:
            _log_failed_login(email, "no account with this email")
            return render(request, "accounts/login.html", {
                "error": "Invalid email or password.",
                "email": email,
                "next": next_url,
            })

        # A guest has no password
        if user.is_guest:
            _log_failed_login(email, "guest email")
            return render(request, "accounts/login.html", {
                "error": (
                    "This email was used as a guest. "
                    "Please register with it to create a password."
                ),
                "email": email,
                "next": next_url,
            })

        if not user.is_active:
            _log_failed_login(email, "inactive account")
            return render(request, "accounts/login.html", {
                "error": "Your account is inactive. Please contact the administrator.",
                "email": email,
                "next": next_url,
            })

        if not check_password(password, user.password):
            _log_failed_login(email, "wrong password")
            return render(request, "accounts/login.html", {
                "error": "Invalid email or password.",
                "email": email,
                "next": next_url,
            })

        # The admin address is for admins only (the shop login stays as it was)
        if is_admin_site(request) and user.role != "admin":
            _log_failed_login(email, "not an admin (admin address)")
            return render(request, "accounts/login.html", {
                "error": "This login is for admins only. Please use the shop website.",
                "email": email,
                "next": next_url,
            })

        _start_session(request, user)

        if extend_session:
            request.session.set_expiry(60 * 60 * 24 * getattr(settings, "ADMIN_MAGIC_SESSION_DAYS", 30))
            # The idle logout (jobs app) must not end this long session
            request.session["no_idle_timeout"] = True

        # Sent here from a protected page: go back to it. Otherwise, when cookies
        # were accepted, open the page the user was on last time (else home).
        # An admin always lands on the dashboard (unless sent here from a protected page)
        if not next_url:
            next_url = reverse("dashboard") if user.role == "admin" else _last_page_url(request, user)

        return redirect(_safe_next(request, next_url))

    return render(request, "accounts/login.html", {"next": next_url})


def register_view(request):
    # No customer accounts or guests on the admin address
    if is_admin_site(request):
        return redirect("login")

    if _is_real_user_logged_in(request):
        return redirect(_safe_next(request, request.GET.get("next", "")))

    next_url = request.POST.get("next") or request.GET.get("next", "")

    if request.method == "POST":

        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        confirm_password = request.POST.get("confirm_password", "")

        def show_form(error):
            return render(request, "accounts/register.html", {
                "error": error,
                "name": name,
                "email": email,
                "next": next_url,
            })

        if not name or not email or not password or not confirm_password:
            return show_form("All fields are required.")

        if len(name) > 100:
            return show_form("Name cannot exceed 100 characters.")

        if not _is_valid_email(email):
            return show_form("Please enter a valid email address.")

        if password != confirm_password:
            return show_form("Passwords do not match.")

        password_error = check_password_strength(password, name, email)

        if password_error:
            return show_form(password_error)

        user = User.objects.filter(email__iexact=email).first()

        if user and not user.is_guest:
            return show_form("An account with this email already exists. Please log in.")

        if user:
            # This email was used as a guest before, so upgrade that account
            user.name = name
            user.password = make_password(password)
            user.is_guest = False
            user.is_active = True
            user.save()

        else:
            user = User.objects.create(
                name=name,
                email=email,
                password=make_password(password),
                role="customer",
            )

        _start_session(request, user)

        messages.success(request, f"Welcome, {user.name}! Your account has been created.")

        return redirect(_safe_next(request, next_url))

    return render(request, "accounts/register.html", {"next": next_url})


def guest_view(request):
    if is_admin_site(request):
        return redirect("login")

    if _is_real_user_logged_in(request):
        return redirect(_safe_next(request, request.GET.get("next", "")))

    next_url = request.POST.get("next") or request.GET.get("next", "")

    if request.method == "POST":

        email = request.POST.get("email", "").strip().lower()

        if not email:
            return render(request, "accounts/guest.html", {
                "error": "Please enter your email.",
                "next": next_url,
            })

        if not _is_valid_email(email):
            return render(request, "accounts/guest.html", {
                "error": "Please enter a valid email address.",
                "email": email,
                "next": next_url,
            })

        user = User.objects.filter(email__iexact=email).first()

        if user and not user.is_guest:
            return render(request, "accounts/guest.html", {
                "error": "This email belongs to a registered account. Please log in with your password.",
                "email": email,
                "next": next_url,
            })

        if user and not user.is_active:
            return render(request, "accounts/guest.html", {
                "error": "This account is inactive. Please contact the administrator.",
                "email": email,
                "next": next_url,
            })

        if user is None:
            user = User.objects.create(
                name="Guest",
                email=email,
                password=make_password(None),   # unusable password
                role="customer",
                is_guest=True,
            )

        _start_session(request, user)

        messages.info(request, "You are continuing as a guest.")

        return redirect(_safe_next(request, next_url))

    return render(request, "accounts/guest.html", {"next": next_url})


@require_POST
def logout_view(request):
    # Written first, while the session still says who is logging out
    if request.session.get("user_id"):
        log_event("logout", "Security", summary="Logged out")

    # Remove everything from the session
    request.session.flush()

    messages.success(request, "You have been logged out.")

    return redirect("login")


def _guest_create_password(request):
    """
    A guest who has ordered sets a name and a password here and becomes a
    normal user (same account, so the orders stay). Without an order the
    guest is sent to the register page as before.
    """
    user = User.objects.filter(pk=request.session["user_id"], is_active=True).first()

    if user is None:
        request.session.flush()
        return redirect("login")

    if not user.is_guest:
        # Already upgraded (for example in another tab)
        request.session["is_guest"] = False
        return redirect("edit_profile")

    if not has_successful_order(user.pk):
        messages.info(request, "Create an account to edit your profile.")
        return redirect("register")

    # The name and phone of the latest order fill the form
    last = Order.objects.filter(user=user).order_by("-created_at", "-pk").first()

    name = "" if user.name == "Guest" else user.name
    last_name = last.customer_name if last and last.customer_name != "Guest" else ""
    name = name or last_name
    phone = user.phone or (last.phone if last else "")

    context = {"is_guest": True, "name": name, "phone": phone, "email": user.email}

    if request.method == "POST":

        name = request.POST.get("name", "").strip()
        phone = re.sub(r"[\s\-]", "", request.POST.get("phone", "")).removeprefix("+91")
        password = request.POST.get("new_password", "")
        confirm = request.POST.get("confirm_password", "")

        context["name"] = name
        context["phone"] = phone

        error = None

        if not name or not password or not confirm:
            error = "All fields are required."
        elif len(name) > 100:
            error = "Name cannot exceed 100 characters."
        elif phone and not re.fullmatch(r"[6-9]\d{9}", phone):
            error = "Enter a valid 10-digit mobile number."
        elif password != confirm:
            error = "The passwords do not match."
        else:
            error = check_password_strength(password, name, user.email)

        if error:
            context["password_error"] = error
            return render(request, "accounts/profile.html", context)

        user.name = name
        user.phone = phone
        user.password = make_password(password)
        user.is_guest = False
        user.save(update_fields=["name", "phone", "password", "is_guest"])

        # New session id, and the session now says "registered user"
        request.session.cycle_key()
        request.session["is_guest"] = False
        request.session["username"] = user.name

        messages.success(
            request,
            "Your account is ready. Next time, log in with your email and this password.",
        )
        return redirect("edit_profile")

    return render(request, "accounts/profile.html", context)


@login_required
def edit_profile(request):
    """Name and phone (the email cannot be changed), and a separate form to change the password."""

    # A guest has no account to edit, but after an order may create a password
    if request.session.get("is_guest"):
        return _guest_create_password(request)

    user = User.objects.filter(pk=request.session["user_id"], is_active=True).first()

    if user is None:
        request.session.flush()
        return redirect("login")

    context = {
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
    }

    if request.method == "POST":

        # ---------- Change the password ----------
        if request.POST.get("action") == "password":

            current = request.POST.get("current_password", "")
            new = request.POST.get("new_password", "")
            confirm = request.POST.get("confirm_password", "")

            error = None

            if not current or not new or not confirm:
                error = "All password fields are required."
            elif not check_password(current, user.password):
                error = "Your current password is not correct."
            elif new != confirm:
                error = "The new passwords do not match."
            elif new == current:
                error = "Choose a password different from the current one."
            else:
                error = check_password_strength(new, user.name, user.email)

            if error:
                context["password_error"] = error
                return render(request, "accounts/profile.html", context)

            user.password = make_password(new)
            user.save(update_fields=["password"])
            request.session.cycle_key()

            messages.success(request, "Password changed.")
            return redirect("edit_profile")

        # ---------- Change the details ----------
        name = request.POST.get("name", "").strip()
        phone = re.sub(r"[\s\-]", "", request.POST.get("phone", "")).removeprefix("+91")

        # The email can never be changed here, whatever the request contains
        context.update({"name": name, "phone": phone})

        error = None

        if not name:
            error = "Name is required."
        elif len(name) > 100:
            error = "Name cannot exceed 100 characters."
        elif phone and not re.fullmatch(r"[6-9]\d{9}", phone):
            error = "Enter a valid 10-digit mobile number."

        if error:
            context["details_error"] = error
            return render(request, "accounts/profile.html", context)

        user.name = name
        user.phone = phone
        user.save(update_fields=["name", "phone"])

        request.session["username"] = user.name

        messages.success(request, "Profile updated.")
        return redirect("edit_profile")

    return render(request, "accounts/profile.html", context)
