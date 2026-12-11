from .middleware import CONSENT_COOKIE, is_admin_site


def cookie_consent(request):
    """
    The visitor's choice in the cookie banner: "yes", "no", or "" when they have
    not chosen yet (base.html shows the banner only then).
    """
    return {"cookie_consent": request.COOKIES.get(CONSENT_COOKIE, "")}


def admin_site(request):
    """True on the admin address: the login page then shows the admin login."""
    return {"is_admin_site": is_admin_site(request)}
