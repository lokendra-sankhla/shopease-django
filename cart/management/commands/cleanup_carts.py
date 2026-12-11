from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from cart.models import Cart


class Command(BaseCommand):
    help = "Delete visitor carts that were not used for 30 days (run it once a day)."

    def handle(self, *args, **options):
        limit = timezone.now() - timedelta(days=30)

        deleted, _ = Cart.objects.filter(user__isnull=True, updated_at__lt=limit).delete()

        self.stdout.write(f"Deleted {deleted} old record(s).")
