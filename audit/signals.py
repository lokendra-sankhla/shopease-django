"""
Writes the audit log for every change to the tracked models.

Only the fields listed here are ever recorded, so passwords, addresses, phone
numbers and payment ids cannot end up in the log. To track another model, add it
to TRACKED. The cart, the wishlist and order items are left out on purpose:
they change on every click and say nothing about what an admin did.
"""
from decimal import Decimal
from django.apps import apps
from django.db.models.fields.files import FieldFile
from django.db.models.signals import post_delete, post_save, pre_save
from .utils import log_event

SECRET_FIELDS = {"password"}
MAX_TEXT = 200

TRACKED = {
    "accounts.User": {
        "module": "Accounts", "name": "User",
        "fields": ["name", "email", "role", "is_active", "is_guest", "password"],
        "label": lambda o: f"{o.name} ({o.email})",
    },
    "categories.Category": {
        "module": "Categories", "name": "Category",
        "fields": ["name", "parent", "is_active", "description", "image"],
        "label": lambda o: o.name,
    },
    "products.Brand": {
        "module": "Products", "name": "Brand",
        "fields": ["name", "is_active"],
        "label": lambda o: o.name,
    },
    "products.Product": {
        "module": "Products", "name": "Product",
        "fields": ["name", "category", "brand", "price", "discount_price",
                   "short_description", "is_active", "is_featured", "model_3d"],
        "label": lambda o: o.name,
    },
    "products.ProductVariant": {
        "module": "Products", "name": "Stock / SKU",
        "fields": ["sku", "stock", "is_active"],
        "label": lambda o: f"{o.product.name} (SKU {o.sku})",
    },
    "products.ProductImage": {
        "module": "Products", "name": "Product picture",
        "fields": ["image", "is_primary"],
        "label": lambda o: f"Picture of {o.product.name}",
    },
    "products.Review": {
        "module": "Reviews", "name": "Review",
        "fields": ["rating", "comment"],
        "label": lambda o: f"{o.rating}/5 on {o.product.name} by {o.user.name}",
    },
    "orders.Order": {
        "module": "Orders", "name": "Order",
        "fields": ["status", "payment_method", "payment_status", "total"],
        "label": lambda o: f"{o.order_number} ({o.customer_name})",
        "create_summary": lambda o: f"Order {o.order_number} placed",
    },
}


def _model_key(instance):
    return f"{instance._meta.app_label}.{instance._meta.object_name}"


def _label(config, instance):
    """The name of the record. Never fails: a deleted parent falls back to its id."""
    try:
        return config["label"](instance)
    except Exception:
        return f"{config['name']} #{instance.pk}"


def _value(instance, name):
    """A field as short readable text (so two values can be compared and shown)."""
    field = instance._meta.get_field(name)

    if field.many_to_one:
        try:
            related = getattr(instance, name)
        except Exception:
            related = None

        return str(related) if related is not None else "—"

    value = getattr(instance, name)

    if isinstance(value, FieldFile):
        return value.name or "—"

    try:
        value = field.to_python(value)
    except Exception:
        pass

    if value is None or value == "":
        return "—"

    if isinstance(value, bool):
        return "Yes" if value else "No"

    if isinstance(value, Decimal) and field.decimal_places is not None:
        value = value.quantize(Decimal(1).scaleb(-field.decimal_places))

    if field.choices:
        value = dict(field.flatchoices).get(value, value)

    return " ".join(str(value).split())[:MAX_TEXT]


def _snapshot(instance, names):
    return {name: _value(instance, name) for name in names}


def _label_of(instance, name):
    return str(instance._meta.get_field(name).verbose_name).capitalize()


def _entry(instance, name, old, new):
    if name in SECRET_FIELDS:
        old, new = "••••••", "changed"

    return {"field": name, "label": _label_of(instance, name), "old": old, "new": new}


# ---------- signal handlers ----------

def before_save(sender, instance, raw=False, update_fields=None, **kwargs):
    """Remember the values as they are in the database now, to see what the save changes."""
    instance._audit_before = None

    if raw or instance.pk is None:
        return

    config = TRACKED[_model_key(instance)]
    names = config["fields"]

    # A save of only other fields (for example the rating of a product) is not logged
    if update_fields is not None:
        names = [name for name in names if name in update_fields]

        if not names:
            return

    old = sender._default_manager.filter(pk=instance.pk).first()

    if old is not None:
        instance._audit_before = _snapshot(old, names)


def after_save(sender, instance, created, raw=False, **kwargs):

    if raw:
        return

    config = TRACKED[_model_key(instance)]
    label = _label(config, instance)

    if created:
        changes = [
            _entry(instance, name, "", value)
            for name, value in _snapshot(instance, config["fields"]).items()
            if value != "—" and name not in SECRET_FIELDS
        ]
        summary = config["create_summary"](instance) if "create_summary" in config else f"{config['name']} created"

        log_event("create", config["module"], summary=summary, object_type=config["name"],
                  object_id=instance.pk, object_repr=label, changes=changes)
        return

    before = getattr(instance, "_audit_before", None)

    if before is None:
        return

    after = _snapshot(instance, list(before))
    changes = [_entry(instance, name, before[name], after[name]) for name in before if before[name] != after[name]]

    if not changes:
        return

    names = ", ".join(change["label"] for change in changes)

    log_event("update", config["module"], summary=f"{config['name']} updated: {names}",
              object_type=config["name"], object_id=instance.pk, object_repr=label, changes=changes)


def after_delete(sender, instance, **kwargs):

    config = TRACKED[_model_key(instance)]

    changes = [
        _entry(instance, name, value, "")
        for name, value in _snapshot(instance, config["fields"]).items()
        if value != "—" and name not in SECRET_FIELDS
    ]

    log_event("delete", config["module"], summary=f"{config['name']} deleted", object_type=config["name"],
              object_id=instance.pk, object_repr=_label(config, instance), changes=changes)


def connect_tracked_models():
    for key in TRACKED:
        model = apps.get_model(key)

        pre_save.connect(before_save, sender=model, dispatch_uid=f"audit-before-{key}")
        post_save.connect(after_save, sender=model, dispatch_uid=f"audit-save-{key}")
        post_delete.connect(after_delete, sender=model, dispatch_uid=f"audit-delete-{key}")
