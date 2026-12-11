from django.db import migrations, models


def backfill_paid_at(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    Order.objects.filter(payment_status="paid", paid_at__isnull=True).update(
        paid_at=models.F("updated_at")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0002_stripe_payment"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="paid_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="order",
            index=models.Index(fields=["paid_at"], name="orders_orde_paid_at_idx"),
        ),
        migrations.RunPython(backfill_paid_at, migrations.RunPython.noop),
    ]
