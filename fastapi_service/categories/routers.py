"""
The categories API.  Everything under  /api/categories/

  GET    /                      all active categories as a tree          anyone
  GET    /c/{slug}              one category: sub categories + products  anyone (offset, limit)
  GET    /manage                every category (also inactive)           admin
  POST   /manage                add (form data)                          admin
  PUT    /manage/{key}          change (only the fields you send)        admin
  POST   /manage/{key}/toggle   switch active / inactive                 admin
  DELETE /manage/{key}          delete                                   admin
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from ..deps import ApiContext, get_context, require_admin, scope
from . import schemas, services

router = APIRouter(prefix="/categories", tags=["Categories"])


@router.get("", response_model=schemas.CategoryTree)
def category_tree(ctx: ApiContext = Depends(get_context)):
    with scope(ctx):
        return services.tree()


@router.get("/c/{slug}", response_model=schemas.CategoryDetail)
def category_detail(
    slug: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=50),
    ctx: ApiContext = Depends(get_context),
):
    with scope(ctx):
        return services.detail(ctx, slug, offset, limit)


@router.get("/manage", response_model=schemas.AdminCategoryList)
def manage_list(ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.admin_list()


@router.post("/manage", response_model=schemas.AdminCategorySaved, status_code=201)
def add_category(
    name: Optional[str] = Form(None),
    parent: Optional[str] = Form(None, description="Parent category id (number); leave out for a top level category"),
    description: Optional[str] = Form(None),
    is_active: Optional[bool] = Form(None, description="Default: on"),
    image: Optional[UploadFile] = File(None),
    ctx: ApiContext = Depends(require_admin),
):
    with scope(ctx):
        row = services.save(
            None, name=name, parent=parent, no_parent=False, description=description,
            is_active=is_active, image=image,
        )

    return {"message": "Category added successfully.", "category": row}


@router.put("/manage/{key}", response_model=schemas.AdminCategorySaved)
def change_category(
    key: str,
    name: Optional[str] = Form(None),
    parent: Optional[str] = Form(None, description="Parent category id (number)"),
    no_parent: bool = Form(False, description="Move to the top level"),
    description: Optional[str] = Form(None),
    is_active: Optional[bool] = Form(None),
    image: Optional[UploadFile] = File(None, description="A new picture replaces the old one"),
    ctx: ApiContext = Depends(require_admin),
):
    with scope(ctx):
        category = services.get_or_404(key)
        row = services.save(
            category, name=name, parent=parent, no_parent=no_parent, description=description,
            is_active=is_active, image=image,
        )

    return {"message": "Category updated successfully.", "category": row}


@router.post("/manage/{key}/toggle", response_model=schemas.ToggleResult)
def toggle_category(key: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.toggle(services.get_or_404(key))


@router.delete("/manage/{key}", response_model=schemas.Message)
def delete_category(key: str, ctx: ApiContext = Depends(require_admin)):
    with scope(ctx):
        return services.delete(services.get_or_404(key))
