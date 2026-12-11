from functools import wraps
from urllib.parse import quote
from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


def login_required(view_func):
    """The user must be logged in (a guest counts as logged in)."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):

        if not request.session.get("user_id"):
            # Remember the page so login can send the user back to it
            return redirect(
                reverse("login") + "?next=" + quote(request.get_full_path())
            )

        return view_func(request, *args, **kwargs)

    return wrapper


def admin_required(view_func):
    """Login required AND the logged-in user's role must be 'admin'."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):

        if not request.session.get("user_id"):
            return redirect(
                reverse("login") + "?next=" + quote(request.get_full_path())
            )

        if request.session.get("role") != "admin":
            messages.error(request, "Only an admin can access that page.")
            return redirect("home")

        return view_func(request, *args, **kwargs)

    return wrapper
