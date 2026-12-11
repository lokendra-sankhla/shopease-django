"""
The logic of the products API.

Nothing here is a new rule: it uses the same models and helpers as the Django
views (products/views.py and products/utils.py), so the website and the API
always agree. Filtering and sorting of the list mirror products.views.product_list;
the admin form checks and saving are the very same functions the admin pages use.
"""
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, ProtectedError, Q, When
from django.http import QueryDict
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils.datastructures import MultiValueDict

from categories.models import Category
from config.utils import decrypt_pk, encrypt_pk
from products.models import (
    Brand, Product, ProductVariant, Review, Wishlist, update_product_rating,
)
from products.utils import (
    apply_search, attach_extras, has_bought, to_decimal, visible_products,
)
from products.views import (
    SORT_FIELDS, SORT_OPTIONS, _check_product_form, _save_product, _wishlist_line,
)

from ..deps import ApiError

SUGGEST_LIMIT = 6
REVIEW_COMMENT_MAX = 1000


# =====================================================
# Turning models into plain dictionaries
# =====================================================

def _urls(product):
    page = reverse("product_detail", args=[product.slug])
    short = reverse("product_short", args=[product.short_code]) if product.short_code else None

    return page, short


def card(product, in_wishlist=None):
    """A product in a list."""
    image = product.main_image
    page_url, short_url = _urls(product)
    quick = product.quick_add_variant

    if in_wishlist is None:
        in_wishlist = bool(getattr(product, "in_wishlist", False))

    return {
        "id": getattr(product, "encrypted_pk", None) or encrypt_pk(product.pk),
        "slug": product.slug,
        "short_code": product.short_code,
        "name": product.name,
        "brand": product.brand.name if product.brand else "",
        "category": product.category.name,
        "category_slug": product.category.slug,
        "price": float(product.price),
        "selling_price": float(product.selling_price),
        "discount_percent": product.discount_percent,
        "rating": float(product.avg_rating),
        "review_count": product.review_count,
        "image": image.image.url if image else "",
        "is_3d": bool(product.model_3d),
        "stock": product.total_stock,
        "stock_status": product.stock_status,
        "quick_add_variant_id": quick.pk if quick else None,
        "is_featured": product.is_featured,
        "in_wishlist": in_wishlist,
        "page_url": page_url,
        "short_url": short_url,
    }


def _review(review, user_id):
    return {
        "id": encrypt_pk(review.pk),
        "user": review.user.name,
        "rating": review.rating,
        "comment": review.comment,
        "created_at": review.created_at,
        "mine": bool(user_id) and review.user_id == user_id,
    }


def _first_variant(product):
    return next((v for v in product.variants.all() if v.is_active), None)


def admin_row(product):
    variant = _first_variant(product)

    return {
        **card(product),
        "is_active": product.is_active,
        "sku": variant.sku if variant else "",
        "created_at": product.created_at,
    }


def _id_or_400(value, what="product"):
    pk = decrypt_pk(value)

    if pk is None:
        raise ApiError(400, f"Invalid {what} ID.")

    return pk


# =====================================================
# Public: list, filters, suggestions, detail
# =====================================================

def list_products(ctx, *, q="", category="", brands=(), min_price="", max_price="",
                  rating="", in_stock=False, on_sale=False, sort="newest",
                  offset=0, limit=10):
    products = visible_products()

    q = q.strip()
    products = apply_search(products, q)

    # Category includes its sub categories
    if category.strip():
        selected = Category.objects.filter(slug=category.strip(), is_active=True).first()

        if selected:
            products = products.filter(category_id__in=[selected.pk] + selected.get_descendant_ids())
        else:
            products = products.none()

    brands = [slug for slug in brands if slug]

    if brands:
        products = products.filter(brand__slug__in=brands)

    low = to_decimal(min_price)
    high = to_decimal(max_price)

    if low is not None:
        products = products.filter(final_price_db__gte=low)

    if high is not None:
        products = products.filter(final_price_db__lte=high)

    if rating in ("1", "2", "3", "4"):
        products = products.filter(avg_rating__gte=int(rating))

    if in_stock:
        products = products.filter(stock_db__gt=0)

    if on_sale:
        products = products.filter(discount_pct_db__gt=0)

    if sort not in SORT_FIELDS:
        sort = "newest"

    order = SORT_FIELDS[sort]

    # While searching, featured products come first
    if q:
        order = ("-is_featured",) + order

    products = products.order_by(*order)

    total = products.count()
    items = attach_extras(products[offset:offset + limit], ctx.request)

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(items) < total,
        "results": [card(product) for product in items],
    }


def filter_options():
    categories = Category.objects.filter(is_active=True).order_by("name")
    brands = (
        Brand.objects.filter(is_active=True, products__is_active=True)
        .distinct().order_by("name")
    )

    return {
        "categories": [
            {"id": c.pk, "name": c.name, "slug": c.slug, "parent_id": c.parent_id}
            for c in categories
        ],
        "brands": [{"id": b.pk, "name": b.name, "slug": b.slug} for b in brands],
        "sort_options": [{"value": value, "label": label} for value, label in SORT_OPTIONS],
    }


def suggest(text):
    text = text.strip()[:60]

    if len(text) < 2:
        return {"results": []}

    products = (
        apply_search(visible_products(), text)
        .annotate(starts=Case(
            When(name__istartswith=text, then=0),
            default=1,
            output_field=IntegerField(),
        ))
        .order_by("-is_featured", "starts", "-avg_rating", "name", "pk")[:SUGGEST_LIMIT]
    )

    results = []

    for product in products:
        image = product.main_image

        results.append({
            "name": product.name,
            "brand": product.brand.name if product.brand else "",
            "price": float(product.selling_price),
            "image": image.image.url if image else "",
            "is_3d": bool(product.model_3d),
            "url": reverse("product_detail", args=[product.slug]),
        })

    return {"results": results}


def _detail_queryset():
    return visible_products().prefetch_related("reviews__user")


def product_detail(ctx, *, slug=None, short_code=None):
    queryset = _detail_queryset()

    if short_code is not None:
        product = queryset.filter(short_code=short_code).first()
    else:
        product = queryset.filter(slug=slug).first()

    if product is None:
        raise ApiError(404, "Product not found.")

    # Hidden when any parent category is switched off
    ancestors = product.category.get_ancestors()

    if any(not parent.is_active for parent in ancestors):
        raise ApiError(404, "Product not found.")

    # Recently viewed (kept in the session, like on the website)
    if ctx.session.session_key:
        viewed = [pk for pk in ctx.session.get("recently_viewed", []) if pk != product.pk]
        ctx.session["recently_viewed"] = ([product.pk] + viewed)[:8]
        ctx.save_session()

    variant = _first_variant(product)
    cart_max = getattr(settings, "CART_MAX_QUANTITY", 10)
    max_quantity = max(1, min(variant.stock, cart_max)) if variant else 1

    reviews = list(product.reviews.all())
    counts = {number: 0 for number in range(1, 6)}

    for review in reviews:
        counts[review.rating] += 1

    rating_rows = [
        {
            "stars": number,
            "count": counts[number],
            "percent": int(counts[number] * 100 / len(reviews)) if reviews else 0,
        }
        for number in range(5, 0, -1)
    ]

    user_id = ctx.user_id
    in_wishlist = False
    my_review = None

    if user_id:
        in_wishlist = Wishlist.objects.filter(user_id=user_id, product=product).exists()

        if ctx.is_real_user:
            mine = next((r for r in reviews if r.user_id == user_id), None)
            my_review = _review(mine, user_id) if mine else None

    related = attach_extras(
        visible_products()
        .filter(category_id=product.category_id)
        .exclude(pk=product.pk)
        .order_by("-avg_rating", "-created_at")[:12],
        ctx.request,
    )

    return {
        **card(product, in_wishlist=in_wishlist),
        "short_description": product.short_description,
        "description": product.description,
        "model_3d": product.model_3d.url if product.model_3d else "",
        "images": [
            {"id": i.pk, "url": i.image.url, "is_primary": i.is_primary}
            for i in product.images.all()
        ],
        "variant_id": variant.pk if variant else None,
        "sku": variant.sku if variant else "",
        "max_quantity": max_quantity,
        "cart_max_quantity": cart_max,
        "low_stock_limit": getattr(settings, "LOW_STOCK_LIMIT", 5),
        "breadcrumbs": [
            {"id": c.pk, "name": c.name, "slug": c.slug}
            for c in ancestors + [product.category]
        ],
        "reviews": [_review(r, user_id) for r in reviews[:20]],
        "rating_rows": rating_rows,
        "my_review": my_review,
        "can_review": ctx.is_real_user and has_bought(user_id, product),
        "related": [card(p) for p in related],
    }


# =====================================================
# Reviews
# =====================================================

def _check_review(rating, comment):
    comment = (comment or "").strip()

    if rating not in (1, 2, 3, 4, 5):
        raise ApiError(400, "Please select a rating from 1 to 5.")

    if len(comment) > REVIEW_COMMENT_MAX:
        raise ApiError(400, "Review cannot exceed 1000 characters.")

    return comment


def submit_review(ctx, slug, rating, comment):
    product = Product.objects.filter(slug=slug, is_active=True).first()

    if product is None:
        raise ApiError(404, "Product not found.")

    if not ctx.is_real_user:
        raise ApiError(403, "Please create an account to write a review.")

    if not has_bought(ctx.user_id, product):
        raise ApiError(403, "You can review a product after your order with it is delivered.")

    comment = _check_review(rating, comment)

    # One review per customer, final: it cannot be changed afterwards
    if Review.objects.filter(product=product, user_id=ctx.user_id).exists():
        raise ApiError(409, "You have already reviewed this product. A review cannot be edited.")

    try:
        review = Review.objects.create(
            product=product, user_id=ctx.user_id, rating=rating, comment=comment,
        )
    except IntegrityError:
        raise ApiError(409, "You have already reviewed this product. A review cannot be edited.")

    update_product_rating(product)
    product.refresh_from_db()

    return {
        "message": "Thank you! Your review was submitted.",
        "review": _review(Review.objects.select_related("user").get(pk=review.pk), ctx.user_id),
        "rating": float(product.avg_rating),
        "review_count": product.review_count,
    }


def edit_review(ctx, review_enc, rating, comment):
    review = Review.objects.select_related("user", "product").filter(
        pk=_id_or_400(review_enc, "review")
    ).first()

    if review is None:
        raise ApiError(404, "Review not found.")

    comment = _check_review(rating, comment)

    review.rating = rating
    review.comment = comment
    review.save()

    update_product_rating(review.product)
    review.product.refresh_from_db()

    return {
        "message": "Review updated.",
        "review": _review(review, ctx.user_id),
        "rating": float(review.product.avg_rating),
        "review_count": review.product.review_count,
    }


def delete_review(ctx, review_enc):
    review = Review.objects.select_related("product").filter(
        pk=_id_or_400(review_enc, "review")
    ).first()

    if review is None:
        raise ApiError(404, "Review not found.")

    product = review.product
    review.delete()

    update_product_rating(product)
    product.refresh_from_db()

    return {
        "message": "Review deleted.",
        "rating": float(product.avg_rating),
        "review_count": product.review_count,
    }


# =====================================================
# Wishlist
# =====================================================

def wishlist_list(ctx, offset, limit):
    items = (
        Wishlist.objects.filter(user_id=ctx.user_id, product__is_active=True)
        .select_related("product__category", "product__brand")
        .prefetch_related("product__images", "product__variants")
    )

    lines = [line for line in (_wishlist_line(item) for item in items) if line]
    page = lines[offset:offset + limit]

    return {
        "total": len(lines),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(lines),
        "results": [
            {
                "product": card(line["product"], in_wishlist=True),
                "sku": line["variant"].sku,
                "stock": line["variant"].stock,
                "unit_price": float(line["unit_price"]),
                "mrp": float(line["mrp"]),
                "available": line["available"],
                "reason": line["reason"],
            }
            for line in page
        ],
    }


def wishlist_toggle(ctx, product_enc):
    product = Product.objects.filter(pk=_id_or_400(product_enc), is_active=True).first()

    if product is None:
        raise ApiError(404, "Product not found.")

    item = Wishlist.objects.filter(user_id=ctx.user_id, product=product)

    if item.exists():
        item.delete()
        return {"in_wishlist": False}

    Wishlist.objects.create(user_id=ctx.user_id, product=product)

    return {"in_wishlist": True}


def wishlist_remove(ctx, product_enc):
    """Safe to repeat: it never adds."""
    Wishlist.objects.filter(user_id=ctx.user_id, product_id=_id_or_400(product_enc)).delete()

    return {
        "remaining": Wishlist.objects.filter(user_id=ctx.user_id, product__is_active=True).count()
    }


# =====================================================
# Admin
# =====================================================

TEXT_FIELDS = (
    "name", "category", "brand", "new_brand", "short_description", "description",
    "price", "discount_price", "sku", "stock",
)


class _FormShim:
    """The two things the admin form check reads from a request."""

    def __init__(self, post, files):
        self.POST = post
        self.FILES = files


def _django_file(upload):
    """FastAPI upload -> Django uploaded file (so the same checks and saving work)."""
    if upload is None or not upload.filename:
        return None

    return SimpleUploadedFile(
        upload.filename, upload.file.read(), content_type=upload.content_type or "",
    )


def _current_values(product):
    """The values of the edit form of a product (what the admin page shows first)."""
    if product is None:
        return {
            "name": "", "category": "", "brand": "", "new_brand": "",
            "short_description": "", "description": "", "price": "",
            "discount_price": "", "sku": "", "stock": "0",
            "is_active": True, "is_featured": False,
        }

    variant = product.variants.filter(is_active=True).first()

    return {
        "name": product.name,
        "category": str(product.category_id),
        "brand": str(product.brand_id or ""),
        "new_brand": "",
        "short_description": product.short_description,
        "description": product.description,
        "price": str(product.price),
        "discount_price": "" if product.discount_price is None else str(product.discount_price),
        "sku": variant.sku if variant else "",
        "stock": str(variant.stock if variant else 0),
        "is_active": product.is_active,
        "is_featured": product.is_featured,
    }


def save_product(product, sent, *, is_active, is_featured, model_3d, images,
                 remove_model, remove_images, primary_image,
                 remove_discount=False, no_brand=False):
    """
    Add (product is None) or change a product.
    `sent` has the text fields; a field that was not sent keeps its current value.
    """
    values = _current_values(product)

    for key in TEXT_FIELDS:
        if sent.get(key) is not None:
            values[key] = sent[key]

    # An empty form field counts as "not sent", so clearing needs its own switch
    if remove_discount:
        values["discount_price"] = ""

    if no_brand:
        values["brand"] = ""

    if is_active is not None:
        values["is_active"] = is_active

    if is_featured is not None:
        values["is_featured"] = is_featured

    post = QueryDict("", mutable=True)

    for key in TEXT_FIELDS:
        post[key] = values[key]

    if values["is_active"]:
        post["is_active"] = "on"

    if values["is_featured"]:
        post["is_featured"] = "on"

    if remove_model:
        post["remove_model"] = "on"

    for image_id in remove_images:
        post.appendlist("remove_images", str(image_id))

    if primary_image is not None:
        post["primary_image"] = str(primary_image)

    files = MultiValueDict()
    model_file = _django_file(model_3d)

    if model_file is not None:
        files["model_3d"] = model_file

    image_files = [f for f in (_django_file(i) for i in images) if f is not None]

    if image_files:
        files.setlist("images", image_files)

    shim = _FormShim(post, files)

    # The very same checks and saving as the admin pages
    error, cleaned = _check_product_form(shim, product)

    if error:
        raise ApiError(400, error)

    try:
        saved = _save_product(shim, product, cleaned)
    except IntegrityError:
        raise ApiError(409, "Could not save. This SKU is already in use.")

    return admin_row(
        Product.objects.select_related("category", "brand")
        .prefetch_related("images", "variants")
        .get(pk=saved.pk)
    )


def get_product_or_404(product_enc):
    product = Product.objects.filter(pk=_id_or_400(product_enc)).first()

    if product is None:
        raise ApiError(404, "Product not found.")

    return product


def admin_list(offset, limit, q=""):
    products = (
        Product.objects.select_related("category", "brand")
        .prefetch_related("images", "variants")
        .order_by("-created_at", "-pk")
    )

    q = q.strip()

    if q:
        products = products.filter(
            Q(name__icontains=q) | Q(variants__sku__icontains=q)
        ).distinct()

    total = products.count()
    page = list(products[offset:offset + limit])

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < total,
        "results": [admin_row(product) for product in page],
    }


def low_stock():
    limit = getattr(settings, "LOW_STOCK_LIMIT", 5)

    variants = (
        ProductVariant.objects.filter(is_active=True, stock__lte=limit, product__is_active=True)
        .select_related("product")
        .order_by("stock", "product__name")
    )

    return {
        "limit": limit,
        "results": [
            {
                "product_id": encrypt_pk(v.product_id),
                "name": v.product.name,
                "sku": v.sku,
                "stock": v.stock,
            }
            for v in variants
        ],
    }


def toggle_product(product_enc):
    product = get_product_or_404(product_enc)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])

    return {"is_active": product.is_active}


def delete_product(product_enc):
    product = get_product_or_404(product_enc)

    # Remember the files, delete the rows first: when the product is protected by
    # an order the delete fails and nothing (files included) has been removed yet.
    files = [product.model_3d] if product.model_3d else []
    files += [image.image for image in product.images.all()]

    try:
        with transaction.atomic():
            product.delete()

    except ProtectedError:
        raise ApiError(409, "This product has orders and cannot be deleted. Deactivate it instead.")

    for file in files:
        file.delete(save=False)

    return {"message": "Product deleted successfully."}
