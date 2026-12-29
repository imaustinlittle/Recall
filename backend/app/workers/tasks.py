import uuid
import json
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import redis as redis_client
from sqlalchemy import func

from app.workers.celery_app import celery_app
from app.config import settings
from app.database import get_sync_session
from app import models

_redis = redis_client.from_url(settings.redis_url)


def _publish_job(job: models.Job) -> None:
    """Push a job-state snapshot to the Redis pub/sub channel for this job."""
    payload = json.dumps({
        "id": str(job.id),
        "status": job.status.value,
        "progress": job.progress,
        "message": job.message,
        "error_info": job.error_info,
    })
    _redis.publish(f"job:{job.id}", payload)

logger = logging.getLogger(__name__)

# Default speaker colours (cycles if more than 8 speakers detected)
SPEAKER_COLORS = [
    "#6366f1",  # indigo
    "#f59e0b",  # amber
    "#10b981",  # emerald
    "#ef4444",  # red
    "#8b5cf6",  # violet
    "#06b6d4",  # cyan
    "#f97316",  # orange
    "#84cc16",  # lime
]


# Diarization upper bound for phone calls. It is a ceiling, not a target:
# pyannote still estimates the real count. A call can have more than two
# voices (an IVR menu, a transfer, a conference line), and a ceiling below
# the real count forces distinct voices to be merged.
CALL_MAX_SPEAKERS = 8


def _labels_in_order(segments: list[dict]) -> list[str]:
    """Speaker labels in order of first appearance, so Speaker 1 is whoever
    talks first (pyannote's own label order is arbitrary)."""
    return list(dict.fromkeys(
        s["speaker_label"] for s in segments if s.get("speaker_label")
    ))


def _dual_display_name(label: str, meeting) -> str:
    """Speaker names for a dual-channel call: ME is "Me", THEM is the contact."""
    if label == "ME":
        return "Me"
    contact = (getattr(meeting, "contact_name", None) or "").strip()
    return contact or "Caller"


def _clear_previous_transcript(db, meeting_uuid: uuid.UUID) -> None:
    """Remove transcript output from an earlier run of this meeting.

    Deletes segments before speakers (segments reference speakers), then the
    chat chunks built from them, and clears the summary so it is regenerated.
    Notes, title, tags and call details are left alone.
    """
    removed = {}
    for model in (models.TranscriptSegment, models.Speaker, models.TranscriptChunk):
        removed[model.__name__] = (
            db.query(model)
            .filter(model.meeting_id == meeting_uuid)
            .delete(synchronize_session=False)
        )
    meeting = db.get(models.Meeting, meeting_uuid)
    if meeting is not None:
        meeting.summary = None
    if any(removed.values()):
        logger.info(f"[process_meeting] cleared previous transcript {removed}")


def _set_job(db, job: models.Job, **kwargs):
    """Update job fields and flush (no commit — caller commits)."""
    for k, v in kwargs.items():
        setattr(job, k, v)
    db.flush()


@celery_app.task(bind=True, name="process_meeting", max_retries=2, default_retry_delay=60)
def process_meeting(self, meeting_id: str, media_file_id: str):
    """
    Main transcription pipeline task.

    Steps:
      1. Load the uploaded media file path from the DB
      2. Extract / normalise audio to 16 kHz mono WAV via FFmpeg
      3. Transcribe with faster-whisper
      4. (Optional) Run speaker diarization with pyannote
      5. Persist Speaker and TranscriptSegment rows
      6. Mark meeting as 'transcribed'
    """
    logger.info(f"[process_meeting] start  meeting={meeting_id}")

    with get_sync_session() as db:
        job = db.query(models.Job).filter_by(meeting_id=meeting_id).first()

        try:
            # ── 1. Mark as started ────────────────────────────────────────
            _set_job(db, job,
                     status=models.JobStatus.processing,
                     started_at=datetime.now(timezone.utc),
                     progress=0.05,
                     message="Starting")
            db.commit()
            _publish_job(job)

            # ── 2. Resolve media file ─────────────────────────────────────
            media = db.get(models.MediaFile, uuid.UUID(media_file_id))
            if not media:
                raise ValueError(f"MediaFile {media_file_id} not found in database")

            input_path = media.file_path
            logger.info(f"[process_meeting] input file: {input_path}")

            # ── 3. Extract audio ──────────────────────────────────────────
            _set_job(db, job, progress=0.10, message="Extracting audio")
            db.commit()
            _publish_job(job)

            from app.services.audio import extract_wav, get_duration
            wav_path = extract_wav(input_path)
            duration = get_duration(wav_path)
            media.duration_seconds = int(duration)
            meeting_row = db.get(models.Meeting, uuid.UUID(meeting_id))
            is_call = meeting_row is not None and meeting_row.kind == models.MeetingKind.call
            # Fill in the duration from the recording if none was entered
            # (calls can have one typed in; meetings never do).
            if meeting_row is not None and not meeting_row.duration_seconds and duration > 0:
                meeting_row.duration_seconds = int(duration)
            db.commit()

            logger.info(f"[process_meeting] audio extracted, duration={duration:.1f}s")

            # ── 4. Transcribe ─────────────────────────────────────────────
            _set_job(db, job, progress=0.20, message="Transcribing")
            db.commit()
            _publish_job(job)

            from app.services.transcription import transcribe
            # Dual-channel call: me on the left, them on the right. Each side
            # is transcribed on its own, so no diarization is needed.
            dual = media.channel_layout == "dual"
            side_files: list[str] = []
            if dual:
                from app.services import channels
                me_wav, them_wav = channels.split_channels(input_path)
                side_files = [me_wav, them_wav]
                me_segs = [] if channels.is_silent(me_wav) else transcribe(me_wav)
                _set_job(db, job, progress=0.50, message="Transcribing the other side")
                db.commit()
                _publish_job(job)
                them_segs = [] if channels.is_silent(them_wav) else transcribe(them_wav)
                raw_segments = channels.merge_channels(me_segs, them_segs)
            else:
                raw_segments = transcribe(wav_path)
            logger.info(f"[process_meeting] transcribed {len(raw_segments)} segments")

            # ── 5. Diarize ────────────────────────────────────────────────
            if dual:
                pass  # segments already carry ME / THEM labels
            elif settings.use_diarization:
                _set_job(db, job, progress=0.65, message="Identifying speakers")
                db.commit()
                _publish_job(job)

                from app.services.diarization import assign_speakers
                raw_segments = assign_speakers(
                    wav_path,
                    raw_segments,
                    max_speakers=CALL_MAX_SPEAKERS if is_call else None,
                )
            else:
                for seg in raw_segments:
                    seg["speaker_label"] = "SPEAKER_00"

            # ── 6. Persist speakers ───────────────────────────────────────
            _set_job(db, job, progress=0.80, message="Saving speakers")
            db.commit()
            _publish_job(job)

            # Compute per-speaker voice embeddings + load the owner's saved
            # voice profiles for cross-meeting matching (diarization only).
            speaker_embeddings: dict[str, list[float]] = {}
            voice_profiles: list[models.VoiceProfile] = []
            if settings.use_diarization and not dual:
                try:
                    from app.services.voice import compute_speaker_embeddings
                    speaker_embeddings = compute_speaker_embeddings(wav_path, raw_segments)
                    owner_id = db.query(models.Meeting.user_id).filter_by(
                        id=uuid.UUID(meeting_id)
                    ).scalar()
                    if speaker_embeddings and owner_id is not None:
                        voice_profiles = (
                            db.query(models.VoiceProfile)
                            .filter_by(user_id=owner_id)
                            .all()
                        )
                except Exception:
                    logger.exception("[process_meeting] voice embedding step failed (non-fatal)")

            # Reprocess / retry: drop any transcript from an earlier run so the
            # new one replaces it instead of being appended to it.
            _clear_previous_transcript(db, uuid.UUID(meeting_id))

            unique_labels = _labels_in_order(raw_segments)
            speaker_map: dict[str, models.Speaker] = {}

            for i, label in enumerate(unique_labels):
                speaker = models.Speaker(
                    meeting_id=uuid.UUID(meeting_id),
                    label=label,
                    display_name=(
                        _dual_display_name(label, meeting_row) if dual else f"Speaker {i + 1}"
                    ),
                    color_hex=SPEAKER_COLORS[i % len(SPEAKER_COLORS)],
                )
                emb = speaker_embeddings.get(label)
                if emb is not None:
                    speaker.embedding = emb
                    matched = _match_voice_profile(emb, voice_profiles)
                    if matched is not None:
                        speaker.display_name = matched.name
                        speaker.voice_profile_id = matched.id
                        logger.info(f"[process_meeting] {label} auto-matched to '{matched.name}'")
                db.add(speaker)
                db.flush()
                speaker_map[label] = speaker

            # ── 7. Persist transcript segments ────────────────────────────
            # flush, not commit: the old transcript was deleted above, and it
            # must stay until the new segments are saved. Committing here meant
            # a failed insert left the meeting with no transcript at all.
            _set_job(db, job, progress=0.88, message="Saving transcript")
            db.flush()
            _publish_job(job)

            for idx, seg in enumerate(raw_segments):
                label = seg.get("speaker_label", "SPEAKER_00")
                speaker = speaker_map.get(label)
                db.add(models.TranscriptSegment(
                    meeting_id=uuid.UUID(meeting_id),
                    speaker_id=speaker.id if speaker else None,
                    segment_index=idx,
                    start_time=seg["start_time"],
                    end_time=seg["end_time"],
                    content=seg["text"],
                    confidence=seg.get("confidence"),
                ))

            # ── 8. Finalise ───────────────────────────────────────────────
            meeting = db.get(models.Meeting, uuid.UUID(meeting_id))
            meeting.status = models.MeetingStatus.transcribed

            _set_job(db, job,
                     status=models.JobStatus.completed,
                     progress=1.0,
                     completed_at=datetime.now(timezone.utc),
                     message=f"Done — {len(raw_segments)} segments")
            db.commit()
            _publish_job(job)

            # Clean up the intermediate WAV if it differs from the upload
            if wav_path != input_path:
                Path(wav_path).unlink(missing_ok=True)
            for side in side_files:
                Path(side).unlink(missing_ok=True)

            logger.info(
                f"[process_meeting] complete  meeting={meeting_id}  "
                f"segments={len(raw_segments)}  speakers={len(speaker_map)}"
            )

            # Automatically kick off summarization and chat indexing
            summarize_meeting.apply_async(args=[meeting_id], queue="default")
            embed_meeting.apply_async(args=[meeting_id], queue="default")

        except Exception as exc:
            logger.exception(f"[process_meeting] FAILED  meeting={meeting_id}")
            db.rollback()

            # Write failure state in a fresh session so it always persists
            with get_sync_session() as db2:
                j = db2.query(models.Job).filter_by(meeting_id=meeting_id).first()
                if j:
                    j.status = models.JobStatus.failed
                    # Store only the error type and message — not the full traceback,
                    # which can expose server file paths and internal details.
                    j.error_info = {
                        "error": str(exc),
                        "type": type(exc).__name__,
                    }
                    j.completed_at = datetime.now(timezone.utc)
                m = db2.get(models.Meeting, uuid.UUID(meeting_id))
                if m:
                    m.status = models.MeetingStatus.failed
                db2.commit()

            raise self.retry(exc=exc)


@celery_app.task(bind=True, name="embed_meeting", max_retries=2, default_retry_delay=30)
def embed_meeting(self, meeting_id: str):
    """
    Build retrieval chunks for a meeting's transcript and store their vector
    embeddings (for transcript chat / RAG). Idempotent: clears and rebuilds
    this meeting's chunks each run, so it's safe to re-index after edits.
    """
    logger.info(f"[embed_meeting] start  meeting={meeting_id}")
    try:
        from app.services.embeddings import chunk_segments, embed_texts

        with get_sync_session() as db:
            mid = uuid.UUID(meeting_id)
            segments = (
                db.query(models.TranscriptSegment)
                .filter_by(meeting_id=mid)
                .order_by(models.TranscriptSegment.segment_index)
                .all()
            )
            if not segments:
                logger.warning(f"[embed_meeting] no segments for meeting {meeting_id}")
                return {"chunks": 0}

            speaker_map = {
                sp.id: sp
                for sp in db.query(models.Speaker).filter_by(meeting_id=mid).all()
            }
            labeled = []
            for seg in segments:
                sp = speaker_map.get(seg.speaker_id)
                name = (sp.display_name or sp.label) if sp else "Unknown"
                labeled.append({
                    "speaker": name,
                    "start": seg.start_time,
                    "end": seg.end_time,
                    "text": seg.content,
                })

            chunks = chunk_segments(labeled)
            if not chunks:
                return {"chunks": 0}

            vectors = embed_texts([c["content"] for c in chunks])

            # Replace any existing chunks for this meeting
            db.query(models.TranscriptChunk).filter_by(meeting_id=mid).delete()
            for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
                db.add(models.TranscriptChunk(
                    meeting_id=mid,
                    chunk_index=i,
                    content=chunk["content"],
                    start_time=chunk["start_time"],
                    end_time=chunk["end_time"],
                    embedding=vec,
                ))
            db.commit()

        logger.info(f"[embed_meeting] complete  meeting={meeting_id}  chunks={len(chunks)}")
        return {"chunks": len(chunks)}

    except Exception as exc:
        logger.exception(f"[embed_meeting] FAILED  meeting={meeting_id}")
        raise self.retry(exc=exc)


@celery_app.task(name="apply_retention")
def apply_retention() -> dict:
    """
    Periodic cleanup of recordings older than the configured retention window.

    Controlled by two settings (env or admin UI):
      retention_mode: "off" | "audio_only" | "all"
      retention_days: age threshold in days (0 disables)

    Meetings with retention_exempt=True are always skipped. Age is measured from
    recorded_at when present, otherwise created_at.
    """
    mode = (settings.retention_mode or "off").strip().lower()
    days = int(settings.retention_days or 0)

    if mode == "off" or days <= 0:
        return {"mode": mode, "days": days, "skipped": "disabled"}

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    media_deleted = 0
    meetings_deleted = 0

    from app.services.storage import delete_file

    with get_sync_session() as db:
        # COALESCE(recorded_at, created_at) < cutoff, and not exempt.
        candidates = (
            db.query(models.Meeting)
            .filter(
                models.Meeting.retention_exempt.is_(False),
                func.coalesce(models.Meeting.recorded_at, models.Meeting.created_at) < cutoff,
            )
            .all()
        )

        for meeting in candidates:
            if mode == "all":
                # Cascade removes media/segments/notes/speakers/jobs rows; remove
                # the on-disk files first so we don't orphan them.
                for media in list(meeting.media_files):
                    _safe_delete(delete_file, media.file_path)
                    media_deleted += 1
                db.delete(meeting)
                meetings_deleted += 1
            elif mode == "audio_only":
                # Drop the audio but keep the transcript/notes/summary. Remove the
                # MediaFile rows so the UI no longer offers a (now-broken) player.
                if meeting.media_files:
                    for media in list(meeting.media_files):
                        _safe_delete(delete_file, media.file_path)
                        media_deleted += 1
                        db.delete(media)

        db.commit()

    result = {
        "mode": mode,
        "days": days,
        "media_deleted": media_deleted,
        "meetings_deleted": meetings_deleted,
        "candidates": len(candidates),
    }
    logger.info(f"[apply_retention] {result}")
    return result


def _safe_delete(delete_fn, file_path: str) -> None:
    try:
        delete_fn(file_path)
    except Exception as exc:
        logger.warning(f"[apply_retention] could not delete {file_path}: {exc}")


def _match_voice_profile(embedding, profiles):
    """Return the best-matching VoiceProfile if similarity clears the threshold."""
    if not profiles:
        return None
    from app.services.voice import cosine_similarity

    best = None
    best_sim = -1.0
    for p in profiles:
        if p.embedding is None:
            continue
        sim = cosine_similarity(embedding, list(p.embedding))
        if sim > best_sim:
            best_sim = sim
            best = p
    if best is not None and best_sim >= settings.voice_match_threshold:
        return best
    return None


@celery_app.task(name="self_check")
def self_check() -> dict:
    """
    Lightweight worker-side diagnostics for the admin Settings page.
    Reports the environment the worker actually sees — it does NOT load models
    (that would be slow), only checks imports and CUDA availability.
    """
    result = {
        "whisper_model": settings.whisper_model,
        "whisper_device": settings.whisper_device,
        "whisper_compute_type": settings.whisper_compute_type,
        "use_diarization": settings.use_diarization,
        "cuda_available": False,
        "cuda_devices": 0,
        "faster_whisper": False,
        "pyannote": False,
    }
    try:
        import torch
        result["cuda_available"] = bool(torch.cuda.is_available())
        result["cuda_devices"] = int(torch.cuda.device_count())
    except Exception:
        pass
    try:
        import faster_whisper  # noqa: F401
        result["faster_whisper"] = True
    except Exception:
        pass
    try:
        import pyannote.audio  # noqa: F401
        result["pyannote"] = True
    except Exception:
        pass
    return result


def _call_summary_prompt(meeting: models.Meeting, transcript_text: str) -> str:
    """
    Build the summarization prompt for a phone call. Section headings keep the
    words "Decisions" and "Action Items" so the Summary -> Notes import
    (routers/meetings.py import_notes_from_summary) still picks them up.
    """
    details = []
    if meeting.contact_name:
        details.append(f"Other party: {meeting.contact_name}")
    if meeting.contact_org:
        details.append(f"Organization: {meeting.contact_org}")
    if meeting.call_direction:
        details.append(
            "Direction: incoming (they called me)"
            if meeting.call_direction == models.CallDirection.incoming
            else "Direction: outgoing (I called them)"
        )
    if meeting.recorded_at:
        details.append(f"Date: {meeting.recorded_at:%Y-%m-%d %H:%M}")
    if meeting.description:
        details.append(f"My notes from the call: {meeting.description.strip()[:2000]}")
    header = ("CALL DETAILS:\n" + "\n".join(details) + "\n\n") if details else ""

    return (
        "You are summarizing a recorded phone call between me and the other party. "
        "It may also include automated menus, hold messages or transfers; ignore those "
        "unless they carry information that matters.\n\n"
        f"{header}"
        f"TRANSCRIPT:\n{transcript_text}\n\n"
        "Write a concise call summary with three sections:\n"
        "1. **Overview** (2-3 sentences: who the call was with and why)\n"
        "2. **Key Decisions** (what was agreed, quoted figures, dates or reference numbers, "
        "as a bullet list, or \"None identified\" if none)\n"
        "3. **Action Items** (follow-ups for either side, with who owns each, "
        "as a bullet list, or \"None identified\" if none)\n\n"
        "Be concise and factual. Do not invent information not present in the transcript or notes."
    )


@celery_app.task(bind=True, name="summarize_meeting", max_retries=1, default_retry_delay=30)
def summarize_meeting(self, meeting_id: str):
    """
    Summarize a meeting transcript using a local Ollama LLM.
    Stores the result in meetings.summary.
    """
    logger.info(f"[summarize_meeting] start  meeting={meeting_id}")

    try:
        with get_sync_session() as db:
            meeting = db.get(models.Meeting, uuid.UUID(meeting_id))
            if not meeting:
                logger.warning(f"[summarize_meeting] meeting {meeting_id} not found")
                return

            segments = (
                db.query(models.TranscriptSegment)
                .filter_by(meeting_id=uuid.UUID(meeting_id))
                .order_by(models.TranscriptSegment.segment_index)
                .all()
            )
            if not segments:
                logger.warning(f"[summarize_meeting] no segments for meeting {meeting_id}")
                return

            speaker_map = {
                sp.id: sp
                for sp in db.query(models.Speaker)
                .filter_by(meeting_id=uuid.UUID(meeting_id))
                .all()
            }

            # Build speaker-labeled transcript
            lines = []
            for seg in segments:
                sp = speaker_map.get(seg.speaker_id)
                name = (sp.display_name or sp.label) if sp else "Unknown"
                lines.append(f"[{name}]: {seg.content.strip()}")
            transcript_text = "\n".join(lines)

            if meeting.kind == models.MeetingKind.call:
                prompt = _call_summary_prompt(meeting, transcript_text)
            else:
                prompt = (
                    "You are summarizing a recorded meeting transcript.\n\n"
                    f"TRANSCRIPT:\n{transcript_text}\n\n"
                    "Write a concise meeting summary with three sections:\n"
                    "1. **Overview** (2-3 sentences describing what the meeting was about)\n"
                    "2. **Key Decisions** (bullet list, or \"None identified\" if none)\n"
                    "3. **Action Items** (bullet list with owner if mentioned, or \"None identified\" if none)\n\n"
                    "Be concise and factual. Do not invent information not present in the transcript."
                )

            import httpx as _httpx
            response = _httpx.post(
                f"{settings.ollama_base_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "stream": False,
                },
                timeout=300.0,
            )
            response.raise_for_status()
            summary = response.json()["response"].strip()

            meeting.summary = summary
            db.commit()

        logger.info(f"[summarize_meeting] complete  meeting={meeting_id}")

    except Exception as exc:
        logger.exception(f"[summarize_meeting] FAILED  meeting={meeting_id}")
        raise self.retry(exc=exc)
