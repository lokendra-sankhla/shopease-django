from django.shortcuts import render, redirect, get_object_or_404
from django.http import Http404, JsonResponse
from django.contrib import messages
from django.db.models import Count, Prefetch, ProtectedError
from django.views.decorators.http import require_POST
from . import api_views
from .models import Category
from accounts.decorators import admin_required
from config.data_source import use_api
from config.utils import encrypt_pk, decrypt_pk, check_image_file
from .utils import get_category_choices
from products.utils import cards_response, load_more_chunk, visible_products


def _check_category_form(request, category=None):
    """
    Check the add / edit category form.
    Returns (error, parent). error is None when everything is fine.
    category is None while adding.
    """
    name = request.POST.get("name", "").strip()
    parent_id = request.POST.get("parent", "").strip()
    image = request.FILES.get("image")

    if not name:
        return "Category name is required.", None

    if len(name) > 100:
        return "Category name cannot exceed 100 characters.", None

    # Parent category
    parent = None

    if parent_id:
        parent = Category.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None

        if parent is None:
            return "Please select a valid parent category.", None

        if category is not None:
            if parent.pk == category.pk:
                return "A category cannot be its own parent.", None

            if parent.pk in category.get_descendant_ids():
                return "A category cannot be placed under its own subcategory.", None

    # Same name is not allowed twice under the same parent
    duplicates = Category.objects.filter(parent=parent, name__iexact=name)

    if category is not None:
        duplicates = duplicates.exclude(pk=category.pk)

    if duplicates.exists():
        return "A category with this name already exists at this level.", None

    # Image (optional)
    if image:
        image_error = check_image_file(image)

        if image_error:
            return image_error, None

    return None, parent


# =====================================================
# PUBLIC PAGES
# =====================================================

@use_api(api_views.category_list)
def category_list(request):
    categories = (
        Category.objects.filter(is_active=True, parent__isnull=True)
        .prefetch_related(
            Prefetch("children", queryset=Category.objects.filter(is_active=True))
        )
    )

    return render(request, "categories/category_list.html", {
        "categories": categories,
    })


@use_api(api_views.category_detail)
def category_detail(request, slug):
    category = get_object_or_404(Category, slug=slug, is_active=True)

    breadcrumbs = category.get_ancestors()

    # Hide a subcategory when any of its parents is inactive
    for parent in breadcrumbs:
        if not parent.is_active:
            raise Http404("Category not found")

    # Products of this category and of all its subcategories (10 at a time)
    category_ids = [category.pk] + category.get_descendant_ids()

    products = visible_products().filter(category_id__in=category_ids)

    items, product_count, has_more = load_more_chunk(
        request, products.order_by("-created_at", "-pk")
    )

    if request.GET.get("ajax") == "1":
        return cards_response(request, items, has_more)

    return render(request, "categories/category_detail.html", {
        "category": category,
        "breadcrumbs": breadcrumbs,
        "subcategories": category.children.filter(is_active=True),
        "products": items,
        "has_more": has_more,
        "product_count": product_count,
    })


# =====================================================
# ADMIN PAGES
# =====================================================

@admin_required
def manage_categories(request):
    categories = list(
        Category.objects.select_related("parent")
        .annotate(children_count=Count("children"))
        .order_by("-created_at", "-pk")
    )

    for category in categories:
        category.encrypted_pk = encrypt_pk(category.pk)

    return render(request, "categories/manage_categories.html", {
        "categories": categories,
    })


@admin_required
def add_category(request):

    if request.method == "POST":

        def show_form(error):
            return render(request, "categories/category_form.html", {
                "title": "Add Category",
                "error": error,
                "data": request.POST,
                "parents": get_category_choices(),
            })

        error, parent = _check_category_form(request)

        if error:
            return show_form(error)

        category = Category(
            name=request.POST.get("name", "").strip(),
            parent=parent,
            description=request.POST.get("description", "").strip(),
            is_active=request.POST.get("is_active") == "on",
        )

        if request.FILES.get("image"):
            category.image = request.FILES["image"]

        category.save()

        messages.success(request, "Category added successfully.")
        return redirect("manage_categories")

    return render(request, "categories/category_form.html", {
        "title": "Add Category",
        "data": {"is_active": "on"},
        "parents": get_category_choices(),
    })


@admin_required
def edit_category(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid category ID.")
        return redirect("manage_categories")

    category = get_object_or_404(Category, pk=pk)

    # A category cannot be moved under itself or its own children
    parents = get_category_choices(exclude_ids=[category.pk] + category.get_descendant_ids())

    if request.method == "POST":

        def show_form(error):
            return render(request, "categories/category_form.html", {
                "title": "Edit Category",
                "category": category,
                "error": error,
                "data": request.POST,
                "parents": parents,
            })

        error, parent = _check_category_form(request, category)

        if error:
            return show_form(error)

        category.name = request.POST.get("name", "").strip()
        category.parent = parent
        category.description = request.POST.get("description", "").strip()
        category.is_active = request.POST.get("is_active") == "on"

        # Keep the old image unless a new one is uploaded
        if request.FILES.get("image"):
            category.image = request.FILES["image"]

        category.save()

        messages.success(request, "Category updated successfully.")
        return redirect("manage_categories")

    return render(request, "categories/category_form.html", {
        "title": "Edit Category",
        "category": category,
        "data": {
            "name": category.name,
            "parent": category.parent_id,
            "description": category.description,
            "is_active": "on" if category.is_active else "",
        },
        "parents": parents,
    })


@require_POST
@admin_required
def toggle_category(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        return JsonResponse(
            {"ok": False, "error": "Invalid category ID."},
            status=400,
        )

    category = get_object_or_404(Category, pk=pk)

    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])

    return JsonResponse({
        "ok": True,
        "is_active": category.is_active,
    })


@require_POST
@admin_required
def delete_category(request, pk):
    pk = decrypt_pk(pk)

    if pk is None:
        messages.error(request, "Invalid category ID.")
        return redirect("manage_categories")

    category = get_object_or_404(Category, pk=pk)

    if category.children.exists():
        messages.error(
            request,
            "This category cannot be deleted because it has subcategories. "
            "Delete them first, or deactivate this category instead."
        )
        return redirect("manage_categories")

    try:
        category.delete()

    except ProtectedError:
        messages.error(
            request,
            "This category has products and cannot be deleted. "
            "Deactivate it instead."
        )

    else:
        messages.success(request, "Category deleted successfully.", extra_tags="delete")

    return redirect("manage_categories")
