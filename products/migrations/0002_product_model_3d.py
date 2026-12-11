from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("products", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="model_3d",
            field=models.FileField(blank=True, upload_to="products/models/"),
        ),
    ]
