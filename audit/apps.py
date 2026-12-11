from django.apps import AppConfig


class AuditConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'audit'

    def ready(self):
        # Connect the signals that write the log (see signals.py)
        from . import signals  # noqa: F401
        signals.connect_tracked_models()
