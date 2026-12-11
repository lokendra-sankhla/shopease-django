"""
The cart API.  Everything under  /api/carts/... is  /api/cart/

  GET    /api/cart                 the cart: lines, totals, delivery fee
  GET    /api/cart/count           number of different items (for the badge)
  POST   /api/cart/items           add     JSON {"variant_id": 12, "quantity": 1}
  PATCH  /api/cart/items/{id}      change  JSON {"quantity": 3}
  DELETE /api/cart/items/{id}      remove

Visitors who are not logged in have a cart too (a session cookie is sent back).
"""
from fastapi import APIRouter, Depends, Response

from ..deps import ApiContext, get_context, scope
from . import schemas, services

router = APIRouter(prefix="/cart", tags=["Cart"])


@router.get("", response_model=schemas.CartOut)
def my_cart(response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.get_cart_out(ctx)

    ctx.commit(response)
    return data


@router.get("/count", response_model=schemas.CartCount)
def cart_count(ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.cart_count(ctx)


@router.post("/items", response_model=schemas.AddResult)
def add_item(body: schemas.CartAdd, response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.add_item(ctx, body.variant_id, body.quantity)

    ctx.commit(response)
    return data


@router.patch("/items/{item_id}", response_model=schemas.UpdateResult)
def change_item(item_id: str, body: schemas.CartChange, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.change_item(ctx, item_id, body.quantity)


@router.delete("/items/{item_id}", response_model=schemas.RemoveResult)
def remove_item(item_id: str, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.remove_item(ctx, item_id)
