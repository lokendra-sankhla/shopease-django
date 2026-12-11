from django.core.management.base import BaseCommand

from jobs.excel_export import export_catalog


class Command(BaseCommand):
    help = "Save the catalogue as an Excel file in the excel folder right now."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Saved {export_catalog()}"))
