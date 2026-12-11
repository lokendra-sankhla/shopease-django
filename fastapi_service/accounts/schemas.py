"""JSON shapes of the accounts API."""
from typing import List, Optional

from pydantic import BaseModel, Field


class UserOut(BaseModel):
    id: str = Field(description="Encrypted user id")
    name: str
    email: str
    phone: str = ""
    role: str
    is_guest: bool


class Me(BaseModel):
    ok: bool = True
    logged_in: bool
    user: Optional[UserOut] = None
    cart_count: int = 0
    idle_seconds_left: Optional[int] = Field(
        None, description="Seconds until the idle logout; empty when it does not apply")


class LoginIn(BaseModel):
    email: str
    password: str


class RegisterIn(BaseModel):
    name: str
    email: str
    password: str
    confirm_password: str


class GuestIn(BaseModel):
    email: str


class SessionResult(BaseModel):
    ok: bool = True
    message: str = ""
    user: UserOut


class ProfileIn(BaseModel):
    name: str
    phone: str = ""


class PasswordIn(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str


class GuestPasswordIn(BaseModel):
    name: str
    phone: str = ""
    new_password: str
    confirm_password: str


class Message(BaseModel):
    ok: bool = True
    message: str = ""


class SalesOut(BaseModel):
    ok: bool = True
    days: int
    labels: List[str]
    amounts: List[float]
    orders: List[int]
    total: float
    orders_total: int


class DashboardOut(BaseModel):
    ok: bool = True
    ranges: List[int]
    sales: SalesOut
    todays_orders: List["OrderRow"]


from ..orders.schemas import OrderRow  # noqa: E402

DashboardOut.model_rebuild()
