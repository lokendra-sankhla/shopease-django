import secrets
from django.db import migrations

CHARS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def fill_codes(apps, schema_editor):
    """Give every product that already exists its short code."""
    Product = apps.get_model("products", "Product")
    taken = set(Product.objects.exclude(short_code__isnull=True).values_list("short_code", flat=True))

    for pk in Product.objects.filter(short_code__isnull=True).values_list("pk", flat=True):
        while True:
            code = "".join(secrets.choice(CHARS) for _ in range(6))

            if code not in taken:
                taken.add(code)
                break

        Product.objects.filter(pk=pk).update(short_code=code)


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0003_product_short_code'),
    ]

    operations = [
        migrations.RunPython(fill_codes, migrations.RunPython.noop),
    ]
