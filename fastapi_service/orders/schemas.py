"""JSON shapes of the orders API."""
from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from ..cart.schemas import CartOut


class OrderItemOut(BaseModel):
    product_name: str
    sku: str
    option: str = ""
    quantity: int
    unit_price: float
    mrp: float
    line_total: float
    image: str = ""
    product_slug: str = ""
    review_slug: str = Field("", description="Filled when this item can be reviewed now (delivered, not reviewed yet)")
    my_rating: Optional[int] = Field(None, description="Your review of this product, when you wrote one")


class StatusOption(BaseModel):
    value: str
    label: str


class OrderRow(BaseModel):
    id: str = Field(description="Encrypted order id")
    order_number: str
    status: str
    status_label: str
    payment_method: str
    payment_method_label: str
    payment_status: str
    payment_status_label: str
    total: float
    item_count: int
    created_at: datetime
    customer_name: str = ""
    email: str = ""
    can_cancel: bool
    needs_online_payment: bool
    awaiting_review: bool = False


class OrderDetail(OrderRow):
    phone: str = ""
    address: str = ""
    city: str = ""
    state: str = ""
    pincode: str = ""
    subtotal: float
    savings: float
    delivery_fee: float
    items: List[OrderItemOut]
    updated_at: datetime
    cancelled_at: Optional[datetime] = None
    paid_at: Optional[datetime] = None
    can_admin_cancel: bool
    next_statuses: List[StatusOption]
    owner: bool = True


class OrderList(BaseModel):
    ok: bool = True
    status: str = ""
    statuses: List[StatusOption]
    results: List[OrderRow]


class OrderOut(BaseModel):
    ok: bool = True
    order: OrderDetail


class AddressOut(BaseModel):
    customer_name: str = ""
    phone: str = ""
    address: str = ""
    city: str = ""
    state: str = ""
    pincode: str = ""


class CheckoutPreview(BaseModel):
    ok: bool = True
    cart: CartOut
    address: AddressOut
    email: str
    is_guest: bool
    payment_methods: List[str]


class CheckoutIn(BaseModel):
    customer_name: str = ""
    phone: str = ""
    address: str = ""
    city: str = ""
    state: str = ""
    pincode: str = ""
    payment_method: str = "cod"


class CheckoutResult(BaseModel):
    ok: bool = True
    message: str
    order: OrderDetail
    payment_url: Optional[str] = Field(None, description="Open this payment page to pay (online payment only)")
    payment_error: str = ""


class PayResult(BaseModel):
    ok: bool = True
    payment_url: Optional[str] = None
    payment_error: str = ""


class TrackIn(BaseModel):
    order_number: str
    email: str


class MessageOrder(BaseModel):
    ok: bool = True
    message: str
    order: OrderDetail


class StatusIn(BaseModel):
    status: str


class AdminOrderList(BaseModel):
    ok: bool = True
    total: int
    date_from: str
    date_to: str
    status: str
    statuses: List[StatusOption]
    results: List[OrderRow]


class ProductSummaryRow(BaseModel):
    name: str
    sku: str
    option: str = ""
    quantity: int
    amount: float


class DailyReport(BaseModel):
    ok: bool = True
    day: date
    orders_count: int
    items_sold: int
    total_sales: float
    paid_amount: float
    cancelled_count: int
    cancelled_value: float
    active_orders: List[OrderRow]
    cancelled_orders: List[OrderRow]
    product_summary: List[ProductSummaryRow]
    generated_at: datetime
