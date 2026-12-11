from django.db.models import Count
from .models import Category


def category_menu(request):
    """
    Gives every page the category tree for the sidebar.
    The category being viewed and all its parents get in_path = True,
    so the sidebar can show them as active.
    """
    # One query for all active categories
    rows = list(
        Category.objects.filter(is_active=True).values("pk", "name", "slug", "parent_id")
    )

    nodes = {
        row["pk"]: {
            "pk": row["pk"],
            "name": row["name"],
            "slug": row["slug"],
            "parent_id": row["parent_id"],
            "children": [],
            "product_count": 0,
            "in_path": False,
            "is_current": False,
        }
        for row in rows
    }

    # Build the tree. A category whose parent is inactive is never attached, so it stays hidden.
    tree = []

    for row in rows:
        node = nodes[row["pk"]]

        if row["parent_id"] is None:
            tree.append(node)
        elif row["parent_id"] in nodes:
            nodes[row["parent_id"]]["children"].append(node)

    # ---------- Product counts (a category counts its subcategories too) ----------
    # One grouped query; the products a customer can see (active product, active category)
    from products.models import Product

    own = dict(
        Product.objects.filter(is_active=True, category__is_active=True)
        .order_by()                      # no default ordering: it would split the groups
        .values_list("category_id")
        .annotate(total=Count("pk"))
    )

    def add_up(node):
        total = own.get(node["pk"], 0)

        for child in node["children"]:
            total += add_up(child)

        node["product_count"] = total
        return total

    for top in tree:
        add_up(top)

    # ---------- Which category is the visitor on? ----------
    current = None
    match = request.resolver_match         # empty on some error pages

    if match is not None:

        if match.url_name == "category_detail":
            slug = match.kwargs.get("slug")
            current = next((n for n in nodes.values() if n["slug"] == slug), None)

        elif match.url_name == "product_list":
            slug = request.GET.get("category", "")
            current = next((n for n in nodes.values() if n["slug"] == slug), None)

        elif match.url_name == "product_detail":
            from products.models import Product

            category_id = (
                Product.objects.filter(slug=match.kwargs.get("slug"))
                .values_list("category_id", flat=True)
                .first()
            )
            current = nodes.get(category_id)

    # Mark the category and all its parents
    if current is not None:
        current["is_current"] = True

    node = current

    while node is not None:
        node["in_path"] = True
        node = nodes.get(node["parent_id"])

    return {
        "category_menu": tree,
        "category_menu_open": current is not None,
    }