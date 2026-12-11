import os
import re
from PIL import Image
from cryptography.fernet import Fernet
from django.conf import settings
from django.utils.text import slugify
from datetime import date, datetime


def encrypt_pk(pk):
    """
    Encrypt a primary key for use in a URL.
    """
    f = Fernet(settings.FERNET_KEY)

    encrypted = f.encrypt(str(pk).encode())

    return encrypted.decode()


def decrypt_pk(value):
    """
    Decrypt an encrypted primary key from a URL.
    Returns None if the value is invalid.
    """
    try:
        f = Fernet(settings.FERNET_KEY)

        decrypted = f.decrypt(value.encode())

        return int(decrypted.decode())

    except Exception:
        return None


def format_date(value):
    """
    Format a date/datetime as DD/MM/YYYY.

    Example:
        2026-10-28 -> 28/10/2026
    """
    if not value:
        return ""

    if isinstance(value, (date, datetime)):
        return value.strftime("%d/%m/%Y")

    return value


def check_password_strength(password, name="", email=""):
    """
    Check a new password.
    Returns an error message, or None if the password is strong.
    """
    if (
        len(password) < 8
        or not re.search(r"[A-Z]", password)
        or not re.search(r"[a-z]", password)
        or not re.search(r"[0-9]", password)
        or not re.search(r"[^A-Za-z0-9]", password)
    ):
        return (
            "Password must be at least 8 characters and contain "
            "uppercase, lowercase, number and special character."
        )

    if re.search(r"\s", password):
        return "Password must not contain spaces."

    email_part = email.split("@")[0].lower()

    if len(name) >= 3 and name.lower() in password.lower():
        return "Password must not contain your name."

    if len(email_part) >= 3 and email_part in password.lower():
        return "Password must not contain your email."

    return None


def make_unique_slug(model, text, pk=None, fallback="item", reserved=()):
    """
    Make a slug from text that no other row of the model uses yet.
    reserved: slugs that must not be used (they are used by other URLs).
    """
    base_slug = slugify(text)[:100] or fallback
    slug = base_slug
    number = 2

    while slug in reserved or model.objects.filter(slug=slug).exclude(pk=pk).exists():
        slug = f"{base_slug}-{number}"
        number += 1

    return slug


def check_image_file(image, max_mb=2):
    """
    Check an uploaded image (jpg, png or webp).
    Returns an error message, or None if the image is fine.
    """
    extension = os.path.splitext(image.name)[1].lower()

    if extension not in (".jpg", ".jpeg", ".png", ".webp"):
        return "Image must be a JPG, PNG or WEBP file."

    if image.size > max_mb * 1024 * 1024:
        return f"Image size cannot exceed {max_mb} MB."

    try:
        Image.open(image).verify()
        image.seek(0)
    except Exception:
        return "The uploaded file is not a valid image."

    return None
