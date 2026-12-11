import os
import sys

from django.apps import AppConfig


class JobsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "jobs"

    def ready(self):
        """
        Start the background jobs together with `python manage.py runserver`.

        runserver starts two processes (a watcher and the real server); the jobs
        must start only in the real one, otherwise every job would run twice.
        In production run `python manage.py run_jobs` instead (see jobs/README).
        """
        from django.conf import settings

        if not getattr(settings, "JOBS_ENABLED", True):
            return

        if "runserver" not in sys.argv:
            return

        is_real_server = os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv

        if not is_real_server:
            return

        from .scheduler import start_background_scheduler

        start_background_scheduler()
