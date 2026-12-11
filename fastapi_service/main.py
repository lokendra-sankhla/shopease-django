"""
ShopEase API (FastAPI) - runs next to the Django website and uses the same database.

Start it from the project folder (the one with manage.py):

    uvicorn fastapi_service.main:app --reload --port 8001

Docs:   http://localhost:8001/docs
"""
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

# The project folder must be importable (config, products, accounts ...)
PROJECT_ROOT = Path(__file__).resolve().parent.parent

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from .deps import ApiError  # noqa: E402
from .accounts.routers import router as accounts_router  # noqa: E402
from .cart.routers import router as cart_router  # noqa: E402
from .categories.routers import router as categories_router  # noqa: E402
from .orders.routers import router as orders_router  # noqa: E402
from .products.routers import router as products_router  # noqa: E402

app = FastAPI(
    title="ShopEase API",
    description=(
        "The same shop as the Django website, as JSON. "
        "Login is the website's session cookie (log in on the website first)."
    ),
    version="1.0",
)

# Pages of the Django website (another port) may call the API with the login cookie
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(getattr(settings, "API_ALLOWED_ORIGINS", [])),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-Start", "X-Request-End", "X-Process-Time-Ms"],
)

log = logging.getLogger("uvicorn.error")
STARTED_AT = datetime.now().astimezone()


# ---------------------------------------------------------------- start time / end time of every call

def _stamp(moment):
    return moment.isoformat(timespec="milliseconds")


@app.middleware("http")
async def time_every_call(request: Request, call_next):
    """
    Every answer carries X-Request-Start, X-Request-End and X-Process-Time-Ms headers,
    and the same three values are written to the console, e.g.
    API POST /api/orders/checkout 201 start=... end=... took=41.3 ms
    """
    start = datetime.now().astimezone()
    began = time.perf_counter()

    try:
        response = await call_next(request)
    except Exception:
        log.exception("API %s %s crashed", request.method, request.url.path)
        raise

    took = (time.perf_counter() - began) * 1000
    end = datetime.now().astimezone()

    response.headers["X-Request-Start"] = _stamp(start)
    response.headers["X-Request-End"] = _stamp(end)
    response.headers["X-Process-Time-Ms"] = f"{took:.1f}"

    if request.url.path.startswith("/api"):
        log.info("API %s %s %s start=%s end=%s took=%.1f ms",
                 request.method, request.url.path, response.status_code, _stamp(start), _stamp(end), took)

    return response


# ---------------------------------------------------------------- errors always look the same

@app.exception_handler(ApiError)
def api_error_handler(request: Request, error: ApiError):
    return JSONResponse(
        status_code=error.status,
        content={"ok": False, "error": error.message, **error.extra},
    )


@app.exception_handler(RequestValidationError)
def validation_error_handler(request: Request, error: RequestValidationError):
    first = error.errors()[0] if error.errors() else {}
    where = ".".join(str(part) for part in first.get("loc", []) if part not in ("body", "query", "path", "form"))
    message = first.get("msg", "Invalid request.")

    return JSONResponse(
        status_code=422,
        content={"ok": False, "error": f"{where}: {message}" if where else message},
    )


# ---------------------------------------------------------------- apps (one router per Django app)

app.include_router(accounts_router, prefix="/api")
app.include_router(categories_router, prefix="/api")
app.include_router(products_router, prefix="/api")
app.include_router(cart_router, prefix="/api")
app.include_router(orders_router, prefix="/api")


@app.get("/api/health", tags=["System"])
def health():
    now = datetime.now().astimezone()
    return {
        "ok": True,
        "started_at": _stamp(STARTED_AT),
        "now": _stamp(now),
        "running_seconds": int((now - STARTED_AT).total_seconds()),
    }


@app.get("/api", tags=["System"])
def index(request: Request):
    """The links to use: every API address with its method."""
    base = str(request.base_url).rstrip("/")
    endpoints = []

    for path, methods in app.openapi().get("paths", {}).items():
        if not path.startswith("/api") or path == "/api":
            continue

        for method, info in methods.items():
            endpoints.append({
                "method": method.upper(),
                "url": base + path,
                "what": info.get("summary", ""),
            })

    return {
        "ok": True,
        "base_url": base + "/api",
        "docs": base + "/docs",
        "started_at": _stamp(STARTED_AT),
        "endpoints": endpoints,
    }


@app.on_event("startup")
def say_where_we_are():
    base = getattr(settings, "API_URL", "")
    log.info("ShopEase API started at %s. Links: %s/api  (docs: %s/docs)", _stamp(STARTED_AT), base, base)


# While developing, the pictures can be opened from this port too
if settings.DEBUG and Path(settings.MEDIA_ROOT).exists():
    app.mount(
        settings.MEDIA_URL.rstrip("/"),
        StaticFiles(directory=str(settings.MEDIA_ROOT)),
        name="media",
    )
