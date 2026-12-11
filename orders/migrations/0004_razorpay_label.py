from django.db import migrations, models


class Migration(migrations.Migration):
    """Only the label of the online payment choice changed (Stripe -> Razorpay). No data changes."""

    dependencies = [
        ("orders", "0003_order_paid_at"),
    ]

    operations = [
        migrations.AlterField(
            model_name="order",
            name="payment_method",
            field=models.CharField(
                choices=[
                    ("cod", "Cash on Delivery"),
                    ("stripe", "Card / UPI / Netbanking (Razorpay)"),
                ],
                default="cod",
                max_length=20,
            ),
        ),
    ]
