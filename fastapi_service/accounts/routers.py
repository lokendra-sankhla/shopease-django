"""
The accounts API.  Everything under  /api/accounts/

  GET   /me                       am I logged in, who am I, cart badge, idle seconds left
  POST  /login                    JSON {"email", "password"}
  POST  /register                 JSON {"name", "email", "password", "confirm_password"}
  POST  /guest                    JSON {"email"}
  POST  /logout
  PUT   /profile                  JSON {"name", "phone"}          (registered users)
  POST  /password                 JSON {"current_password", "new_password", "confirm_password"}
  POST  /guest/create-password    a guest with an order becomes a registered user
  GET   /dashboard                admin: today's orders + 15 day sales
  GET   /dashboard/sales?days=    admin: 15, 30, 60 or 90 days

login / register / guest set the same session cookie the website uses, so the browser is
logged in on both sides. (The secret admin magic-link login stays on the website only.)
"""
from fastapi import APIRouter, Depends, Query, Response

from ..deps import ApiContext, get_context, require_admin, require_login, scope
from . import schemas, services

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.get("/me", response_model=schemas.Me)
def me(ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.me(ctx)


@router.post("/login", response_model=schemas.SessionResult)
def login(body: schemas.LoginIn, response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.login(ctx, body.email, body.password)

    ctx.commit(response)
    return data


@router.post("/register", response_model=schemas.SessionResult, status_code=201)
def register(body: schemas.RegisterIn, response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.register(ctx, body.name, body.email, body.password, body.confirm_password)

    ctx.commit(response)
    return data


@router.post("/guest", response_model=schemas.SessionResult)
def guest(body: schemas.GuestIn, response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.guest(ctx, body.email)

    ctx.commit(response)
    return data


@router.post("/logout", response_model=schemas.Message)
def logout(response: Response, ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        data = services.logout(ctx)

    ctx.forget_cookie(response)
    return data


@router.put("/profile", response_model=schemas.SessionResult)
def update_profile(body: schemas.ProfileIn, response: Response, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        data = services.update_profile(ctx, body.name, body.phone)

    ctx.commit(response)
    return data


@router.post("/password", response_model=schemas.Message)
def change_password(body: schemas.PasswordIn, response: Response, ctx: ApiContext = Depends(require_login)):
    with scope(ctx):
        data = services.change_password(
            ctx, body.current_password, body.new_password, body.confirm_password)

    ctx.commit(response)   # a new session key was made
    return data


@router.post("/guest/create-password", response_model=schemas.SessionResult)
def guest_create_password(
    body: schemas.GuestPasswordIn, response: Response, ctx: ApiContext = Depends(require_login),
):
    with scope(ctx):
        data = services.guest_create_password(
            ctx, body.name, body.phone, body.new_password, body.confirm_password)

    ctx.commit(response)
    return data


@router.get("/dashboard", response_model=schemas.DashboardOut)
def dashboard(ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.dashboard(ctx)


@router.get("/dashboard/sales", response_model=schemas.SalesOut)
def dashboard_sales(days: int = Query(15), ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.sales(days)
