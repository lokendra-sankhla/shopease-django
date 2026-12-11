"""
The logic of the categories API. The admin form check is the same function the
admin pages use (categories.views._check_category_form).
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Count, ProtectedError
from django.http import QueryDict
from django.utils.datastructures import MultiValueDict

from categories.models import Category
from categories.views import _check_category_form
from config.utils import decrypt_pk, encrypt_pk
from products.utils import attach_extras, visible_products

from ..deps import ApiError
from ..products import services as product_services


def _info(category):
    return {
        "id": category.pk,
        "name": category.name,
        "slug": category.slug,
        "description": category.description,
        "image": category.image.url if category.image else "",
    }


# =====================================================
# Public
# =====================================================

def tree():
    """Every active category, nested. A sub category under an inactive parent is left out."""
    children = {}

    for category in Category.objects.filter(is_active=True):
        children.setdefault(category.parent_id, []).append(category)

    def build(parent_id):
        return [
            {**_info(category), "children": build(category.pk)}
            for category in sorted(children.get(parent_id, []), key=lambda c: c.name.lower())
        ]

    return {"results": build(None)}


def detail(ctx, slug, offset, limit):
    category = Category.objects.filter(slug=slug, is_active=True).first()

    if category is None:
        raise ApiError(404, "Category not found.")

    breadcrumbs = category.get_ancestors()

    if any(not parent.is_active for parent in breadcrumbs):
        raise ApiError(404, "Category not found.")

    ids = [category.pk] + category.get_descendant_ids()
    products = visible_products().filter(category_id__in=ids).order_by("-created_at", "-pk")

    total = products.count()
    items = attach_extras(products[offset:offset + limit], ctx.request)

    return {
        "category": _info(category),
        "breadcrumbs": [{"id": c.pk, "name": c.name, "slug": c.slug} for c in breadcrumbs + [category]],
        "subcategories": [_info(c) for c in category.children.filter(is_active=True)],
        "product_count": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(items) < total,
        "products": [product_services.card(product) for product in items],
    }


# =====================================================
# Admin
# =====================================================

def _children_count(category):
    counted = getattr(category, "children_count", None)

    return category.children.count() if counted is None else counted


def admin_row(category):
    return {
        **_info(category),
        "key": encrypt_pk(category.pk),
        "parent_id": category.parent_id,
        "parent": category.parent.name if category.parent else "",
        "children_count": _children_count(category),
        "is_active": category.is_active,
        "created_at": category.created_at,
    }


def _with_counts():
    return Category.objects.select_related("parent").annotate(children_count=Count("children"))


def admin_list():
    categories = _with_counts().order_by("-created_at", "-pk")

    return {"results": [admin_row(category) for category in categories]}


def get_or_404(key):
    pk = decrypt_pk(key)

    if pk is None:
        raise ApiError(400, "Invalid category ID.")

    category = Category.objects.filter(pk=pk).first()

    if category is None:
        raise ApiError(404, "Category not found.")

    return category


class _FormShim:
    def __init__(self, post, files):
        self.POST = post
        self.FILES = files


def save(category, *, name, parent, no_parent, description, is_active, image):
    """Add (category is None) or change a category. A field that was not sent keeps its value."""
    adding = category is None

    values = {
        "name": "" if adding else category.name,
        "parent": "" if adding else str(category.parent_id or ""),
        "description": "" if adding else category.description,
        "is_active": True if adding else category.is_active,
    }

    if name is not None:
        values["name"] = name

    if parent is not None:
        values["parent"] = parent

    if no_parent:
        values["parent"] = ""

    if description is not None:
        values["description"] = description

    if is_active is not None:
        values["is_active"] = is_active

    post = QueryDict("", mutable=True)
    post["name"] = values["name"]
    post["parent"] = values["parent"]
    post["description"] = values["description"]

    files = MultiValueDict()

    if image is not None and image.filename:
        files["image"] = SimpleUploadedFile(
            image.filename, image.file.read(), content_type=image.content_type or "",
        )

    error, new_parent = _check_category_form(_FormShim(post, files), category)

    if error:
        raise ApiError(400, error)

    if adding:
        category = Category()

    category.name = values["name"].strip()
    category.parent = new_parent
    category.description = values["description"].strip()
    category.is_active = values["is_active"]

    if "image" in files:
        category.image = files["image"]

    category.save()

    return admin_row(_with_counts().get(pk=category.pk))


def toggle(category):
    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])

    return {"is_active": category.is_active}


def delete(category):
    if category.children.exists():
        raise ApiError(
            409,
            "This category cannot be deleted because it has subcategories. "
            "Delete them first, or deactivate this category instead.",
        )

    try:
        category.delete()
    except ProtectedError:
        raise ApiError(409, "This category has products and cannot be deleted. Deactivate it instead.")

    return {"message": "Category deleted successfully."}
