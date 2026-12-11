from decimal import Decimal
from django.db import models


# Order of the statuses: an order only moves forward (or is cancelled)
STATUS_FLOW = ["placed", "confirmed", "shipped", "delivered"]

STATUS_CHOICES = [
    ("placed", "Placed"),
    ("confirmed", "Confirmed"),
    ("shipped", "Shipped"),
    ("delivered", "Delivered"),
    ("cancelled", "Cancelled"),
]

PAYMENT_STATUS_CHOICES = [
    ("pending", "Pending"),
    ("paid", "Paid"),
    ("failed", "Failed"),
    ("refunded", "Refunded"),
]

PAYMENT_METHOD_CHOICES = [
    ("cod", "Cash on Delivery"),
    ("stripe", "Card / UPI / Netbanking (Razorpay)"),
]

# The customer may cancel only until the order is shipped
CUSTOMER_CANCEL_STATUSES = ("placed", "confirmed")

# The admin may cancel until the order is delivered
ADMIN_CANCEL_STATUSES = ("placed", "confirmed", "shipped")


class Order(models.Model):
    order_number = models.CharField(max_length=20, unique=True, editable=False)

    # A guest is a real User row too (is_guest = True)
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="orders",
    )

    # Details of the customer and the address are copied here,
    # so they never change when the user edits their account later
    customer_name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=15)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=60)
    state = models.CharField(max_length=60)
    pincode = models.CharField(max_length=6)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="placed")
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES, default="cod"
    )
    payment_status = models.CharField(
        max_length=20, choices=PAYMENT_STATUS_CHOICES, default="pending"
    )

    # Online payment (Razorpay; the names are old): the Razorpay order id of the
    # payment, and the Razorpay payment id (needed for a refund)
    stripe_session_id = models.CharField(max_length=255, blank=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True)

    # Saved at the time of ordering
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    savings = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=10, decimal_places=2)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # When the money was received: Stripe payment success, or COD handed over
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["created_at"]), models.Index(fields=["paid_at"], name="orders_orde_paid_at_idx")]

    def __str__(self):
        return self.order_number

    # ---------- what may be done with this order ----------
    @property
    def can_customer_cancel(self):
        return self.status in CUSTOMER_CANCEL_STATUSES

    @property
    def can_admin_cancel(self):
        return self.status in ADMIN_CANCEL_STATUSES

    @property
    def needs_online_payment(self):
        """A Stripe order that is still waiting for its payment."""
        return (
            self.payment_method == "stripe"
            and self.payment_status in ("pending", "failed")
            and self.status != "cancelled"
        )

    @property
    def next_statuses(self):
        """Statuses the admin can move this order to: only forward."""
        if self.status not in STATUS_FLOW:
            return []

        later = STATUS_FLOW[STATUS_FLOW.index(self.status) + 1:]
        labels = dict(STATUS_CHOICES)

        return [(value, labels[value]) for value in later]

    @property
    def item_count(self):
        return sum(item.quantity for item in self.items.all())

    @property
    def status_badge(self):
        return {
            "placed": "secondary",
            "confirmed": "info",
            "shipped": "primary",
            "delivered": "success",
            "cancelled": "danger",
        }.get(self.status, "secondary")


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")

    # The variant may be deleted later; the copied details below stay
    variant = models.ForeignKey(
        "products.ProductVariant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
    )

    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=50)
    size = models.CharField(max_length=30, blank=True)
    color = models.CharField(max_length=30, blank=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    mrp = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="order_item_quantity_at_least_one",
            ),
        ]

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    @property
    def image(self):
        """
        The main image of the product, or None when the variant (or the
        product) was deleted or has no image.
        """
        if self.variant is None:
            return None

        return self.variant.product.main_image

    @property
    def option_label(self):
        parts = [part for part in (self.size, self.color) if part]

        return " / ".join(parts)


def has_successful_order(user_id):
    """
    True when the user has an order that went through: Cash on Delivery,
    or an online payment that was paid. A guest who has one may create a password.
    """
    successful = models.Q(payment_method="cod") | models.Q(payment_status__in=["paid", "refunded"])

    return Order.objects.filter(user_id=user_id).filter(successful).exists()
