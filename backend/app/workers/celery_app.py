import logging
from datetime import datetime, timezone

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init, worker_ready

from app.config import settings

logger = logging.getLogger(__name__)

celery_app = Celery(
    "recall",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",

    # Timezone
    timezone="UTC",
    enable_utc=True,

    # Reliability
    task_track_started=True,
    task_acks_late=True,           # only ack after task finishes — safe on worker crash
    worker_prefetch_multiplier=1,  # one task at a time per worker slot

    # Routing
    task_routes={
        "app.workers.tasks.process_meeting": {"queue": "transcription"},
        "app.workers.tasks.summarize_meeting": {"queue": "default"},
        "embed_meeting": {"queue": "default"},
        "apply_retention": {"queue": "default"},
    },

    # Periodic tasks (run by `celery beat`). The retention task is a no-op
    # unless retention_mode/retention_days are configured, so it's safe to
    # schedule unconditionally.
    beat_schedule={
        "apply-retention-daily": {
            "task": "apply_retention",
            "schedule": crontab(hour="3", minute="30"),  # 03:30 UTC daily
        },
    },

    # Timeouts — large files with diarization can take several hours
    task_soft_time_limit=21600,    # soft limit: 6 hours
    task_time_limit=25200,         # hard kill: 7 hours

    # Result expiry
    result_expires=86400,          # keep results for 24 h
)


def _load_db_settings() -> None:
    """
    Apply DB-stored settings overrides (set from the admin UI) on top of the
    env defaults, same as FastAPI does on startup. This is how USE_DIARIZATION,
    WHISPER_COMPUTE_TYPE, the HuggingFace token etc. reach the worker without a
    full redeploy.
    """
    from app.database import get_sync_session
    from app import models

    changed: set[str] = set()
    try:
        with get_sync_session() as db:
            rows = db.query(models.AppSetting).all()
            for row in rows:
                if not hasattr(settings, row.key):
                    continue
                current = getattr(settings, row.key)
                if isinstance(current, bool):
                    coerced = row.value.lower() in ("true", "1", "yes")
                elif isinstance(current, int):
                    coerced = int(row.value)
                elif isinstance(current, float):
                    coerced = float(row.value)
                else:
                    coerced = row.value
                setattr(settings, row.key, coerced)
                changed.add(row.key)
                shown = "***" if "token" in row.key or "secret" in row.key else coerced
                logger.info(f"[worker config] DB override: {row.key} = {shown}")
    except Exception:
        logger.warning("[worker config] Could not load DB settings — using env defaults", exc_info=True)
        return

    # Clear the cached Whisper model if compute settings changed
    if changed & {"whisper_model", "whisper_device", "whisper_compute_type"}:
        try:
            from app.services.transcription import _get_model
            _get_model.cache_clear()
        except Exception:
            pass


@worker_process_init.connect
def apply_db_settings_in_child(**kwargs):
    """
    Tasks run in prefork pool processes, which are forked before worker_ready
    fires, so overrides applied in the main process never reached them. Load
    the overrides in every pool process as it starts (and whenever one is
    replaced). Drop the DB pool inherited from the parent first: connections
    must not be shared across a fork.
    """
    try:
        from app.database import sync_engine
        sync_engine.dispose(close=False)
    except Exception:
        pass
    _load_db_settings()


@worker_ready.connect
def apply_db_settings(**kwargs):
    """Main process: log which overrides are in effect at startup."""
    _load_db_settings()


@worker_ready.connect
def cleanup_stuck_jobs(**kwargs):
    """
    On worker (re)start, mark any jobs that were left in 'processing' state
    as failed. These are jobs that were in-flight when the worker previously
    crashed or was restarted.
    """
    from app.database import get_sync_session
    from app import models

    with get_sync_session() as db:
        stuck = (
            db.query(models.Job)
            .filter(models.Job.status == models.JobStatus.processing)
            .all()
        )
        if not stuck:
            return

        logger.warning(f"[startup] Found {len(stuck)} stuck job(s) — marking failed")
        for job in stuck:
            job.status = models.JobStatus.failed
            job.error_info = {"error": "Worker restarted while job was in progress"}
            job.completed_at = datetime.now(timezone.utc)

            meeting = db.get(models.Meeting, job.meeting_id)
            if meeting and meeting.status == models.MeetingStatus.processing:
                meeting.status = models.MeetingStatus.failed

        db.commit()
        logger.info(f"[startup] Cleaned up {len(stuck)} stuck job(s)")
