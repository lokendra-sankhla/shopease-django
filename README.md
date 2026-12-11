# ShopEase

An online shop built with Django and PostgreSQL, with an optional FastAPI service that
serves the same data as JSON.

## Features
- Product catalogue with categories, brands, images and variants
- Customer reviews and wishlist
- Shopping cart with a quantity limit, free-delivery threshold and delivery fee
- Checkout and orders, with Razorpay payments (or a demo gateway for testing)
- PDF invoices (optional, needs WeasyPrint)
- Audit log of changes
- Background jobs: idle-session logout, session and cart cleanup, scheduled Excel catalogue export
- Separate admin host (`admin.localhost`) with an optional private login link
- Optional FastAPI service (`fastapi_service/`) that reads the same database

## Requirements
- Python 3.12+
- PostgreSQL 14+

## Installation

```bash
git clone <your-repo-url>
cd <repo-folder>

python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate

pip install -r requirements.txt
```

### 1. Create the database
```sql
CREATE DATABASE shopease;
```

### 2. Configure environment variables
```bash
cp .env.example .env
```
Edit `.env` and set real values. Generate the secrets with:

```bash
# SECRET_KEY
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"

# FERNET_KEY
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

> Keep `.env` private. Do not change `FERNET_KEY` after you have data, because ids
> encrypted with it will stop working.

### 3. Migrate and run
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```
The shop opens at http://localhost:8000/. The admin opens at http://admin.localhost:8000/
(set `ADMIN_HOST=127.0.0.1` in `.env` if your browser can't open `admin.localhost`).

### Background jobs
Jobs start with `runserver`. Set `JOBS_ENABLED=False` to switch them off, or run them on
their own with:
```bash
python manage.py run_jobs
python manage.py clean_sessions
python manage.py export_catalog
python manage.py cleanup_carts
```

### FastAPI service (optional)
See [fastapi_service/README.md](fastapi_service/README.md).

### Tests
```bash
python manage.py test
```

## Security notes
- Never commit `.env`, database dumps or the `media/` folder.
- Set `DEBUG=False` and your real hosts in `EXTRA_ALLOWED_HOSTS` in production.

## License
MIT. See [LICENSE](LICENSE).
