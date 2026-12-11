"""
The products API: the URLs.  Everything under  /api/products/

Public
  GET    /                         list (search, filters, sort, offset/limit)
  GET    /search/filters           categories, brands and sort options for a filter box
  GET    /search/suggest?q=        autocomplete
  GET    /{slug}                   one product with images, reviews, related ...
  GET    /short/{code}             the same, found by its short share code

Logged in
  GET    /wishlist                 my wishlist
  POST   /wishlist/{id}/toggle     add or remove
  DELETE /wishlist/{id}            remove (never adds)
  POST   /{slug}/reviews           write my review (buyers only, one per product)

Admin
  GET    /manage                   all products (also inactive)
  GET    /manage/low-stock         low stock list
  POST   /manage                   add a product      (form data, like the admin page)
  PUT    /manage/{id}              change a product   (only the fields you send change)
  POST   /manage/{id}/toggle       switch active / inactive
  DELETE /manage/{id}              delete
  PATCH  /review/{id}              change a review
  DELETE /review/{id}              delete a review
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from ..deps import ApiContext, get_context, require_admin, require_login, scope
from . import schemas, services

router = APIRouter(prefix="/products", tags=["Products"])


# ---------------------------------------------------------------- public

@router.get("", response_model=schemas.ProductList)
def list_products(
    q: str = Query("", description="Searches name, brand, category and SKU"),
    category: str = Query("", description="Category slug (includes its sub categories)"),
    brand: List[str] = Query([], description="Brand slug, can be repeated"),
    min_price: str = "",
    max_price: str = "",
    rating: str = Query("", description="1 to 4: that many stars and up"),
    in_stock: bool = False,
    on_sale: bool = False,
    sort: str = Query("newest", description="newest, price_low, price_high, rating or discount"),
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=50),
    ctx: ApiContext = Depends(get_context),
):
    with scope(ctx):
        return services.list_products(
            ctx, q=q, category=category, brands=brand, min_price=min_price,
            max_price=max_price, rating=rating, in_stock=in_stock, on_sale=on_sale,
            sort=sort, offset=offset, limit=limit,
        )


@router.get("/search/filters", response_model=schemas.FilterOptions)
def filter_options(ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.filter_options()


@router.get("/search/suggest", response_model=schemas.SuggestList)
def suggest(q: str = "", ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.suggest(q)


# ---------------------------------------------------------------- wishlist (before /{slug})

@router.get("/wishlist", response_model=schemas.WishlistList)
def my_wishlist(
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=50),
    ctx: ApiContext = Depends(require_login),
):
    with scope(ctx):
        return services.wishlist_list(ctx, offset, limit)


@router.post("/wishlist/{product_id}/toggle", response_model=schemas.WishlistToggle)
def toggle_wishlist(product_id: str, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.wishlist_toggle(ctx, product_id)


@router.delete("/wishlist/{product_id}", response_model=schemas.WishlistRemove)
def remove_from_wishlist(product_id: str, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.wishlist_remove(ctx, product_id)


# ---------------------------------------------------------------- admin (before /{slug})

@router.get("/manage", response_model=schemas.AdminProductList)
def manage_list(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    ctx: ApiContext = Depends(require_admin),
):
    with scope(ctx):
        return services.admin_list(offset, limit, q)


@router.get("/manage/low-stock", response_model=schemas.LowStockList)
def manage_low_stock(ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.low_stock()


@router.post("/manage", response_model=schemas.AdminProductSaved, status_code=201)
def add_product(
    name: Optional[str] = Form(None),
    category: Optional[str] = Form(None, description="Category id (number)"),
    brand: Optional[str] = Form(None, description="Brand id (number)"),
    new_brand: Optional[str] = Form(None, description="Name of a new brand (instead of brand)"),
    short_description: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    price: Optional[str] = Form(None),
    discount_price: Optional[str] = Form(None),
    sku: Optional[str] = Form(None, description="Leave empty to make one"),
    stock: Optional[str] = Form(None),
    is_active: Optional[bool] = Form(None, description="Default: on"),
    is_featured: Optional[bool] = Form(None),
    model_3d: Optional[UploadFile] = File(None, description=".glb file"),
    images: List[UploadFile] = File([]),
    primary_image: Optional[int] = Form(None),
    ctx: ApiContext = Depends(require_admin),
):
    sent = {
        "name": name, "category": category, "brand": brand, "new_brand": new_brand,
        "short_description": short_description, "description": description,
        "price": price, "discount_price": discount_price, "sku": sku, "stock": stock,
    }

    with scope(ctx):
        row = services.save_product(
            None, sent, is_active=is_active, is_featured=is_featured, model_3d=model_3d,
            images=images, remove_model=False, remove_images=[], primary_image=primary_image,
        )

    return {"message": "Product added successfully.", "product": row}


@router.put("/manage/{product_id}", response_model=schemas.AdminProductSaved)
def change_product(
    product_id: str,
    name: Optional[str] = Form(None),
    category: Optional[str] = Form(None, description="Category id (number)"),
    brand: Optional[str] = Form(None, description="Brand id (number)"),
    no_brand: bool = Form(False, description="Take the brand off"),
    new_brand: Optional[str] = Form(None),
    short_description: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    price: Optional[str] = Form(None),
    discount_price: Optional[str] = Form(None),
    remove_discount: bool = Form(False, description="Take the discount off"),
    sku: Optional[str] = Form(None),
    stock: Optional[str] = Form(None),
    is_active: Optional[bool] = Form(None),
    is_featured: Optional[bool] = Form(None),
    model_3d: Optional[UploadFile] = File(None, description="A new .glb replaces the old one"),
    remove_model: bool = Form(False),
    images: List[UploadFile] = File([], description="New pictures are added"),
    remove_images: List[int] = Form([], description="Ids of pictures to delete"),
    primary_image: Optional[int] = Form(None),
    ctx: ApiContext = Depends(require_admin),
):
    sent = {
        "name": name, "category": category, "brand": brand, "new_brand": new_brand,
        "short_description": short_description, "description": description,
        "price": price, "discount_price": discount_price, "sku": sku, "stock": stock,
    }

    with scope(ctx):
        product = services.get_product_or_404(product_id)

        row = services.save_product(
            product, sent, is_active=is_active, is_featured=is_featured, model_3d=model_3d,
            images=images, remove_model=remove_model, remove_images=remove_images,
            primary_image=primary_image, remove_discount=remove_discount, no_brand=no_brand,
        )

    return {"message": "Product updated successfully.", "product": row}


@router.post("/manage/{product_id}/toggle", response_model=schemas.ToggleResult)
def toggle_product(product_id: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.toggle_product(product_id)


@router.delete("/manage/{product_id}", response_model=schemas.Message)
def delete_product(product_id: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.delete_product(product_id)


@router.patch("/review/{review_id}", response_model=schemas.ReviewResult)
def edit_review(review_id: str, body: schemas.ReviewIn, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.edit_review(ctx, review_id, body.rating, body.comment)


@router.delete("/review/{review_id}", response_model=schemas.ReviewResult)
def delete_review(review_id: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.delete_review(ctx, review_id)


# ---------------------------------------------------------------- one product (keep these last)

@router.get("/short/{code}", response_model=schemas.ProductDetailOut)
def product_by_short_code(code: str, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return {"product": services.product_detail(ctx, short_code=code)}


@router.post("/{slug}/reviews", response_model=schemas.ReviewResult, status_code=201)
def submit_review(slug: str, body: schemas.ReviewIn, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.submit_review(ctx, slug, body.rating, body.comment)


@router.get("/{slug}", response_model=schemas.ProductDetailOut)
def product_detail(slug: str, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return {"product": services.product_detail(ctx, slug=slug)}
