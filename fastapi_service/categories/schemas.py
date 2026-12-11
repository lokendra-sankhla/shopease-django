"""JSON shapes of the categories API."""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from ..products.schemas import CategoryRef, ProductCard


class CategoryNode(BaseModel):
    id: int
    name: str
    slug: str
    description: str = ""
    image: str = ""
    children: List["CategoryNode"] = []


class CategoryTree(BaseModel):
    ok: bool = True
    results: List[CategoryNode]


class CategoryInfo(BaseModel):
    id: int
    name: str
    slug: str
    description: str = ""
    image: str = ""


class CategoryDetail(BaseModel):
    ok: bool = True
    category: CategoryInfo
    breadcrumbs: List[CategoryRef]
    subcategories: List[CategoryInfo]
    product_count: int
    offset: int
    limit: int
    has_more: bool
    products: List[ProductCard]


class AdminCategoryRow(BaseModel):
    id: int
    key: str
    name: str
    slug: str
    description: str = ""
    image: str = ""
    parent_id: Optional[int] = None
    parent: str = ""
    children_count: int
    is_active: bool
    created_at: datetime


class AdminCategoryList(BaseModel):
    ok: bool = True
    results: List[AdminCategoryRow]


class AdminCategorySaved(BaseModel):
    ok: bool = True
    message: str
    category: AdminCategoryRow


class Message(BaseModel):
    ok: bool = True
    message: str = ""


class ToggleResult(BaseModel):
    ok: bool = True
    is_active: bool
