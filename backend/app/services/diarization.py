"""
Speaker diarization via pyannote.audio 4.x and the community-1 pipeline.

Prerequisites (only needed when USE_DIARIZATION=true):
  1. Accept the model license at:
       https://huggingface.co/pyannote/speaker-diarization-community-1
  2. Set HUGGINGFACE_TOKEN in your .env file (or in the admin settings).
"""
import logging
import functools
from app.config import settings

logger = logging.getLogger(__name__)

# One gated Hugging Face repo holds the segmentation model, the speaker
# embedding model and the PLDA used for clustering. voice.py loads its
# embedding model from the same repo.
DIARIZATION_MODEL = "pyannote/speaker-diarization-community-1"


@functools.lru_cache(maxsize=1)
def _get_pipeline():
    try:
        from pyannote.audio import Pipeline
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "pyannote.audio is not installed. "
            "Uncomment it in requirements.txt and rebuild the Docker image."
        ) from exc

    logger.info(f"Loading pyannote pipeline '{DIARIZATION_MODEL}'")
    pipeline = Pipeline.from_pretrained(
        DIARIZATION_MODEL,
        token=settings.huggingface_token or None,
    )
    if pipeline is None:
        # pyannote returns None (and logs why) when the repo is gated and the
        # token has no access, instead of raising.
        raise RuntimeError(
            f"Could not load {DIARIZATION_MODEL}. Accept its terms at "
            f"https://hf.co/{DIARIZATION_MODEL} with the account behind the "
            "Hugging Face token."
        )
    if torch.cuda.is_available():
        pipeline = pipeline.to(torch.device("cuda"))
        logger.info("Diarization pipeline moved to CUDA")
    return pipeline


def assign_speakers(
    wav_path: str, segments: list[dict], max_speakers: int | None = None
) -> list[dict]:
    """
    Run diarization on wav_path and label the transcript with speakers.

    Each word is matched to the speaker turn it overlaps most, and a Whisper
    segment is split wherever the speaker changes, so one segment that spans
    two voices (an IVR menu, then an agent) becomes two. Segments without
    word timings fall back to one label per segment.

    max_speakers is an optional upper bound passed to pyannote. It is a
    ceiling, not a target: pyannote still estimates the real count.
    """
    pipeline = _get_pipeline()
    if max_speakers:
        output = pipeline(wav_path, max_speakers=max_speakers)
    else:
        output = pipeline(wav_path)

    # community-1 returns both the regular diarization (overlapping turns
    # allowed) and an "exclusive" one with at most one speaker at a time.
    # The exclusive one lines up with word timestamps without ambiguity.
    diarization = getattr(output, "exclusive_speaker_diarization", output)

    # Build a flat list of (start, end, speaker_label) turns
    turns = [
        (turn.start, turn.end, label)
        for turn, _, label in diarization.itertracks(yield_label=True)
    ]

    out = split_by_speaker(segments, turns)
    logger.info(
        f"Diarization labelled {len(segments)} segments -> {len(out)} after "
        f"splitting at speaker changes"
    )
    return out


# A speaker run shorter than this (or with fewer words) is treated as noise
# and folded into a neighbouring run, so labels do not flicker mid-sentence.
MIN_RUN_SECONDS = 0.5
MIN_RUN_WORDS = 2


def split_by_speaker(segments: list[dict], turns: list[tuple]) -> list[dict]:
    """Assign speakers per word and split segments at speaker changes."""
    out: list[dict] = []
    for seg in segments:
        words = seg.get("words") or []
        base = {k: v for k, v in seg.items() if k != "words"}
        if not words:
            base["speaker_label"] = _best_speaker(
                seg["start_time"], seg["end_time"], turns
            )
            out.append(base)
            continue

        runs: list[list] = []  # [label, [words]]
        for w in words:
            label = _overlapping_speaker(w["start"], w["end"], turns)
            if runs and runs[-1][0] == label:
                runs[-1][1].append(w)
            else:
                runs.append([label, [w]])
        runs = _fold_short_runs(runs)

        if len(runs) == 1:
            label = runs[0][0] or _best_speaker(
                seg["start_time"], seg["end_time"], turns
            )
            base["speaker_label"] = label
            out.append(base)
            continue

        for i, (label, ws) in enumerate(runs):
            piece = dict(base)
            piece["start_time"] = seg["start_time"] if i == 0 else round(ws[0]["start"], 3)
            piece["end_time"] = seg["end_time"] if i == len(runs) - 1 else round(ws[-1]["end"], 3)
            piece["text"] = "".join(w["word"] for w in ws).strip()
            piece["speaker_label"] = label
            out.append(piece)
    return out


def _is_short(words: list[dict]) -> bool:
    return (
        len(words) < MIN_RUN_WORDS
        or (words[-1]["end"] - words[0]["start"]) < MIN_RUN_SECONDS
    )


def _run_seconds(run: list) -> float:
    ws = run[1]
    return ws[-1]["end"] - ws[0]["start"]


def _fold_short_runs(runs: list[list]) -> list[list]:
    """Merge unlabelled and too-short runs into a neighbour until stable."""
    runs = [list(r) for r in runs]
    while len(runs) > 1:
        idx = next(
            (i for i, (label, ws) in enumerate(runs) if label is None or _is_short(ws)),
            None,
        )
        if idx is None:
            break
        prev = runs[idx - 1] if idx > 0 else None
        nxt = runs[idx + 1] if idx + 1 < len(runs) else None
        # Prefer a labelled neighbour, then the longer one.
        candidates = [c for c in (prev, nxt) if c is not None]
        target = max(candidates, key=lambda r: (r[0] is not None, _run_seconds(r)))
        if target is prev:
            prev[1].extend(runs[idx][1])
        else:
            nxt[1][:0] = runs[idx][1]
        del runs[idx]
        # Coalesce neighbours that now share a label.
        merged: list[list] = []
        for r in runs:
            if merged and merged[-1][0] == r[0]:
                merged[-1][1].extend(r[1])
            else:
                merged.append(r)
        runs = merged
    return runs


def _overlapping_speaker(start: float, end: float, turns: list[tuple]) -> str | None:
    """Speaker whose turn overlaps [start, end] most, or None if none does."""
    best_label = None
    best_overlap = 0.0
    for turn_start, turn_end, label in turns:
        overlap = max(0.0, min(end, turn_end) - max(start, turn_start))
        if overlap > best_overlap:
            best_overlap = overlap
            best_label = label
    return best_label


def _best_speaker(seg_start: float, seg_end: float, turns: list[tuple]) -> str:
    return _overlapping_speaker(seg_start, seg_end, turns) or "SPEAKER_00"
