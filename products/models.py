import random
import secrets
import string
from django.conf import settings
from django.db import models
from django.db.models import Avg, Count
from config.utils import make_unique_slug

# These words are used by other product URLs, so no product may use them as a slug
RESERVED_SLUGS = ("manage", "wishlist", "review")


# Create your models here.
class Brand(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(Brand, self.name, self.pk, "brand")

        super().save(*args, **kwargs)


# Letters and digits that cannot be mixed up (no 0/O, 1/l/I) for the short share link
SHORT_CODE_CHARS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
SHORT_CODE_LENGTH = 6


def new_short_code(model):
    """A random code nobody else has, e.g. "k3Dx9a" (used as /p/k3Dx9a/)."""
    for _ in range(20):
        code = "".join(secrets.choice(SHORT_CODE_CHARS) for _ in range(SHORT_CODE_LENGTH))

        if not model.objects.filter(short_code=code).exists():
            return code

    raise RuntimeError("Could not make a free short code.")


class Product(models.Model):
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120, unique=True, blank=True)

    # Short code for the share link (/p/<code>/). Made once and never changed,
    # so a shared link keeps working when the product is renamed.
    short_code = models.CharField(max_length=10, unique=True, null=True, blank=True, editable=False)

    category = models.ForeignKey(
        "categories.Category",
        on_delete=models.PROTECT,
        related_name="products",
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="products",
    )
    short_description = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)

    # price = MRP (the printed price), discount_price = the price the customer pays
    price = models.DecimalField(max_digits=10, decimal_places=2)
    discount_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )

    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)

    # One 3D model (.glb) per product, shown in a rotatable viewer
    model_3d = models.FileField(upload_to="products/models/", blank=True)

    # Kept up to date by update_product_rating() every time a review changes
    avg_rating = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    review_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gt=0),
                name="product_price_above_zero",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(discount_price__isnull=True)
                    | models.Q(discount_price__lt=models.F("price"))
                ),
                name="product_discount_price_below_price",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(
                Product, self.name, self.pk, "product", RESERVED_SLUGS
            )

        if not self.short_code:
            self.short_code = new_short_code(Product)

            # A save with update_fields must also save the new code
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = list(kwargs["update_fields"]) + ["short_code"]

        super().save(*args, **kwargs)

    # ---------- price ----------
    @property
    def selling_price(self):
        """The price the customer pays."""
        if self.discount_price is not None and self.discount_price < self.price:
            return self.discount_price

        return self.price

    @property
    def discount_percent(self):
        if self.selling_price < self.price:
            return int(round((self.price - self.selling_price) * 100 / self.price))

        return 0

    # ---------- images ----------
    @property
    def main_image(self):
        """The primary image (images are already sorted primary first)."""
        images = list(self.images.all())

        return images[0] if images else None

    # ---------- stock ----------
    @property
    def total_stock(self):
        return sum(
            variant.stock for variant in self.variants.all() if variant.is_active
        )

    @property
    def quick_add_variant(self):
        """
        The only variant, when the product has exactly one and it is in stock.
        The product card can then add it to the cart directly.
        """
        variants = [variant for variant in self.variants.all() if variant.is_active]

        if len(variants) == 1 and variants[0].stock > 0:
            return variants[0]

        return None

    @property
    def stock_status(self):
        """'out', 'low' or 'in'."""
        stock = self.total_stock

        if stock <= 0:
            return "out"

        if stock <= getattr(settings, "LOW_STOCK_LIMIT", 5):
            return "low"

        return "in"


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/")
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_primary", "sort_order", "pk"]

    def __str__(self):
        return f"{self.product.name} image {self.pk}"


def generate_sku():
    while True:
        characters = string.ascii_uppercase + string.digits
        random_part = ''.join(random.choices(characters, k=8))

        sku = f"SKU-{random_part}"

        if not ProductVariant.objects.filter(sku=sku).exists():
            return sku


class ProductVariant(models.Model):
    """
    Every product has at least one variant. SKU and stock live here,
    because stock is counted per size and colour.
    A product without sizes or colours has one variant with both empty.
    """
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.CharField(max_length=30, blank=True)
    color = models.CharField(max_length=30, blank=True)
    sku = models.CharField(max_length=50, unique=True, default=generate_sku)
    # Added to the product price (for example XL costs 100 more)
    extra_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    stock = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "size", "color"],
                name="unique_variant_per_product",
            ),
            models.CheckConstraint(
                condition=models.Q(extra_price__gte=0),
                name="variant_extra_price_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.product.name} ({self.label})"

    @property
    def label(self):
        parts = [part for part in (self.size, self.color) if part]

        return " / ".join(parts) if parts else "Default"

    @property
    def selling_price(self):
        return self.product.selling_price + self.extra_price

    @property
    def mrp(self):
        return self.product.price + self.extra_price


class Review(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "user"],
                name="one_review_per_user_per_product",
            ),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1) & models.Q(rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
        ]

    def __str__(self):
        return f"{self.product.name} - {self.rating} stars"


def update_product_rating(product):
    """Recalculate the average rating and review count of a product."""
    result = Review.objects.filter(product=product).aggregate(
        average=Avg("rating"),
        total=Count("id"),
    )

    product.avg_rating = round(result["average"] or 0, 2)
    product.review_count = result["total"]
    product.save(update_fields=["avg_rating", "review_count", "updated_at"])


class Wishlist(models.Model):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="wishlisted_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product"],
                name="unique_wishlist_item",
            ),
        ]

    def __str__(self):
        return f"{self.user.email} - {self.product.name}"
