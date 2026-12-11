"""
The timetable of the background jobs. All of it is in this one file:

    Job 1  clean_sessions   every SESSION_CLEANUP_EVERY_MINUTES (10) minutes
    Job 2  export_catalog   every hour, exactly on the hour (02:00, 03:00, ...)
"""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def _add_jobs(scheduler):
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    from .excel_export import export_catalog
    from .session_cleanup import clean_sessions

    # coalesce + max_instances: if the computer was asleep, run once, not many times
    options = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 300}

    scheduler.add_job(
        clean_sessions,
        IntervalTrigger(minutes=max(1, settings.SESSION_CLEANUP_EVERY_MINUTES)),
        id="clean_sessions", **options,
    )

    minutes = settings.EXCEL_EXPORT_EVERY_MINUTES

    if minutes == 60:
        trigger = CronTrigger(minute=0)  # on the hour
    else:
        trigger = IntervalTrigger(minutes=max(1, minutes))

    scheduler.add_job(export_catalog, trigger, id="export_catalog", **options)


def start_background_scheduler():
    """Runs inside the web server process (used with runserver)."""
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        logger.warning("Background jobs are off: run  pip install apscheduler")
        return None

    scheduler = BackgroundScheduler(timezone=settings.TIME_ZONE)
    _add_jobs(scheduler)
    scheduler.start()
    logger.info("Background jobs started.")

    return scheduler


def run_blocking_scheduler():
    """Runs alone in its own terminal (used by  python manage.py run_jobs)."""
    from apscheduler.schedulers.blocking import BlockingScheduler

    scheduler = BlockingScheduler(timezone=settings.TIME_ZONE)
    _add_jobs(scheduler)
    scheduler.start()
