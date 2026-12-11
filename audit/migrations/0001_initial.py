import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='AuditLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('user_name', models.CharField(blank=True, max_length=100)),
                ('user_email', models.CharField(blank=True, max_length=254)),
                ('user_role', models.CharField(blank=True, max_length=20)),
                ('action', models.CharField(choices=[('create', 'Created'), ('update', 'Updated'), ('delete', 'Deleted'), ('login', 'Login'), ('login_failed', 'Failed login'), ('logout', 'Logout'), ('export', 'Exported')], db_index=True, max_length=20)),
                ('module', models.CharField(choices=[('Security', 'Security'), ('Accounts', 'Accounts'), ('Categories', 'Categories'), ('Products', 'Products'), ('Orders', 'Orders'), ('Reviews', 'Reviews'), ('Audit', 'Audit')], db_index=True, max_length=30)),
                ('object_type', models.CharField(blank=True, max_length=50)),
                ('object_id', models.CharField(blank=True, max_length=30)),
                ('object_repr', models.CharField(blank=True, max_length=255)),
                ('summary', models.CharField(blank=True, max_length=255)),
                ('changes', models.JSONField(blank=True, default=list)),
                ('ip_address', models.GenericIPAddressField(blank=True, null=True)),
                ('path', models.CharField(blank=True, max_length=255)),
                ('method', models.CharField(blank=True, max_length=10)),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='audit_logs', to='accounts.user')),
            ],
            options={
                'ordering': ['-created_at', '-pk'],
            },
        ),
    ]
