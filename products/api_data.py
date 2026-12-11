"""
API mode: turn the API's plain dictionaries into what the existing templates expect.

The templates were written for model objects (product.main_image.image.url,
product.brand.name, product.quick_add_variant.pk ...). Django templates read a
dictionary key the same way they read an attribute, so a dictionary with the
same shape works without touching any template. These functions build that shape.
"""
from datetime import datetime
from decimal import Decimal

from config.data_source import ApiUnavailable

from .utils import star_icons


class Related(list):
    """A list that also answers .all, like a related manager (category.children.all)."""

    def all(self):
        return self


def _money(value):
    return Decimal(str(value))


def _url(value):
    """A picture or file address -> {'url': ...}, like an ImageField; None when there is none."""
    return {"url": value} if value else None


def card_row(data):
    """One product of a list (the API's ProductCard) -> what _product_card.html reads."""
    # The API must be new enough to say which variant the cart icon adds
    if "quick_add_variant_id" not in data:
        raise ApiUnavailable("The API is out of date (no quick_add_variant_id): restart uvicorn.")

    row = dict(data)

    row.update({
        "encrypted_pk": data["id"],
        "price": _money(data["price"]),
        "selling_price": _money(data["selling_price"]),
        "avg_rating": data["rating"],
        "stars": star_icons(data["rating"]),
        "brand": {"name": data["brand"]} if data.get("brand") else None,
        "category": {"name": data["category"], "slug": data["category_slug"]},
        "model_3d": bool(data.get("is_3d")),
        "main_image": {"image": _url(data.get("image"))} if data.get("image") else None,
        "quick_add_variant": {"pk": data["quick_add_variant_id"]} if data["quick_add_variant_id"] else None,
    })

    return row


def review_row(data):
    """One review of the product page."""
    return {
        **data,
        "pk": data["id"],
        "encrypted_pk": data["id"],
        "stars": star_icons(data["rating"]),
        "user": {"name": data["user"]},
        "created_at": datetime.fromisoformat(data["created_at"]),
    }


def detail_row(data):
    """The product of the product page (the API's ProductDetail)."""
    if "variant_id" not in data:
        raise ApiUnavailable("The API is out of date (no variant_id): restart uvicorn.")

    row = card_row(data)
    row["model_3d"] = _url(data.get("model_3d"))     # the page reads product.model_3d.url

    return row


def variant_row(data):
    """The one variant (SKU and stock), or None when the product has none."""
    if not data.get("variant_id"):
        return None

    return {"pk": data["variant_id"], "sku": data["sku"], "stock": data["stock"]}


def image_rows(data):
    """The pictures of the product page (image.image.url)."""
    return [{"pk": image["id"], "is_primary": image["is_primary"], "image": {"url": image["url"]}}
            for image in data.get("images", [])]


def category_info(data, parent_id=None):
    """A category (or sub category) with image.url and parent_id, like the model."""
    return {**data, "image": _url(data.get("image")), "parent_id": parent_id}


def category_node(data):
    """A category of the tree, its children reachable as category.children.all."""
    node = category_info(data)
    node["children"] = Related(category_node(child) for child in data.get("children", []))

    return node
