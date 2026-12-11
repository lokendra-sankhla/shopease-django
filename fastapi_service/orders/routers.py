"""
The orders API.  Everything under  /api/orders/

Customer
  GET   /checkout                  cart, saved address, payment methods
  POST  /checkout                  place the order (COD, or online payment: you get a payment_url)
  GET   /                          my orders (?status=)
  POST  /track                     find an order with its number + email (also for visitors)
  GET   /{id}                      one order
  POST  /{id}/cancel               cancel (until it is shipped)
  POST  /{id}/pay                  pay (again) for an online-payment order -> payment_url
  GET   /{id}/invoice              invoice PDF

Admin
  GET   /manage                    orders (?from=2026-11-01&to=2026-11-30&status=; no dates = today)
  GET   /manage/report?date=       daily tally as JSON
  GET   /manage/report/pdf?date=   daily tally PDF
  GET   /manage/{id}               one order
  POST  /manage/{id}/status        JSON {"status": "shipped"}

The Razorpay webhook and the return pages stay on the Django website.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response

from ..deps import ApiContext, get_context, require_admin, require_login, scope
from . import schemas, services

router = APIRouter(prefix="/orders", tags=["Orders"])


def _pdf_response(content, filename):
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------- checkout and customer

@router.get("/checkout", response_model=schemas.CheckoutPreview)
def checkout_preview(ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.checkout_preview(ctx)


@router.post("/checkout", response_model=schemas.CheckoutResult, status_code=201)
def checkout(body: schemas.CheckoutIn, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.place(ctx, body.model_dump())


@router.get("", response_model=schemas.OrderList)
def my_orders(status: str = "", ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.my_orders(ctx, status)


@router.post("/track", response_model=schemas.OrderOut)
def track(body: schemas.TrackIn, response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.track(ctx, body.order_number, body.email)

    ctx.commit(response)      # the visitor gets a session so the order can be opened again
    return data


# ---------------------------------------------------------------- admin (before /{id})

@router.get("/manage", response_model=schemas.AdminOrderList)
def admin_list(
    date_from: Optional[str] = Query(None, alias="from", description="YYYY-MM-DD"),
    date_to: Optional[str] = Query(None, alias="to", description="YYYY-MM-DD"),
    status: str = "",
    ctx: ApiContext = Depends(require_admin),
):
    with scope(ctx):
        return services.admin_list(date_from, date_to, status)


@router.get("/manage/report", response_model=schemas.DailyReport)
def daily_report(date: Optional[str] = None, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.report_json(date)


@router.get("/manage/report/pdf")
def daily_report_pdf(date: Optional[str] = None, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        content, filename = services.report_pdf(ctx, date)

    return _pdf_response(content, filename)


@router.get("/manage/{order_id}", response_model=schemas.OrderOut)
def admin_order(order_id: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.admin_get(order_id)


@router.post("/manage/{order_id}/status", response_model=schemas.MessageOrder)
def admin_status(order_id: str, body: schemas.StatusIn, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.admin_update_status(order_id, body.status)


# ---------------------------------------------------------------- one order (keep these last)

@router.get("/{order_id}", response_model=schemas.OrderOut)
def get_order(order_id: str, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.get_order(ctx, order_id)


@router.post("/{order_id}/cancel", response_model=schemas.MessageOrder)
def cancel_order(order_id: str, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.cancel(ctx, order_id)


@router.post("/{order_id}/pay", response_model=schemas.PayResult)
def pay_now(order_id: str, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        return services.pay_now(ctx, order_id)


@router.get("/{order_id}/invoice")
def invoice(order_id: str, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        content, filename = services.invoice(ctx, order_id)

    return _pdf_response(content, filename)
