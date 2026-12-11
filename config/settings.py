from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("SECRET_KEY")

# DEBUG comes from .env ("True" or "False")
DEBUG = os.getenv("DEBUG", "False") == "True"

ALLOWED_HOSTS = ['localhost', '127.0.0.1']

# To open the site from a phone or another computer on your network, put its address
# in .env, for example:  EXTRA_ALLOWED_HOSTS=192.168.1.20
ALLOWED_HOSTS += [
    host.strip() for host in os.getenv("EXTRA_ALLOWED_HOSTS", "").split(",") if host.strip()
]

# The admin website has its own address (host name, no port), so an admin and a
# customer can be logged in at the same time in one browser: the browser keeps
# a separate session cookie for each host name. Never set SESSION_COOKIE_DOMAIN,
# or the two sites would share the cookie again.
#   http://localhost:8000        -> the shop
#   http://admin.localhost:8000  -> the admin (Chrome, Edge, Firefox open it as is)
# If your browser cannot open admin.localhost, put  ADMIN_HOST=127.0.0.1  in .env
# (open the shop on localhost). Leave ADMIN_HOST empty to switch this off.
ADMIN_HOST = os.getenv("ADMIN_HOST", "admin.localhost").strip().lower()

if ADMIN_HOST and ADMIN_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(ADMIN_HOST)

# A private link (ADMIN_HOST/secret-login/<TOKEN>/) that still asks for the
# admin password once, but then keeps the admin signed in for a long time
# (ADMIN_MAGIC_SESSION_DAYS), instead of the usual 1 day. Generate a long
# random value for this, e.g.:  python -c "import secrets; print(secrets.token_urlsafe(32))"
# and put it in .env as ADMIN_MAGIC_TOKEN. Treat that value like a password:
# whoever has the link can try to log in as admin with it, so do not share it,
# and change it in .env (just pick a new random value) if it ever leaks.
ADMIN_MAGIC_TOKEN = os.getenv("ADMIN_MAGIC_TOKEN", "")
ADMIN_MAGIC_SESSION_DAYS = int(os.getenv("ADMIN_MAGIC_SESSION_DAYS", 30))


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'accounts',
    'categories',
    'products',
    'cart',
    'orders',
    'audit',
    'jobs',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'audit.middleware.AuditMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'jobs.middleware.IdleTimeoutMiddleware',
    'accounts.middleware.LastPageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            # {{ amount|inr }} (Indian digit grouping) works in every template without {% load %}
            'builtins': ['orders.templatetags.money'],
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'categories.context_processors.category_menu',
                'cart.context_processors.cart_count',
                'orders.context_processors.my_orders_link',
                'accounts.context_processors.cookie_consent',
                'accounts.context_processors.admin_site',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Database

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv("DB_NAME"),
        'USER': os.getenv("DB_USER"),
        'PASSWORD': os.getenv("DB_PASSWORD"),
        'HOST': os.getenv("DB_HOST", "localhost"),
        'PORT': os.getenv("DB_PORT", "5432"),
    }
}


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)

STATIC_URL = 'static/'

STATIC_ROOT = BASE_DIR / "staticfiles"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]


# Media files (uploaded category images)

MEDIA_URL = "/media/"

MEDIA_ROOT = BASE_DIR / "media"


# Email

DEFAULT_FROM_EMAIL = os.getenv(
    "DEFAULT_FROM_EMAIL",
    "ShopEase <noreply@example.com>"
)

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend"
)


# Encryption (used by config/utils.py to hide IDs in URLs)
FERNET_KEY = os.getenv("FERNET_KEY")


# A variant with this stock or less is shown in the Low Stock list
LOW_STOCK_LIMIT = int(os.getenv("LOW_STOCK_LIMIT", 5))


# Cart rules
CART_MAX_QUANTITY = int(os.getenv("CART_MAX_QUANTITY", 10))        # most pieces of one product

# Largest 3D model (.glb) an admin can upload, in MB
MAX_MODEL_MB = int(os.getenv("MAX_MODEL_MB", 50))
FREE_DELIVERY_ABOVE = int(os.getenv("FREE_DELIVERY_ABOVE", 500))   # free delivery from this amount (Rs.)
DELIVERY_FEE = int(os.getenv("DELIVERY_FEE", 40))                  # delivery charge below that (Rs.)


# Login session lasts 1 day (default is 14 days)
SESSION_COOKIE_AGE = 60 * 60 * 24

# The "last page" cookie (see accounts/middleware.py) also lasts 1 day from the last page seen
LAST_PAGE_COOKIE_AGE = 60 * 60 * 24


DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ---------- Razorpay (online payment) ----------
# Leave RAZORPAY_KEY_ID empty to switch online payment off (only COD then).
# Test keys (rzp_test_...) come from Razorpay Dashboard > Account & Settings > API keys.
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
# Only needed when you set up a webhook in the Razorpay dashboard (optional for a demo)
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
RAZORPAY_CURRENCY = os.getenv("RAZORPAY_CURRENCY", "INR")
SHOP_NAME = os.getenv("SHOP_NAME", "Online Shop")

# DEMO gateway for a student project: no Razorpay account or keys needed.
# DEMO_GATEWAY=True shows a fake payment page (Pay / Fail buttons). NO real money.
# Never switch this on for a real shop: anybody could "pay" without paying.
DEMO_GATEWAY = os.getenv("DEMO_GATEWAY", "False").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------- Background jobs (app: jobs)
# Job 1: log every user (guests too) out after this many minutes without any click.
#        0 switches it off. The private admin link keeps its own long session.
SESSION_TIMEOUT_MINUTES = int(os.getenv("SESSION_TIMEOUT_MINUTES", 30))
SESSION_CLEANUP_EVERY_MINUTES = int(os.getenv("SESSION_CLEANUP_EVERY_MINUTES", 10))

# Job 2: save the catalogue as an Excel file (60 = every hour, on the hour)
EXCEL_EXPORT_EVERY_MINUTES = int(os.getenv("EXCEL_EXPORT_EVERY_MINUTES", 60))
EXCEL_EXPORT_DIR = os.getenv("EXCEL_EXPORT_DIR") or (BASE_DIR / "excel")

# Set JOBS_ENABLED=False in .env to stop the jobs starting with runserver
JOBS_ENABLED = os.getenv("JOBS_ENABLED", "True").lower() in ("1", "true", "yes")

# ---------- FastAPI service (fastapi_service/) ----------
# Web sites that may call the API with the login cookie. Comma separated, in .env:
#   API_ALLOWED_ORIGINS=http://localhost:8000,http://localhost:3000
API_ALLOWED_ORIGINS = [
    origin.strip() for origin in os.getenv(
        "API_ALLOWED_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000,http://admin.localhost:8000,"
        "http://localhost:8001,http://127.0.0.1:8001,http://admin.localhost:8001",
    ).split(",") if origin.strip()
]

# The address of the Django website. The API uses it for the payment pages and the PDFs.
SITE_URL = os.getenv("SITE_URL", "http://localhost:8000").rstrip("/")

# The address of the FastAPI service. Only shown in the API's start message.
API_URL = os.getenv("API_URL", "http://localhost:8001").rstrip("/")

# Where the shop pages read their data from:
#   db   the database, as before (default)
#   api  the FastAPI service at API_URL (pages: product list, product page, categories)
# One page can override it with ?source=api or ?source=db. If the API cannot be
# reached, the page falls back to the database and shows a small notice.
DATA_SOURCE = os.getenv("DATA_SOURCE", "db").strip().lower()

if DATA_SOURCE not in ("db", "api"):
    DATA_SOURCE = "db"

# How long a page waits for the API before it falls back to the database (seconds)
API_TIMEOUT_SECONDS = float(os.getenv("API_TIMEOUT_SECONDS", 5))
