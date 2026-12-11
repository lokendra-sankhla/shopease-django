from django.core.management.base import BaseCommand

from jobs.scheduler import run_blocking_scheduler


class Command(BaseCommand):
    help = "Run the background jobs in this terminal (for production). Stop with Ctrl+C."

    def handle(self, *args, **options):
        self.stdout.write("Background jobs running. Press Ctrl+C to stop.")

        try:
            run_blocking_scheduler()
        except (KeyboardInterrupt, SystemExit):
            self.stdout.write("Stopped.")
