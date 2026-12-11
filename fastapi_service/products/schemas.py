"""The JSON shapes of the products API (these also build the /docs page)."""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class CategoryRef(BaseModel):
    id: int
    name: str
    slug: str


class ProductCard(BaseModel):
    """A product in a list."""
    id: str = Field(description="Encrypted id, the same one the website uses in its URLs")
    slug: str
    short_code: Optional[str] = None
    name: str
    brand: str = ""
    category: str
    category_slug: str
    price: float = Field(description="MRP, the printed price")
    selling_price: float = Field(description="What the customer pays")
    discount_percent: int
    rating: float
    review_count: int
    image: str = ""
    is_3d: bool
    stock: int
    stock_status: str = Field(description="in, low or out")
    quick_add_variant_id: Optional[int] = Field(
        None, description="The variant the cart icon of a card adds (one option, in stock); null otherwise")
    is_featured: bool
    in_wishlist: bool
    page_url: str = Field(description="The product page on the Django website")
    short_url: Optional[str] = None


class ProductList(BaseModel):
    ok: bool = True
    total: int
    offset: int
    limit: int
    has_more: bool
    results: List[ProductCard]


class BrandRef(BaseModel):
    id: int
    name: str
    slug: str


class CategoryOption(BaseModel):
    id: int
    name: str
    slug: str
    parent_id: Optional[int] = None


class SortOption(BaseModel):
    value: str
    label: str


class FilterOptions(BaseModel):
    ok: bool = True
    categories: List[CategoryOption]
    brands: List[BrandRef]
    sort_options: List[SortOption]


class SuggestItem(BaseModel):
    name: str
    brand: str = ""
    price: float
    image: str = ""
    is_3d: bool
    url: str


class SuggestList(BaseModel):
    ok: bool = True
    results: List[SuggestItem]


class ImageOut(BaseModel):
    id: int
    url: str
    is_primary: bool


class ReviewOut(BaseModel):
    id: str = Field(description="Encrypted review id")
    user: str
    rating: int
    comment: str
    created_at: datetime
    mine: bool


class RatingRow(BaseModel):
    stars: int
    count: int
    percent: int


class ProductDetail(ProductCard):
    short_description: str = ""
    description: str = ""
    model_3d: str = ""
    images: List[ImageOut]
    variant_id: Optional[int] = Field(None, description="The variant 'Add to cart' adds; null when there is none")
    sku: str = ""
    max_quantity: int
    cart_max_quantity: int
    low_stock_limit: int
    breadcrumbs: List[CategoryRef]
    reviews: List[ReviewOut]
    rating_rows: List[RatingRow]
    my_review: Optional[ReviewOut] = None
    can_review: bool
    related: List[ProductCard]


class ProductDetailOut(BaseModel):
    ok: bool = True
    product: ProductDetail


class ReviewIn(BaseModel):
    rating: int
    comment: str = ""


class ReviewResult(BaseModel):
    ok: bool = True
    message: str
    review: Optional[ReviewOut] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None


class WishlistLine(BaseModel):
    product: ProductCard
    sku: str
    stock: int
    unit_price: float
    mrp: float
    available: bool
    reason: str = ""


class WishlistList(BaseModel):
    ok: bool = True
    total: int
    offset: int
    limit: int
    has_more: bool
    results: List[WishlistLine]


class WishlistToggle(BaseModel):
    ok: bool = True
    in_wishlist: bool


class WishlistRemove(BaseModel):
    ok: bool = True
    remaining: int


# ---------- admin ----------

class AdminProductRow(ProductCard):
    is_active: bool
    sku: str = ""
    created_at: datetime


class AdminProductList(BaseModel):
    ok: bool = True
    total: int
    offset: int
    limit: int
    has_more: bool
    results: List[AdminProductRow]


class AdminProductSaved(BaseModel):
    ok: bool = True
    message: str
    product: AdminProductRow


class LowStockRow(BaseModel):
    product_id: str
    name: str
    sku: str
    stock: int


class LowStockList(BaseModel):
    ok: bool = True
    limit: int
    results: List[LowStockRow]


class Message(BaseModel):
    ok: bool = True
    message: str = ""


class ToggleResult(BaseModel):
    ok: bool = True
    is_active: bool
