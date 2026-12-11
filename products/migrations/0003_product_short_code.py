from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0002_product_model_3d'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='short_code',
            field=models.CharField(blank=True, editable=False, max_length=10, null=True, unique=True),
        ),
    ]
