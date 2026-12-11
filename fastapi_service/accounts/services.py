"""
The logic of the accounts API. Login, register and guest checks are the website's
(accounts/views.py); starting the session is the website's own _start_session,
so the cart merge and the audit log entry happen exactly as there.
"""
import re
import time

from django.contrib.auth.hashers import check_password, make_password

from accounts.models import User
from accounts.views import SALES_RANGES, _is_valid_email, _log_failed_login, _start_session
from audit.utils import log_event
from cart.utils import count_cart_items
from config.utils import check_password_strength, encrypt_pk
from orders.models import has_successful_order
from orders.models import Order
from orders.utils import sales_by_day

from ..deps import ApiError

NAME_MAX = 100


def user_out(user):
    return {
        "id": encrypt_pk(user.pk),
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "is_guest": user.is_guest,
    }


def _phone(text):
    return re.sub(r"[\s\-]", "", text or "").removeprefix("+91")


def _begin(ctx, user, message=""):
    """Start the session of this user (and count it as activity for the idle logout)."""
    _start_session(ctx.request, user)
    ctx.session["last_activity"] = time.time()

    return {"message": message, "user": user_out(user)}


def _current_user(ctx):
    user = User.objects.filter(pk=ctx.user_id, is_active=True).first()

    if user is None:
        ctx.session.flush()
        raise ApiError(401, "Please login again.")

    return user


# =====================================================
# Who am I
# =====================================================

def me(ctx):
    from jobs.idle import timeout_seconds

    user = User.objects.filter(pk=ctx.user_id, is_active=True).first() if ctx.user_id else None

    left = None
    limit = timeout_seconds()

    if user and limit and not ctx.session.get("no_idle_timeout"):
        last = ctx.session.get("last_activity") or time.time()
        left = max(0, int(limit - (time.time() - last)))

    return {
        "logged_in": user is not None,
        "user": user_out(user) if user else None,
        "cart_count": count_cart_items(ctx.request),
        "idle_seconds_left": left,
    }


# =====================================================
# Login, register, guest, logout
# =====================================================

def login(ctx, email, password):
    # A registered user is already logged in
    if ctx.is_real_user:
        user = _current_user(ctx)
        return {"message": "You are already logged in.", "user": user_out(user)}

    email = (email or "").strip().lower()

    if not email or not password:
        raise ApiError(400, "Please enter email and password.")

    user = User.objects.filter(email__iexact=email).first()

    if user is None:
        _log_failed_login(email, "no account with this email")
        raise ApiError(401, "Invalid email or password.")

    if user.is_guest:
        _log_failed_login(email, "guest email")
        raise ApiError(403, "This email was used as a guest. Please register with it to create a password.")

    if not user.is_active:
        _log_failed_login(email, "inactive account")
        raise ApiError(403, "Your account is inactive. Please contact the administrator.")

    if not check_password(password, user.password):
        _log_failed_login(email, "wrong password")
        raise ApiError(401, "Invalid email or password.")

    # The admin address is for admins only
    if ctx.is_admin_site and user.role != "admin":
        _log_failed_login(email, "not an admin (admin address)")
        raise ApiError(403, "This login is for admins only. Please use the shop website.")

    return _begin(ctx, user, "Logged in.")


def register(ctx, name, email, password, confirm_password):
    if ctx.is_admin_site:
        raise ApiError(403, "Registration is not available on the admin address.")

    if ctx.is_real_user:
        raise ApiError(409, "You are already logged in.")

    name = (name or "").strip()
    email = (email or "").strip().lower()

    if not name or not email or not password or not confirm_password:
        raise ApiError(400, "All fields are required.")

    if len(name) > NAME_MAX:
        raise ApiError(400, "Name cannot exceed 100 characters.")

    if not _is_valid_email(email):
        raise ApiError(400, "Please enter a valid email address.")

    if password != confirm_password:
        raise ApiError(400, "Passwords do not match.")

    password_error = check_password_strength(password, name, email)

    if password_error:
        raise ApiError(400, password_error)

    user = User.objects.filter(email__iexact=email).first()

    if user and not user.is_guest:
        raise ApiError(409, "An account with this email already exists. Please log in.")

    if user:
        # This email was used as a guest before, so upgrade that account
        user.name = name
        user.password = make_password(password)
        user.is_guest = False
        user.is_active = True
        user.save()
    else:
        user = User.objects.create(
            name=name, email=email, password=make_password(password), role="customer",
        )

    return _begin(ctx, user, f"Welcome, {user.name}! Your account has been created.")


def guest(ctx, email):
    if ctx.is_admin_site:
        raise ApiError(403, "Guest checkout is not available on the admin address.")

    if ctx.is_real_user:
        raise ApiError(409, "You are already logged in.")

    email = (email or "").strip().lower()

    if not email:
        raise ApiError(400, "Please enter your email.")

    if not _is_valid_email(email):
        raise ApiError(400, "Please enter a valid email address.")

    user = User.objects.filter(email__iexact=email).first()

    if user and not user.is_guest:
        raise ApiError(409, "This email belongs to a registered account. Please log in with your password.")

    if user and not user.is_active:
        raise ApiError(403, "This account is inactive. Please contact the administrator.")

    if user is None:
        user = User.objects.create(
            name="Guest", email=email, password=make_password(None),
            role="customer", is_guest=True,
        )

    return _begin(ctx, user, "You are continuing as a guest.")


def logout(ctx):
    # Written first, while the session still says who is logging out
    if ctx.user_id:
        log_event("logout", "Security", summary="Logged out")

    ctx.session.flush()

    return {"message": "You have been logged out."}


# =====================================================
# Profile
# =====================================================

def update_profile(ctx, name, phone):
    if ctx.session.get("is_guest"):
        raise ApiError(403, "A guest has no profile. Create a password after an order, or register.")

    user = _current_user(ctx)

    name = (name or "").strip()
    phone = _phone(phone)

    if not name:
        raise ApiError(400, "Name is required.")

    if len(name) > NAME_MAX:
        raise ApiError(400, "Name cannot exceed 100 characters.")

    if phone and not re.fullmatch(r"[6-9]\d{9}", phone):
        raise ApiError(400, "Enter a valid 10-digit mobile number.")

    # The email can never be changed here
    user.name = name
    user.phone = phone
    user.save(update_fields=["name", "phone"])

    ctx.session["username"] = user.name

    return {"message": "Profile updated.", "user": user_out(user)}


def change_password(ctx, current, new, confirm):
    if ctx.session.get("is_guest"):
        raise ApiError(403, "A guest has no password to change.")

    user = _current_user(ctx)

    if not current or not new or not confirm:
        raise ApiError(400, "All password fields are required.")

    if not check_password(current, user.password):
        raise ApiError(400, "Your current password is not correct.")

    if new != confirm:
        raise ApiError(400, "The new passwords do not match.")

    if new == current:
        raise ApiError(400, "Choose a password different from the current one.")

    error = check_password_strength(new, user.name, user.email)

    if error:
        raise ApiError(400, error)

    user.password = make_password(new)
    user.save(update_fields=["password"])
    ctx.session.cycle_key()

    return {"message": "Password changed."}


def guest_create_password(ctx, name, phone, password, confirm):
    """A guest who has ordered sets a name and a password and becomes a normal user."""
    if not ctx.session.get("is_guest"):
        raise ApiError(409, "You already have an account.")

    user = _current_user(ctx)

    if not user.is_guest:
        ctx.session["is_guest"] = False
        raise ApiError(409, "You already have an account.")

    if not has_successful_order(user.pk):
        raise ApiError(403, "Create an account to edit your profile.")

    name = (name or "").strip()
    phone = _phone(phone)

    if not name or not password or not confirm:
        raise ApiError(400, "All fields are required.")

    if len(name) > NAME_MAX:
        raise ApiError(400, "Name cannot exceed 100 characters.")

    if phone and not re.fullmatch(r"[6-9]\d{9}", phone):
        raise ApiError(400, "Enter a valid 10-digit mobile number.")

    if password != confirm:
        raise ApiError(400, "The passwords do not match.")

    error = check_password_strength(password, name, user.email)

    if error:
        raise ApiError(400, error)

    user.name = name
    user.phone = phone
    user.password = make_password(password)
    user.is_guest = False
    user.save(update_fields=["name", "phone", "password", "is_guest"])

    ctx.session.cycle_key()
    ctx.session["is_guest"] = False
    ctx.session["username"] = user.name

    return {
        "message": "Your account is ready. Next time, log in with your email and this password.",
        "user": user_out(user),
    }


# =====================================================
# Admin dashboard
# =====================================================

def dashboard(ctx):
    from django.utils import timezone

    from orders.utils import day_range

    from ..orders import services as order_services

    start, end = day_range(timezone.localdate())

    orders = list(
        Order.objects
        .filter(created_at__gte=start, created_at__lt=end)
        .select_related("user")
        .prefetch_related("items")
    )

    return {
        "ranges": list(SALES_RANGES),
        "sales": sales_by_day(SALES_RANGES[0]),
        "todays_orders": [order_services.order_row(order) for order in orders],
    }


def sales(days):
    days = days if days in SALES_RANGES else SALES_RANGES[0]

    return sales_by_day(days)
