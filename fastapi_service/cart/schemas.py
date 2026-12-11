"""JSON shapes of the cart API."""
from typing import List, Optional

from pydantic import BaseModel, Field


class CartProduct(BaseModel):
    id: str = Field(description="Encrypted product id")
    slug: str
    name: str
    image: str = ""
    page_url: str


class CartLine(BaseModel):
    id: str = Field(description="Encrypted cart row id (use it to change or remove the line)")
    product: CartProduct
    variant_id: int
    sku: str
    quantity: int
    unit_price: float
    mrp: float
    line_total: float
    available: bool
    max_quantity: int
    reason: str = ""
    wishlisted: bool


class CartSummary(BaseModel):
    count: int = Field(description="Pieces that can be bought")
    unique_count: int = Field(description="Different items that can be bought")
    subtotal: float
    savings: float
    delivery: float
    total: float
    free_delivery_remaining: float
    free_delivery_above: float
    has_unavailable: bool


class CartOut(BaseModel):
    ok: bool = True
    lines: List[CartLine]
    summary: CartSummary
    adjusted: List[str] = Field(description="Quantities that were lowered because the stock went down")
    can_use_wishlist: bool


class CartCount(BaseModel):
    ok: bool = True
    cart_count: int


class CartAdd(BaseModel):
    variant_id: int
    quantity: int = 1


class CartChange(BaseModel):
    quantity: int


class AddResult(BaseModel):
    ok: bool = True
    message: str
    cart_count: int
    subtotal: float


class MiniSummary(BaseModel):
    count: int
    subtotal: float
    savings: float
    delivery: float
    total: float
    free_delivery_remaining: float


class UpdateResult(BaseModel):
    ok: bool = True
    message: str = ""
    quantity: int
    line_total: float
    summary: MiniSummary
    cart_count: int


class RemoveResult(BaseModel):
    ok: bool = True
    empty: bool
    summary: MiniSummary
    cart_count: int
