import logging
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler

from kidsnews.config import settings
from kidsnews.pipeline.runner import PipelineRunner
from kidsnews.utils.logging import setup_logging

logger = logging.getLogger(__name__)


def run_daily_pipeline() -> None:
    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logger.info(
        "Daily pipeline fired — date=%s max_workers=%d",
        date, settings.pipeline_max_workers,
    )
    runner = PipelineRunner()
    deliveries = runner.run_all_active_children(date)

    sent    = sum(1 for d in deliveries if d.status == "sent")
    failed  = sum(1 for d in deliveries if d.status == "failed")
    skipped = sum(1 for d in deliveries if d.status == "skipped")
    logger.info(
        "Pipeline complete — sent=%d failed=%d skipped=%d total=%d",
        sent, failed, skipped, len(deliveries),
    )


def start() -> None:
    setup_logging()
    logger.info(
        "Scheduler starting — daily pipeline at %02d:%02d UTC  (max_workers=%d)",
        settings.pipeline_hour,
        settings.pipeline_minute,
        settings.pipeline_max_workers,
    )

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        run_daily_pipeline,
        "cron",
        hour=settings.pipeline_hour,
        minute=settings.pipeline_minute,
        id="daily_pipeline",
    )

    # Log next scheduled run time on startup
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


if __name__ == "__main__":
    start()
