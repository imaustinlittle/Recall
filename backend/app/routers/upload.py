import uuid
import logging
from pathlib import Path

import magic
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_async_db
from app.deps import get_current_user
from app.config import settings
from app import models
from app.schemas.job import JobOut
from app.workers.tasks import process_meeting

router = APIRouter()
logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".mp4", ".mov", ".webm", ".ogg", ".flac",
    # Common phone call-recorder formats
    ".aac", ".amr", ".3gp", ".opus",
}

ALLOWED_MIMES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/mp4",
    "audio/x-m4a",
    "audio/aac",
    "video/mp4",
    "video/quicktime",
    "video/webm",
    "audio/ogg",
    "audio/flac",
    "audio/x-flac",
    "application/ogg",
    # Phone call-recorder formats
    "audio/x-hx-aac-adts",
    "audio/aacp",
    "audio/amr",
    "audio/3gpp",
    "video/3gpp",
    "audio/opus",
}


def _safe_filename(raw: str | None, fallback: str) -> str:
    """Strip path components and limit length to protect the DB column (500 chars)."""
    if not raw:
        return fallback
    name = Path(raw).name  # strip any directory traversal
    return name[:255] if name else fallback


async def ingest_media(
    db: AsyncSession,
    meeting: models.Meeting,
    file: UploadFile,
    layout: str | None,
) -> models.Job:
    """
    Save an uploaded recording for `meeting`, record it, and queue transcription.
    Shared by the browser upload route and the desktop agent route. The caller
    has already checked that the meeting belongs to the right user.
    """
    meeting_id = meeting.id
    # Reject if a job is already active for this meeting
    active = await db.execute(
        select(models.Job).where(
            models.Job.meeting_id == meeting_id,
            models.Job.status.in_([models.JobStatus.queued, models.JobStatus.processing]),
        )
    )
    if active.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="A transcription job is already active for this meeting",
        )

    # Validate file extension
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported format '{suffix}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    # Stream file to disk — never load large files fully into memory
    dest_dir = Path(settings.media_root) / str(meeting_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4()
    dest_path = dest_dir / f"{file_id}{suffix}"

    try:
        bytes_written = 0
        max_bytes = settings.max_upload_bytes
        with dest_path.open("wb") as f:
            while chunk := file.file.read(1024 * 1024):  # 1 MB chunks
                bytes_written += len(chunk)
                if bytes_written > max_bytes:
                    dest_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum size of {max_bytes // (1024**3)} GB",
                    )
                f.write(chunk)
    except HTTPException:
        raise
    except Exception:
        dest_path.unlink(missing_ok=True)
        logger.exception(f"Failed to save upload for meeting {meeting_id}")
        raise HTTPException(status_code=500, detail="Failed to save file")

    # Validate actual MIME type against file content (not just extension)
    detected_mime = magic.from_file(str(dest_path), mime=True)
    if detected_mime not in ALLOWED_MIMES:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail=f"File content type '{detected_mime}' is not an accepted audio/video format",
        )

    # A dual-channel recording must really have two channels, otherwise the
    # worker would transcribe one side and call the other side empty.
    if layout == "dual":
        from app.services.channels import channel_count
        if channel_count(str(dest_path)) < 2:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=422,
                detail="Dual-channel layout needs a stereo recording (me on the left, them on the right)",
            )

    file_size = dest_path.stat().st_size
    logger.info(
        f"Saved upload: {dest_path} ({file_size:,} bytes, mime={detected_mime}, layout={layout})"
    )

    # Persist MediaFile record
    media = models.MediaFile(
        id=file_id,
        meeting_id=meeting_id,
        file_path=str(dest_path),
        original_filename=_safe_filename(file.filename, f"{file_id}{suffix}"),
        mime_type=detected_mime,
        file_size_bytes=file_size,
        storage_backend=settings.storage_backend,
        channel_layout=layout,
    )
    db.add(media)

    # Update meeting status
    meeting.status = models.MeetingStatus.queued

    # Create job record
    job = models.Job(
        meeting_id=meeting_id,
        job_type=models.JobType.transcription,
        status=models.JobStatus.queued,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    # Dispatch Celery task (non-blocking)
    task = process_meeting.apply_async(
        args=[str(meeting_id), str(file_id)],
        queue="transcription",
    )
    job.celery_task_id = task.id
    await db.commit()
    await db.refresh(job)

    logger.info(f"Queued transcription task {task.id} for meeting {meeting_id}")
    return job


@router.post("/meetings/{meeting_id}/upload", response_model=JobOut)
async def upload_media(
    meeting_id: uuid.UUID,
    file: UploadFile = File(...),
    layout: str | None = Form(None),
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    # "dual" = stereo call recording, me on the left channel and them on the right
    if layout not in (None, "", "dual"):
        raise HTTPException(status_code=422, detail="layout must be 'dual' or omitted")
    layout = layout or None

    # Verify meeting ownership
    result = await db.execute(
        select(models.Meeting).where(
            models.Meeting.id == meeting_id,
            models.Meeting.user_id == current_user.id,
        )
    )
    meeting = result.scalar_one_or_none()
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found")

    return await ingest_media(db, meeting, file, layout)


@router.post("/meetings/{meeting_id}/reprocess", response_model=JobOut)
async def reprocess_meeting(
    meeting_id: uuid.UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    """Run the stored recording through the pipeline again (e.g. after
    turning diarization on). Replaces the transcript, speakers, summary and
    chat index; notes and meeting details are kept."""
    result = await db.execute(
        select(models.Meeting).where(
            models.Meeting.id == meeting_id,
            models.Meeting.user_id == current_user.id,
        )
    )
    meeting = result.scalar_one_or_none()
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found")

    jobs = (
        await db.execute(
            select(models.Job)
            .where(models.Job.meeting_id == meeting_id)
            .order_by(models.Job.created_at.desc())
        )
    ).scalars().all()
    if any(j.status in (models.JobStatus.queued, models.JobStatus.processing) for j in jobs):
        raise HTTPException(
            status_code=409,
            detail="A transcription job is already active for this meeting",
        )

    media = (
        await db.execute(
            select(models.MediaFile)
            .where(models.MediaFile.meeting_id == meeting_id)
            .order_by(models.MediaFile.uploaded_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if not media:
        raise HTTPException(status_code=422, detail="This meeting has no recording to reprocess")
    if not Path(media.file_path).is_file():
        raise HTTPException(
            status_code=422,
            detail="The recording file is no longer on disk; upload it again instead",
        )

    # Reuse the existing job row: process_meeting looks the job up by meeting_id.
    job = jobs[0] if jobs else None
    if job is None:
        job = models.Job(meeting_id=meeting_id, job_type=models.JobType.transcription)
        db.add(job)
    job.status = models.JobStatus.queued
    job.progress = 0.0
    job.message = "Queued for reprocessing"
    job.error_info = None
    job.started_at = None
    job.completed_at = None
    meeting.status = models.MeetingStatus.queued
    await db.commit()
    await db.refresh(job)

    task = process_meeting.apply_async(
        args=[str(meeting_id), str(media.id)],
        queue="transcription",
    )
    job.celery_task_id = task.id
    await db.commit()
    await db.refresh(job)

    logger.info(f"Queued reprocess task {task.id} for meeting {meeting_id}")
    return job


@router.get("/meetings/{meeting_id}/media")
async def list_media(
    meeting_id: uuid.UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(
        select(models.MediaFile)
        .join(models.Meeting)
        .where(
            models.MediaFile.meeting_id == meeting_id,
            models.Meeting.user_id == current_user.id,
        )
    )
    return result.scalars().all()
