import csv
import io
import os
import re
import zipfile
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, ProtectedError, Q, When
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_POST
from . import api_views
from .models import (
    Brand, Product, ProductImage, ProductVariant, Review, Wishlist,
    generate_sku, update_product_rating,
)
from .utils import (
    apply_search, attach_extras, cards_response, get_recently_viewed, load_more_chunk,
    LOAD_LIMIT, has_bought, star_icons, to_decimal, visible_products,
)
from accounts.decorators import admin_required, login_required
from categories.models import Category
from categories.utils import get_category_choices
from config.data_source import use_api
from config.utils import check_image_file, decrypt_pk, encrypt_pk

MAX_IMAGES = 8          # pictures per product (the 3D model is separate)
MAX_PRICE = Decimal("99999999.99")
MAX_CSV_SIZE = 2 * 1024 * 1024      # 2 MB
MAX_CSV_ROWS = 1000

SORT_OPTIONS = [
    ("newest", "Newest first"),
    ("price_low", "Price: low to high"),
    ("price_high", "Price: high to low"),
    ("rating", "Top rated"),
    ("discount", "Biggest discount"),
]

SORT_FIELDS = {
    "newest": ("-created_at", "-pk"),
    "price_low": ("final_price_db", "pk"),
    "price_high": ("-final_price_db", "pk"),
    "rating": ("-avg_rating", "-review_count", "pk"),
    "discount": ("-discount_pct_db", "pk"),
}


def _is_real_user(request):
    """Logged in and not a guest."""
    return bool(request.session.get("user_id")) and not request.session.get("is_guest")


# =====================================================
# PUBLIC PAGES
# =====================================================

@use_api(api_views.product_list)
def product_list(request):
    products = visible_products()

    q = request.GET.get("q", "").strip()
    category_slug = request.GET.get("category", "").strip()
    brand_slugs = [slug for slug in request.GET.getlist("brand") if slug]
    min_price = to_decimal(request.GET.get("min_price", ""))
    max_price = to_decimal(request.GET.get("max_price", ""))
    rating = request.GET.get("rating", "").strip()
    in_stock = request.GET.get("in_stock") == "1"
    on_sale = request.GET.get("on_sale") == "1"
    sort = request.GET.get("sort", "newest")

    # ---------- Search ----------
    # Every word must match the name, brand, category or a SKU
    products = apply_search(products, q)

    # ---------- Category (includes its subcategories) ----------
    selected_category = None

    if category_slug:
        selected_category = Category.objects.filter(slug=category_slug, is_active=True).first()

        if selected_category:
            ids = [selected_category.pk] + selected_category.get_descendant_ids()
            products = products.filter(category_id__in=ids)
        else:
            products = products.none()

    # ---------- Brand ----------
    if brand_slugs:
        products = products.filter(brand__slug__in=brand_slugs)

    # ---------- Price ----------
    if min_price is not None:
        products = products.filter(final_price_db__gte=min_price)

    if max_price is not None:
        products = products.filter(final_price_db__lte=max_price)

    # ---------- Rating (4 means 4 stars and up) ----------
    if rating in ("1", "2", "3", "4"):
        products = products.filter(avg_rating__gte=int(rating))

    # ---------- Stock and sale ----------
    if in_stock:
        products = products.filter(stock_db__gt=0)

    if on_sale:
        products = products.filter(discount_pct_db__gt=0)

    # ---------- Sorting ----------
    if sort not in SORT_FIELDS:
        sort = "newest"

    order = SORT_FIELDS[sort]

    # While searching, featured products always come first
    # (the selected sort still orders products inside each group)
    if q:
        order = ("-is_featured",) + order

    products = products.order_by(*order)

    # ---------- First 10 products (Load more gives the next 10) ----------
    items, total_count, has_more = load_more_chunk(request, products)

    if request.GET.get("ajax") == "1":
        return cards_response(request, items, has_more)

    # Filters stay in the Load more button
    params = request.GET.copy()
    params.pop("ajax", None)
    params.pop("offset", None)

    brands = (
        Brand.objects.filter(is_active=True, products__is_active=True)
        .distinct()
        .order_by("name")
    )

    return render(request, "products/product_list.html", {
        "products": items,
        "has_more": has_more,
        "total_count": total_count,
        "query_string": params.urlencode(),
        "categories": get_category_choices(only_active=True),
        "brands": brands,
        "selected_category": selected_category,
        "q": q,
        "category_slug": category_slug,
        "selected_brands": brand_slugs,
        "min_price": request.GET.get("min_price", "").strip(),
        "max_price": request.GET.get("max_price", "").strip(),
        "rating": rating,
        "in_stock": in_stock,
        "on_sale": on_sale,
        "sort": sort,
        "sort_options": SORT_OPTIONS,
        "active_filters": sum([
            bool(category_slug),
            bool(brand_slugs),
            min_price is not None or max_price is not None,
            rating in ("1", "2", "3", "4"),
            in_stock,
            on_sale,
        ]),
    })


def short_link(request, code):
    """
    The short share link /p/<code>/ goes to the product page.
    A temporary redirect, so it still works when the product is renamed.
    """
    product = (
        Product.objects
        .filter(short_code=code, is_active=True, category__is_active=True)
        .only("slug")
        .first()
    )

    if product is None:
        raise Http404("Product not found")

    return redirect("product_detail", slug=product.slug)


SUGGEST_LIMIT = 6


@use_api(api_views.search_suggest, notice=False)
def search_suggest(request):
    """Autocomplete: up to 6 products for the text typed in a search box."""
    text = request.GET.get("q", "").strip()[:60]

    if len(text) < 2:
        return JsonResponse({"results": []})

    products = (
        apply_search(visible_products(), text)
        # Names that start with the text come first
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

    return JsonResponse({"results": results})


@use_api(api_views.product_detail)
def product_detail(request, slug):
    product = get_object_or_404(
        visible_products().prefetch_related("reviews__user"),
        slug=slug,
    )

    # Hide the product when any parent category is inactive
    breadcrumbs = product.category.get_ancestors()

    for parent in breadcrumbs:
        if not parent.is_active:
            raise Http404("Product not found")

    # ---------- Recently viewed (kept in the session) ----------
    viewed = [pk for pk in request.session.get("recently_viewed", []) if pk != product.pk]
    request.session["recently_viewed"] = ([product.pk] + viewed)[:8]

    # ---------- The one variant (holds SKU and stock) ----------
    variant = next((v for v in product.variants.all() if v.is_active), None)
    cart_max = getattr(settings, "CART_MAX_QUANTITY", 10)
    max_quantity = max(1, min(variant.stock, cart_max)) if variant else 1

    # ---------- Reviews ----------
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

    for review in reviews:
        review.stars = star_icons(review.rating)
        review.encrypted_pk = encrypt_pk(review.pk)

    user_id = request.session.get("user_id")
    my_review = None
    wishlisted = False

    if user_id:
        wishlisted = Wishlist.objects.filter(user_id=user_id, product=product).exists()

        # Guests don't have reviews of their own (only a real account can review)
        if _is_real_user(request):
            my_review = next((review for review in reviews if review.user_id == user_id), None)

    # ---------- Related products ----------
    related = attach_extras(
        visible_products()
        .filter(category_id=product.category_id)
        .exclude(pk=product.pk)
        .order_by("-avg_rating", "-created_at")[:12],
        request,
    )

    product.encrypted_pk = encrypt_pk(product.pk)
    product.stars = star_icons(product.avg_rating)

    return render(request, "products/product_detail.html", {
        "product": product,
        "breadcrumbs": breadcrumbs,
        "images": list(product.images.all()),
        "variant": variant,
        "max_quantity": max_quantity,
        "reviews": reviews[:20],
        "rating_rows": rating_rows,
        "my_review": my_review,
        "wishlisted": wishlisted,
        "related": related,
        "recently_viewed": get_recently_viewed(request, exclude_pk=product.pk),
        "can_review": _is_real_user(request) and has_bought(user_id, product),
        "can_review_hint": _is_real_user(request),
        "low_stock_limit": getattr(settings, "LOW_STOCK_LIMIT", 5),
        "cart_max_quantity": getattr(settings, "CART_MAX_QUANTITY", 10),
    })


# =====================================================
# REVIEWS
# =====================================================

@require_POST
@login_required
def submit_review(request, slug):
    product = get_object_or_404(Product, slug=slug, is_active=True)

    # Where to go afterwards: My Orders or the order page when the review was written there
    back_to = request.POST.get("back")
    order_enc = request.POST.get("order", "").strip()

    if back_to == "orders":
        back = redirect("my_orders")
    elif back_to == "order" and order_enc and "/" not in order_enc:
        back = redirect("order_detail", pk=order_enc)
    else:
        back = redirect("product_detail", slug=slug)

    if not _is_real_user(request):
        messages.error(request, "Please create an account to write a review.")
        return back

    # Only customers whose order with this product was delivered can review it
    if not has_bought(request.session["user_id"], product):
        messages.error(request, "You can review a product after your order with it is delivered.")
        return back

    rating = request.POST.get("rating", "").strip()
    comment = request.POST.get("comment", "").strip()

    if rating not in ("1", "2", "3", "4", "5"):
        messages.error(request, "Please select a rating from 1 to 5.")
        return back

    if len(comment) > 1000:
        messages.error(request, "Review cannot exceed 1000 characters.")
        return back

    # One review per customer, final: once it is submitted it cannot be changed
    if Review.objects.filter(product=product, user_id=request.session["user_id"]).exists():
        messages.error(request, "You have already reviewed this product. A review cannot be edited.")
        return back

    Review.objects.create(
        product=product,
        user_id=request.session["user_id"],
        rating=int(rating),
        comment=comment,
    )

    update_product_rating(product)

    messages.success(request, "Thank you! Your review was submitted.")
    return back


@require_POST
@login_required
def edit_review(request, pk):
    """Only an admin can change a review (the customer who wrote it cannot)."""
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid review ID.")
        return redirect("product_list")

    review = get_object_or_404(Review, pk=pk)
    back = redirect("product_detail", slug=review.product.slug)

    if request.session.get("role") != "admin":
        messages.error(request, "A review cannot be edited.")
        return back

    rating = request.POST.get("rating", "").strip()
    comment = request.POST.get("comment", "").strip()

    if rating not in ("1", "2", "3", "4", "5"):
        messages.error(request, "Please select a rating from 1 to 5.")
        return back

    if len(comment) > 1000:
        messages.error(request, "Review cannot exceed 1000 characters.")
        return back

    review.rating = int(rating)
    review.comment = comment
    review.save()

    update_product_rating(review.product)

    messages.success(request, "Review updated.")
    return back


@require_POST
@login_required
def delete_review(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid review ID.")
        return redirect("product_list")

    review = get_object_or_404(Review, pk=pk)

    # Customers cannot delete their review; only an admin can
    if request.session.get("role") != "admin":
        messages.error(request, "A review cannot be deleted.")
        return redirect("product_detail", slug=review.product.slug)

    product = review.product
    review.delete()

    update_product_rating(product)

    messages.success(request, "Review deleted.", extra_tags="delete")
    return redirect("product_detail", slug=product.slug)


# =====================================================
# WISHLIST
# =====================================================

def _wishlist_line(item):
    """One row of the wishlist page: the product, its (single) option, price and whether it can be bought."""
    product = item.product
    variants = list(product.variants.all())

    if not variants:
        return None

    # Every product has one hidden option that holds the SKU and the stock
    variant = next((v for v in variants if v.is_active), variants[0])

    available = variant.is_active and variant.stock > 0 and product.category.is_active

    if available:
        reason = ""
    elif variant.is_active and product.category.is_active:
        reason = "Out of stock"
    else:
        reason = "No longer available"

    return {
        "product": product,
        "product_enc": encrypt_pk(product.pk),
        "variant": variant,
        "image": product.main_image,
        "unit_price": variant.selling_price,
        "mrp": variant.mrp,
        "available": available,
        "reason": reason,
    }


@login_required
def wishlist_list(request):
    items = (
        Wishlist.objects.filter(user_id=request.session["user_id"], product__is_active=True)
        .select_related("product__category", "product__brand")
        .prefetch_related("product__images", "product__variants")
    )

    all_lines = [line for line in (_wishlist_line(item) for item in items) if line]

    # The first 10 rows, or (AJAX, ?ajax=1&offset=N) the next 10 after the N shown
    offset = 0

    if request.GET.get("ajax") == "1":
        text = request.GET.get("offset", "0")
        offset = int(text) if text.isdigit() else 0

    lines = all_lines[offset:offset + LOAD_LIMIT]
    has_more = offset + len(lines) < len(all_lines)

    if request.GET.get("ajax") == "1":
        html = render_to_string("products/_wishlist_lines.html", {"lines": lines}, request=request)

        return JsonResponse({"ok": True, "html": html, "has_more": has_more})

    return render(request, "products/wishlist.html", {
        "lines": lines,
        "has_more": has_more,
    })


@require_POST
def remove_from_wishlist(request, pk):
    """Take a product out of the wishlist. Safe to repeat (it never adds)."""
    if not request.session.get("user_id"):
        return JsonResponse(
            {"ok": False, "error": "Please login to use the wishlist."},
            status=403,
        )

    pk = decrypt_pk(pk)

    if pk is None:
        return JsonResponse({"ok": False, "error": "Invalid product ID."}, status=400)

    Wishlist.objects.filter(user_id=request.session["user_id"], product_id=pk).delete()

    remaining = Wishlist.objects.filter(
        user_id=request.session["user_id"], product__is_active=True
    ).count()

    return JsonResponse({"ok": True, "remaining": remaining})


@require_POST
def toggle_wishlist(request, pk):
    if not request.session.get("user_id"):
        return JsonResponse(
            {"ok": False, "error": "Please login to use the wishlist."},
            status=403,
        )

    pk = decrypt_pk(pk)

    if pk is None:
        return JsonResponse({"ok": False, "error": "Invalid product ID."}, status=400)

    product = get_object_or_404(Product, pk=pk, is_active=True)

    item = Wishlist.objects.filter(user_id=request.session["user_id"], product=product)

    if item.exists():
        item.delete()
        in_wishlist = False
    else:
        Wishlist.objects.create(user_id=request.session["user_id"], product=product)
        in_wishlist = True

    return JsonResponse({"ok": True, "in_wishlist": in_wishlist})


# =====================================================
# ADMIN: FORM HELPERS
# =====================================================

def _check_stock_and_sku(request, product):
    """
    Every product has exactly one hidden variant that holds the SKU and the stock.
    Returns (error, {"id", "sku", "stock"}).
    """
    sku = request.POST.get("sku", "").strip().upper()
    stock_text = request.POST.get("stock", "").strip() or "0"

    variant = product.variants.filter(is_active=True).first() if product else None

    if sku:
        if not re.match(r"^[A-Z0-9_-]{1,50}$", sku):
            return "SKU can only have letters, numbers, '-' and '_' (up to 50 characters).", None

        others = ProductVariant.objects.filter(sku=sku)

        if variant:
            others = others.exclude(pk=variant.pk)

        if others.exists():
            return f"SKU {sku} already belongs to another product.", None

    elif variant:
        sku = variant.sku
    else:
        sku = generate_sku()

    if not stock_text.isdigit() or int(stock_text) > 1000000:
        return "Stock must be a whole number (0 to 1000000).", None

    return None, {
        "id": variant.pk if variant else None,
        "sku": sku,
        "stock": int(stock_text),
    }


def _check_model_file(uploaded):
    """The uploaded 3D model must be a real .glb file within the size limit."""
    if uploaded is None:
        return None

    max_mb = getattr(settings, "MAX_MODEL_MB", 50)

    if not uploaded.name.lower().endswith(".glb"):
        return "The 3D model must be a .glb file."

    if uploaded.size > max_mb * 1024 * 1024:
        return f"The 3D model is larger than {max_mb} MB."

    # Every .glb file starts with the 4 letters "glTF"
    header = uploaded.read(4)
    uploaded.seek(0)

    if header != b"glTF":
        return "This is not a valid .glb file."

    return None


def _check_product_form(request, product=None):
    """
    Check the add / edit product form.
    Returns (error, cleaned). cleaned is a dict when there is no error.
    """
    name = request.POST.get("name", "").strip()
    category_id = request.POST.get("category", "").strip()
    brand_id = request.POST.get("brand", "").strip()
    new_brand = request.POST.get("new_brand", "").strip()
    short_description = request.POST.get("short_description", "").strip()
    description = request.POST.get("description", "").strip()
    price = to_decimal(request.POST.get("price", ""))
    discount_text = request.POST.get("discount_price", "").strip()

    # ---------- Name ----------
    if not name:
        return "Product name is required.", None

    if len(name) > 200:
        return "Product name cannot exceed 200 characters.", None

    # ---------- Category ----------
    category = None

    if category_id.isdigit():
        category = Category.objects.filter(pk=category_id).first()

    if category is None:
        return "Please select a category.", None

    duplicates = Product.objects.filter(category=category, name__iexact=name)

    if product is not None:
        duplicates = duplicates.exclude(pk=product.pk)

    if duplicates.exists():
        return "A product with this name already exists in this category.", None

    # ---------- Brand ----------
    brand = None

    if new_brand:
        if len(new_brand) > 100:
            return "Brand name cannot exceed 100 characters.", None
    elif brand_id:
        brand = Brand.objects.filter(pk=brand_id).first() if brand_id.isdigit() else None

        if brand is None:
            return "Please select a valid brand.", None

    # ---------- Descriptions ----------
    if len(short_description) > 255:
        return "Short description cannot exceed 255 characters.", None

    # ---------- Price ----------
    if price is None or price <= 0 or price > MAX_PRICE:
        return "Price must be a number greater than 0.", None

    discount_price = None

    if discount_text:
        discount_price = to_decimal(discount_text)

        if discount_price is None or discount_price <= 0:
            return "Discount price must be a number greater than 0.", None

        if discount_price >= price:
            return "Discount price must be lower than the price.", None

    # ---------- Stock and SKU ----------
    error, stock_sku = _check_stock_and_sku(request, product)

    if error:
        return error, None

    # ---------- 3D model (optional, one) ----------
    new_model = request.FILES.get("model_3d")
    error = _check_model_file(new_model)

    if error:
        return error, None

    # ---------- Pictures (optional, several; the first one is used on cards and the cart) ----------
    new_images = request.FILES.getlist("images")

    existing_ids = set(product.images.values_list("pk", flat=True)) if product is not None else set()

    remove_ids = {
        int(value) for value in request.POST.getlist("remove_images")
        if value.isdigit() and int(value) in existing_ids
    }

    if len(existing_ids - remove_ids) + len(new_images) > MAX_IMAGES:
        return f"A product can have at most {MAX_IMAGES} pictures.", None

    for new_image in new_images:
        image_error = check_image_file(new_image)

        if image_error:
            return f"{new_image.name}: {image_error}", None

    primary_text = request.POST.get("primary_image", "")
    primary_id = int(primary_text) if primary_text.isdigit() else None

    return None, {
        "name": name,
        "category": category,
        "brand": brand,
        "new_brand": new_brand,
        "short_description": short_description,
        "description": description,
        "price": price,
        "discount_price": discount_price,
        "is_active": request.POST.get("is_active") == "on",
        "is_featured": request.POST.get("is_featured") == "on",
        "stock_sku": stock_sku,
        "new_model": new_model,
        "remove_model": request.POST.get("remove_model") == "on",
        "new_images": new_images,
        "remove_images": remove_ids,
        "primary_image": primary_id,
    }


def _save_product(request, product, cleaned):
    """
    Save a checked product form (product, variants and images).
    product is None while adding. Returns the saved product.
    """
    with transaction.atomic():

        # ---------- Brand ----------
        brand = cleaned["brand"]

        if cleaned["new_brand"]:
            brand = Brand.objects.filter(name__iexact=cleaned["new_brand"]).first()

            if brand is None:
                brand = Brand.objects.create(name=cleaned["new_brand"])

        # ---------- Product ----------
        if product is None:
            product = Product()

        product.name = cleaned["name"]
        product.category = cleaned["category"]
        product.brand = brand
        product.short_description = cleaned["short_description"]
        product.description = cleaned["description"]
        product.price = cleaned["price"]
        product.discount_price = cleaned["discount_price"]
        product.is_active = cleaned["is_active"]
        product.is_featured = cleaned["is_featured"]

        # ---------- 3D model ----------
        if (cleaned["remove_model"] or cleaned["new_model"]) and product.model_3d:
            product.model_3d.delete(save=False)     # remove the old file too

        if cleaned["new_model"]:
            product.model_3d = cleaned["new_model"]

        product.save()

        # ---------- The one hidden variant (SKU + stock) ----------
        row = cleaned["stock_sku"]

        # Older products may still have several variants: keep one, drop the rest
        extra = product.variants.all()

        if row["id"]:
            extra = extra.exclude(pk=row["id"])

        for variant in extra:
            try:
                with transaction.atomic():
                    variant.delete()
            except ProtectedError:
                # Used by an order: only switch it off
                variant.is_active = False
                variant.save(update_fields=["is_active"])

        if row["id"]:
            variant = ProductVariant.objects.get(pk=row["id"], product=product)
        else:
            variant = ProductVariant(product=product)

        variant.sku = row["sku"]
        variant.stock = row["stock"]
        variant.is_active = True
        variant.save()

        # ---------- Pictures ----------
        for image in product.images.filter(pk__in=cleaned["remove_images"]):
            image.image.delete(save=False)
            image.delete()

        order = product.images.count()

        for new_image in cleaned["new_images"]:
            ProductImage.objects.create(product=product, image=new_image, sort_order=order)
            order += 1

        # Exactly one primary picture (the one on cards and in the cart):
        # the one chosen in the form, else the one it already had, else the first
        images = list(product.images.order_by("sort_order", "pk"))

        if images:
            chosen = next((i for i in images if i.pk == cleaned["primary_image"]), None)

            if chosen is None:
                chosen = next((i for i in images if i.is_primary), images[0])

            for image in images:
                wanted = image.pk == chosen.pk

                if image.is_primary != wanted:
                    image.is_primary = wanted
                    image.save(update_fields=["is_primary"])

    return product


def _product_form_page(request, product=None):
    """The add / edit product page (product is None while adding)."""
    title = "Add Product" if product is None else "Edit Product"

    def show_form(error=None, data=None):
        return render(request, "products/product_form.html", {
            "title": title,
            "product": product,
            "error": error,
            "data": data,
            "categories": get_category_choices(),
            "brands": Brand.objects.all(),
            "images": list(product.images.all()) if product else [],
            "max_images": MAX_IMAGES,
            "max_model_mb": getattr(settings, "MAX_MODEL_MB", 50),
        })

    if request.method == "POST":

        error, cleaned = _check_product_form(request, product)

        if error:
            return show_form(error, request.POST)

        try:
            _save_product(request, product, cleaned)
        except IntegrityError:
            # Another admin saved the same SKU a moment ago
            return show_form("Could not save. This SKU is already in use.", request.POST)

        messages.success(
            request,
            "Product added successfully." if product is None else "Product updated successfully.",
        )
        return redirect("manage_products")

    # ---------- First visit ----------
    if product is None:
        return show_form(data={"is_active": "on", "stock": "0"})

    variant = product.variants.filter(is_active=True).first()

    return show_form(data={
        "name": product.name,
        "category": product.category_id,
        "brand": product.brand_id,
        "short_description": product.short_description,
        "description": product.description,
        "price": product.price,
        "discount_price": product.discount_price if product.discount_price is not None else "",
        "is_active": "on" if product.is_active else "",
        "is_featured": "on" if product.is_featured else "",
        "sku": variant.sku if variant else "",
        "stock": variant.stock if variant else 0,
    })


# =====================================================
# ADMIN PAGES
# =====================================================

@admin_required
def manage_products(request):
    products = list(
        Product.objects.select_related("category", "brand")
        .prefetch_related("images", "variants")
        .order_by("-created_at", "-pk")
    )

    for product in products:
        product.encrypted_pk = encrypt_pk(product.pk)

    return render(request, "products/manage_products.html", {
        "products": products,
        "low_stock_limit": getattr(settings, "LOW_STOCK_LIMIT", 5),
    })


@admin_required
def add_product(request):
    return _product_form_page(request)


@admin_required
def edit_product(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid product ID.")
        return redirect("manage_products")

    product = get_object_or_404(Product, pk=pk)

    return _product_form_page(request, product)


@require_POST
@admin_required
def toggle_product(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        return JsonResponse({"ok": False, "error": "Invalid product ID."}, status=400)

    product = get_object_or_404(Product, pk=pk)

    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])

    return JsonResponse({"ok": True, "is_active": product.is_active})


@require_POST
@admin_required
def delete_product(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid product ID.")
        return redirect("manage_products")

    product = get_object_or_404(Product, pk=pk)

    try:
        with transaction.atomic():
            if product.model_3d:
                product.model_3d.delete(save=False)

            for image in product.images.all():
                image.image.delete(save=False)

            product.delete()

    except ProtectedError:
        messages.error(
            request,
            "This product has orders and cannot be deleted. Deactivate it instead."
        )

    else:
        messages.success(request, "Product deleted successfully.", extra_tags="delete")

    return redirect("manage_products")


@admin_required
def low_stock(request):
    limit = getattr(settings, "LOW_STOCK_LIMIT", 5)

    variants = (
        ProductVariant.objects.filter(is_active=True, stock__lte=limit, product__is_active=True)
        .select_related("product")
        .order_by("stock", "product__name")
    )

    variants = list(variants)

    for variant in variants:
        variant.product_encrypted_pk = encrypt_pk(variant.product_id)

    return render(request, "products/low_stock.html", {
        "variants": variants,
        "limit": limit,
    })


# =====================================================
# ADMIN: BULK IMPORT
# =====================================================

CSV_COLUMNS = [
    "name", "category_slug", "brand", "price", "discount_price",
    "short_description", "description", "sku", "size", "color",
    "stock", "extra_price", "is_active", "is_featured", "images",
]

CSV_REQUIRED = ["name", "category_slug", "price", "sku", "stock"]

# Images for the import come as one ZIP and/or several loose files.
# The "images" column lists their file names, separated by "|".
MAX_IMAGE_ZIP_SIZE = 50 * 1024 * 1024       # the uploaded ZIP
MAX_IMAGE_FILE_SIZE = 10 * 1024 * 1024      # one picture
MAX_IMAGE_TOTAL_SIZE = 200 * 1024 * 1024    # all pictures after unzipping
MAX_IMAGE_FILES = 1500


def _collect_import_images(request):
    """
    Read the pictures sent with the import (a ZIP and/or loose files).
    Returns ({lowercase file name: (file name, bytes)}, [errors]).
    Only the file name counts, so folders inside the ZIP do not matter.
    """
    images = {}
    errors = []
    total = 0

    def add(path, data):
        nonlocal total

        name = os.path.basename(path.replace("\\", "/"))

        # Skip folders and hidden/system files (.DS_Store, __MACOSX/...)
        if not name or name.startswith(".") or "__MACOSX" in path:
            return

        if len(data) > MAX_IMAGE_FILE_SIZE:
            errors.append(f"Image '{name}' is larger than 10 MB.")
            return

        if name.lower() in images:
            errors.append(f"Two images are named '{name}'. Image names must be unique.")
            return

        total += len(data)
        images[name.lower()] = (name, data)

    zip_file = request.FILES.get("images_zip")

    if zip_file is not None:
        if not zip_file.name.lower().endswith(".zip"):
            return images, ["The images file must be a .zip file."]

        if zip_file.size > MAX_IMAGE_ZIP_SIZE:
            return images, ["The images ZIP cannot be larger than 50 MB."]

        try:
            with zipfile.ZipFile(zip_file) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]

                if len(members) > MAX_IMAGE_FILES:
                    return images, [f"The ZIP can have up to {MAX_IMAGE_FILES} files."]

                for member in members:
                    # Read with a cap, so a tiny ZIP cannot unpack into something huge
                    with archive.open(member) as handle:
                        data = handle.read(MAX_IMAGE_FILE_SIZE + 1)

                    add(member.filename, data)

                    if total > MAX_IMAGE_TOTAL_SIZE:
                        return images, ["The pictures in the ZIP are too large in total."]
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            return images, ["The images file is not a valid ZIP (password-protected ZIPs are not supported)."]

    for loose in request.FILES.getlist("image_files"):
        add(loose.name, loose.read(MAX_IMAGE_FILE_SIZE + 1))

    if len(images) > MAX_IMAGE_FILES:
        errors.append(f"You can send up to {MAX_IMAGE_FILES} images at a time.")

    return images, errors


def _image_names(cell):
    """'a.jpg | b.jpg' -> ['a.jpg', 'b.jpg'] (no repeats, order kept)."""
    names = []

    for part in (cell or "").split("|"):
        part = os.path.basename(part.strip().replace("\\", "/"))

        if part and part.lower() not in [n.lower() for n in names]:
            names.append(part)

    return names


def _to_bool(value, default):
    value = (value or "").strip().lower()

    if not value:
        return default

    return value not in ("0", "false", "no", "n")


@admin_required
def download_product_template(request):
    """Download a sample CSV for the product bulk import."""

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="product_import_template.csv"'

    writer = csv.writer(response)
    writer.writerow(CSV_COLUMNS)

    # Product with variants: same name + category on every row.
    # Only the FIRST row has the product details and the images.
    writer.writerow([
        "Classic T-Shirt", "mens-wear", "Urban Co", "999", "699",
        "Soft cotton t-shirt", "100% cotton, regular fit.", "TSHIRT-M-BLK", "M", "Black", "25", "0", "1", "0",
        "classic-tshirt-1.jpg|classic-tshirt-2.jpg",
    ])
    writer.writerow([
        "Classic T-Shirt", "mens-wear", "", "", "",
        "", "", "TSHIRT-L-BLK", "L", "Black", "10", "50", "", "",
        "",
    ])

    # Product without variants: size and color stay empty
    writer.writerow([
        "Leather Wallet", "accessories", "", "1499", "",
        "Genuine leather wallet", "", "WALLET-01", "", "", "40", "0", "1", "1",
        "leather-wallet.jpg",
    ])

    return response


@admin_required
def bulk_import_products(request):

    if request.method == "POST":

        csv_file = request.FILES.get("csv_file")

        def show_errors(errors):
            return render(request, "products/bulk_import.html", {
                "errors": errors[:30],
                "more_errors": max(len(errors) - 30, 0),
            })

        if csv_file is None:
            return show_errors(["Please choose a CSV file."])

        if not csv_file.name.lower().endswith(".csv"):
            return show_errors(["The file must be a .csv file."])

        if csv_file.size > MAX_CSV_SIZE:
            return show_errors(["The file cannot be larger than 2 MB."])

        try:
            text = csv_file.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            return show_errors(["The file must be saved as UTF-8 CSV."])

        reader = csv.DictReader(io.StringIO(text))

        missing = [c for c in CSV_REQUIRED if c not in (reader.fieldnames or [])]

        if missing:
            return show_errors(["Missing column(s): " + ", ".join(missing)])

        rows = list(reader)

        if not rows:
            return show_errors(["The file has no rows."])

        if len(rows) > MAX_CSV_ROWS:
            return show_errors([f"A file can have up to {MAX_CSV_ROWS} rows."])

        uploaded_images, errors = _collect_import_images(request)

        if errors:
            return show_errors(errors)

        groups = {}             # (name, category) -> product data and its variants
        file_skus = set()
        image_checks = {}       # image name -> error text ("" = fine), checked once
        used_images = set()

        for line, row in enumerate(rows, start=2):

            def fail(message):
                errors.append(f"Row {line}: {message}")

            name = (row.get("name") or "").strip()
            category_slug = (row.get("category_slug") or "").strip()
            sku = (row.get("sku") or "").strip().upper()
            size = (row.get("size") or "").strip()
            color = (row.get("color") or "").strip()
            stock_text = (row.get("stock") or "").strip()
            extra_price = to_decimal(row.get("extra_price") or "0")

            if not name or not category_slug:
                fail("name and category_slug are required.")
                continue

            if len(name) > 200:
                fail("name is too long (200 characters).")
                continue

            category = Category.objects.filter(slug=category_slug).first()

            if category is None:
                fail(f"category '{category_slug}' does not exist.")
                continue

            if not re.match(r"^[A-Z0-9_-]{1,50}$", sku):
                fail("SKU is required and can only have letters, numbers, '-' and '_'.")
                continue

            if sku in file_skus or ProductVariant.objects.filter(sku=sku).exists():
                fail(f"SKU {sku} is already used.")
                continue

            if not stock_text.isdigit() or int(stock_text) > 1000000:
                fail("stock must be a whole number.")
                continue

            if extra_price is None or extra_price < 0 or extra_price > MAX_PRICE:
                fail("extra_price must be a number (0 or more).")
                continue

            if len(size) > 30 or len(color) > 30:
                fail("size and color cannot exceed 30 characters.")
                continue

            key = (name.lower(), category.pk)

            if key not in groups:
                # The first row of a product gives the product details
                price = to_decimal(row.get("price") or "")
                discount_text = (row.get("discount_price") or "").strip()
                discount_price = to_decimal(discount_text) if discount_text else None

                existing = Product.objects.filter(category=category, name__iexact=name).first()

                if existing is None:
                    if price is None or price <= 0 or price > MAX_PRICE:
                        fail("price must be a number greater than 0.")
                        continue

                    if discount_text and (
                        discount_price is None or discount_price <= 0 or discount_price >= price
                    ):
                        fail("discount_price must be greater than 0 and lower than price.")
                        continue

                # ---------- Pictures of this product (first row only) ----------
                product_images = []
                image_problems = []

                for image_name in _image_names(row.get("images")):
                    found = uploaded_images.get(image_name.lower())

                    if found is None:
                        image_problems.append(f"image '{image_name}' was not uploaded.")
                        continue

                    if image_name.lower() not in image_checks:
                        image_checks[image_name.lower()] = check_image_file(
                            SimpleUploadedFile(found[0], found[1])
                        ) or ""

                    if image_checks[image_name.lower()]:
                        image_problems.append(f"image '{image_name}': {image_checks[image_name.lower()]}")
                        continue

                    product_images.append(found)

                already_has = existing.images.count() if existing is not None else 0

                if already_has + len(product_images) > MAX_IMAGES:
                    image_problems.append(f"a product can have at most {MAX_IMAGES} pictures.")

                if image_problems:
                    for problem in image_problems:
                        fail(problem)

                    continue

                groups[key] = {
                    "images": product_images,
                    "name": name,
                    "category": category,
                    "existing": existing,
                    "brand": (row.get("brand") or "").strip()[:100],
                    "price": price,
                    "discount_price": discount_price,
                    "short_description": (row.get("short_description") or "").strip()[:255],
                    "description": (row.get("description") or "").strip(),
                    "is_active": _to_bool(row.get("is_active"), True),
                    "is_featured": _to_bool(row.get("is_featured"), False),
                    "variants": [],
                }

            group = groups[key]

            option = (size.lower(), color.lower())

            if any((v["size"].lower(), v["color"].lower()) == option for v in group["variants"]):
                fail("this size and colour is already in the file for this product.")
                continue

            if group["existing"] is not None and group["existing"].variants.filter(
                size__iexact=size, color__iexact=color
            ).exists():
                fail("this product already has this size and colour.")
                continue

            file_skus.add(sku)

            group["variants"].append({
                "sku": sku,
                "size": size,
                "color": color,
                "stock": int(stock_text),
                "extra_price": extra_price,
            })

        # Nothing is imported unless every row is fine
        if errors:
            return show_errors(errors)

        product_count = 0
        variant_count = 0
        image_count = 0

        with transaction.atomic():
            for group in groups.values():

                product = group["existing"]

                if product is None:
                    brand = None

                    if group["brand"]:
                        brand = Brand.objects.filter(name__iexact=group["brand"]).first()

                        if brand is None:
                            brand = Brand.objects.create(name=group["brand"])

                    product = Product.objects.create(
                        name=group["name"],
                        category=group["category"],
                        brand=brand,
                        short_description=group["short_description"],
                        description=group["description"],
                        price=group["price"],
                        discount_price=group["discount_price"],
                        is_active=group["is_active"],
                        is_featured=group["is_featured"],
                    )

                    product_count += 1

                for variant in group["variants"]:
                    ProductVariant.objects.create(product=product, **variant)
                    variant_count += 1

                # The first picture becomes the main one, unless the product already has one
                order = product.images.count()
                has_primary = product.images.filter(is_primary=True).exists()

                for image_name, data in group["images"]:
                    ProductImage.objects.create(
                        product=product,
                        image=SimpleUploadedFile(image_name, data),
                        is_primary=not has_primary,
                        sort_order=order,
                    )
                    has_primary = True
                    order += 1
                    image_count += 1
                    used_images.add(image_name.lower())

        text = (
            f"Import finished: {product_count} new product(s), {variant_count} variant(s) "
            f"and {image_count} image(s)."
        )

        unused = len(uploaded_images) - len(used_images)

        if unused:
            text += f" {unused} uploaded image(s) were not named in the CSV and were skipped."

        messages.success(request, text)
        return redirect("manage_products")

    return render(request, "products/bulk_import.html")
