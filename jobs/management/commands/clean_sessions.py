from django.core.management.base import BaseCommand

from jobs.session_cleanup import clean_sessions


class Command(BaseCommand):
    help = "Log out idle users now (remove their sessions)."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"{clean_sessions()} session(s) removed."))
