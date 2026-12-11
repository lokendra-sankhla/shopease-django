# ShopEase API (FastAPI)

The Django website and this API sit side by side and use **the same PostgreSQL database**.

| You open | What you get |
|---|---|
| `http://localhost:8000/products/` (Django) | the HTML page, data read straight from the database |
| `http://localhost:8001/api/products` (FastAPI) | the same data as JSON |

Your Django views, templates and URLs are **not changed**. The API imports your Django models and
helpers, so a price, a stock status or a search result is worked out by the same code on both sides.

## Install and run

```
pip install -r fastapi_service/requirements.txt

# terminal 1: the website (as always)
python manage.py runserver

# terminal 2: the API (run it from the folder that has manage.py)
uvicorn fastapi_service.main:app --reload --port 8001
```

* Interactive docs: `http://localhost:8001/docs`
* Tests: `python manage.py test fastapi_service`

Optional `.env` lines: `API_URL=http://localhost:8001` (the address of this API, only printed when it starts;
the code has no address written in it) and `SITE_URL=http://localhost:8000`.

Optional `.env` line: `API_ALLOWED_ORIGINS=http://localhost:8000,http://localhost:3000`
(web sites that may call the API from a browser with the login cookie).

## Links to use

With `uvicorn ... --port 8001` on your own computer:

| Link | What |
|---|---|
| `http://localhost:8001/api` | list of **every API link** with its method (open it in the browser) |
| `http://localhost:8001/docs` | interactive page: try each API there |
| `http://localhost:8001/api/health` | is it running, when it started |
| `http://localhost:8001/api/products`, `/api/categories`, `/api/cart`, `/api/orders`, `/api/accounts/me` | the modules (tables below) |

## Start time and end time of each call

Every answer has three headers: `X-Request-Start`, `X-Request-End` (date, time and zone, to the
millisecond) and `X-Process-Time-Ms`. The same line is written in the uvicorn terminal:

```
API POST /api/orders/checkout 201 start=2026-11-17T09:31:02.114+05:30 end=2026-11-17T09:31:02.155+05:30 took=41.3 ms
```

`/api/health` also tells when the API itself started (`started_at`).

## Login

The API uses the website's login. Log in on the website, and the browser sends the same session
cookie to the API (cookies are shared between ports of one host name). That also means:

* the idle logout (`SESSION_TIMEOUT_MINUTES`) works for the API too,
* an admin is an admin on both sides,
* `http://admin.localhost:8001/docs` works for the admin login.

From curl or Postman, send the cookie yourself: `-H "Cookie: sessionid=..."`.

A browser page of another site cannot change data through the API: any request that changes data
must come from this API itself or from a site in `API_ALLOWED_ORIGINS`.

## Answers

Success: the data plus `"ok": true`. Failure: `{"ok": false, "error": "..."}` with a status:
400 bad input, 401 not logged in, 403 not allowed, 404 not found, 409 conflict (for example a
second review), 422 wrong type of value.

Ids in the JSON (`id`) are the same **encrypted ids** the website uses in its URLs. Pictures and
3D models are paths like `/media/products/...` (served by Django; the API serves them too while
`DEBUG=True`).

## Products

| Method and URL | Who | What |
|---|---|---|
| `GET /api/products` | anyone | list. `q`, `category` (slug, includes sub categories), `brand` (repeatable), `min_price`, `max_price`, `rating` (1-4), `in_stock`, `on_sale`, `sort` (newest, price_low, price_high, rating, discount), `offset`, `limit` (1-50, default 10) |
| `GET /api/products/search/filters` | anyone | categories, brands and sort options for a filter box |
| `GET /api/products/search/suggest?q=` | anyone | autocomplete (6 products) |
| `GET /api/products/{slug}` | anyone | one product: images, 3D model, SKU, stock, breadcrumbs, reviews, rating bars, related products |
| `GET /api/products/short/{code}` | anyone | the same, found by the short share code |
| `GET /api/products/wishlist` | logged in | my wishlist (`offset`, `limit`) |
| `POST /api/products/wishlist/{id}/toggle` | logged in | add or remove |
| `DELETE /api/products/wishlist/{id}` | logged in | remove (never adds) |
| `POST /api/products/{slug}/reviews` | customer who got the product | JSON `{"rating": 5, "comment": "..."}`; one review per product, final |
| `GET /api/products/manage` | admin | all products, also inactive (`q`, `offset`, `limit`) |
| `GET /api/products/manage/low-stock` | admin | low stock list |
| `POST /api/products/manage` | admin | add a product (form data) |
| `PUT /api/products/manage/{id}` | admin | change a product: **only the fields you send change** |
| `POST /api/products/manage/{id}/toggle` | admin | switch active / inactive |
| `DELETE /api/products/manage/{id}` | admin | delete (409 when it has orders: deactivate it instead) |
| `PATCH /api/products/review/{id}` | admin | change a review |
| `DELETE /api/products/review/{id}` | admin | delete a review |

### Add / change a product

Form data (multipart), the same fields as the admin page:
`name`, `category` (id), `brand` (id) or `new_brand`, `short_description`, `description`, `price`,
`discount_price`, `sku`, `stock`, `is_active`, `is_featured`, `model_3d` (.glb), `images` (several),
`primary_image`.
On change also: `remove_model`, `remove_images` (picture ids, repeatable), `remove_discount`, `no_brand`.

```
curl -X POST http://localhost:8001/api/products/manage \
  -H "Cookie: sessionid=XXXX" \
  -F name="Asus ROG" -F category=3 -F price=1500 -F stock=7 \
  -F images=@front.png -F images=@side.png -F model_3d=@laptop.glb
```

The checks (name, price, discount, SKU, picture and 3D file rules ...) are the admin page's own
functions, so both sides accept and refuse exactly the same things. Every change is written to the
audit log with the admin's name.

## Categories

| Method and URL | Who | What |
|---|---|---|
| `GET /api/categories` | anyone | active categories as a tree (sub categories inside) |
| `GET /api/categories/c/{slug}` | anyone | one category: breadcrumbs, sub categories, products (`offset`, `limit`) |
| `GET /api/categories/manage` | admin | all categories, also inactive |
| `POST /api/categories/manage` | admin | add (form data: `name`, `parent`, `description`, `is_active`, `image`) |
| `PUT /api/categories/manage/{key}` | admin | change: only the fields you send change (`no_parent` makes it a top category) |
| `POST /api/categories/manage/{key}/toggle` | admin | active / inactive |
| `DELETE /api/categories/manage/{key}` | admin | delete (409 when it has sub categories or products) |

## Cart

Visitors have a cart too: the first call gives them a session cookie, send it back on the next calls.

| Method and URL | What |
|---|---|
| `GET /api/cart` | lines, summary (subtotal, delivery, total), problems |
| `GET /api/cart/count` | number of items (for the badge) |
| `POST /api/cart/items` | `{"variant_id": 5, "quantity": 1}` |
| `PATCH /api/cart/items/{id}` | `{"quantity": 3}` (stock and the limit of 10 are checked) |
| `DELETE /api/cart/items/{id}` | remove a line |

## Accounts

| Method and URL | Who | What |
|---|---|---|
| `GET /api/accounts/me` | anyone | who am I (also tells "not logged in") |
| `POST /api/accounts/login` | anyone | `{"email","password"}`; sets the session cookie (failed tries go to the audit log) |
| `POST /api/accounts/register` | anyone | `{"name","email","password","confirm_password"}` |
| `POST /api/accounts/guest` | anyone | `{"email"}` guest session |
| `POST /api/accounts/logout` | logged in | ends the session |
| `PUT /api/accounts/profile` | logged in | change name / phone |
| `POST /api/accounts/password` | logged in | change password |
| `POST /api/accounts/guest/create-password` | guest | turn the guest into a normal user |
| `GET /api/accounts/dashboard` | admin | totals and latest orders |
| `GET /api/accounts/dashboard/sales?days=` | admin | sales per day |

The admin magic-link login stays on the website only.

## Orders

| Method and URL | Who | What |
|---|---|---|
| `GET /api/orders/checkout` | logged in / guest | cart, saved address, payment methods |
| `POST /api/orders/checkout` | logged in / guest | place the order (JSON address + `payment_method` `cod` or `stripe`; the value `stripe` means online payment, which is Razorpay in this project). Online payment: answer has `payment_url` (the website's Razorpay page), send the customer there |
| `GET /api/orders` | logged in | my orders (`status`) |
| `POST /api/orders/track` | anyone | `{"order_number","email"}`; the order can then be opened in this session |
| `GET /api/orders/{id}` | owner / tracked | one order |
| `POST /api/orders/{id}/cancel` | owner | cancel, stock returns (409 when too late) |
| `POST /api/orders/{id}/pay` | owner | payment link again (online payment) |
| `GET /api/orders/{id}/invoice` | owner / admin | PDF |
| `GET /api/orders/manage` | admin | list (`from`, `to`, `status`; no dates = today) |
| `GET /api/orders/manage/{id}` | admin | one order |
| `POST /api/orders/manage/{id}/status` | admin | `{"status": "confirmed"}` forward only, or cancel |
| `GET /api/orders/manage/report` | admin | daily report as JSON (`date`) |
| `GET /api/orders/manage/report/pdf` | admin | daily tally PDF |

* PDFs need WeasyPrint (as on the website); without it the answer is 503.
* After an online payment the customer returns to the **website** (`SITE_URL`, default
  `http://localhost:8000`). The Razorpay webhook stays in Django, so set it only once.
* Set `SITE_URL` in `.env` when the website is not on localhost:8000.

## How the code is arranged (one folder per Django app)

```
fastapi_service/
  main.py            starts Django, builds the API, error format, CORS
  deps.py            login (session cookie), idle logout, origin check, audit actor
  products/ categories/ cart/ accounts/ orders/
    routers.py       the URLs
    schemas.py       the JSON shapes (also the /docs page)
    services.py      the logic, using the Django models
  api_testcase.py    shared test setup
```
A new app = a new folder in the same layout and one `app.include_router(...)` line in `main.py`.

## Good to know

* Filtering and sorting of the list copy the rules of `products.views.product_list`. If you change
  those rules in Django, change `services.list_products` too. Everything else calls the Django code.
* Run uvicorn from the project folder (the one with `manage.py`), not from inside `fastapi_service`.
* Django still owns the database tables and migrations. The API never creates tables.
