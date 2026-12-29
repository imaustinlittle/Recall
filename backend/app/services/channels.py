"""
Dual-channel call audio.

A call recorded with the caller on one stereo channel and the user on the
other needs no diarization: each channel is one known person. This module
splits such a recording into one mono 16 kHz WAV per side, and merges the two
transcripts back into a single timeline labelled ME / THEM.

Channel convention (matches the browser recorder and the desktop agent):
    left  channel = me   (my microphone)
    right channel = them (the far end of the call)
"""
import difflib
import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

ME = "ME"
THEM = "THEM"

# A channel whose loudest sample is quieter than this is treated as empty.
# Transcribing silence invites Whisper to invent text.
SILENT_PEAK_DB = -55.0

# Echo filter: on speakerphone the caller leaks into the microphone channel.
# A "me" segment that overlaps a "them" segment in time and says nearly the
# same words is that leak, not me speaking.
ECHO_MIN_OVERLAP = 0.5      # fraction of the "me" segment covered by a "them" segment
ECHO_MIN_SIMILARITY = 0.75  # difflib ratio of the normalised text


def channel_count(path: str) -> int:
    """Number of audio channels in the first audio stream (0 if unreadable)."""
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=channels",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return int(result.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return 0


def _extract_channel(src: str, channel: int, dst: str) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-i", src,
        "-vn",
        "-af", f"pan=mono|c0=c{channel}",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-loglevel", "error",
        dst,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg channel split failed:\n{result.stderr}")


def split_channels(input_path: str) -> tuple[str, str]:
    """
    Split a stereo recording into (me_wav, them_wav), both 16 kHz mono.
    Files are written next to the input; the caller deletes them.
    """
    src = Path(input_path)
    if channel_count(input_path) < 2:
        raise ValueError("This recording is not stereo, so it cannot be split into two sides")
    me_wav = str(src.with_name(f"{src.stem}.me.wav"))
    them_wav = str(src.with_name(f"{src.stem}.them.wav"))
    _extract_channel(input_path, 0, me_wav)
    _extract_channel(input_path, 1, them_wav)
    logger.info(f"Split {src.name} into {Path(me_wav).name} and {Path(them_wav).name}")
    return me_wav, them_wav


def peak_db(path: str) -> float | None:
    """Loudest sample of an audio file in dB (0 dB = full scale), or None if unknown."""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", path,
        "-af", "volumedetect",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    match = re.search(r"max_volume:\s*(-?[\d.]+|-inf)\s*dB", result.stderr)
    if not match:
        return None
    raw = match.group(1)
    return float("-inf") if raw == "-inf" else float(raw)


def is_silent(path: str) -> bool:
    peak = peak_db(path)
    return peak is not None and peak < SILENT_PEAK_DB


# ── Merging ────────────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def drop_echo(me: list[dict], them: list[dict]) -> list[dict]:
    """Remove "me" segments that are the far end leaking into the microphone."""
    kept = []
    for seg in me:
        duration = max(seg["end_time"] - seg["start_time"], 1e-6)
        mine = _normalise(seg["text"])
        is_echo = False
        for other in them:
            covered = _overlap(
                seg["start_time"], seg["end_time"], other["start_time"], other["end_time"]
            ) / duration
            if covered < ECHO_MIN_OVERLAP:
                continue
            ratio = difflib.SequenceMatcher(None, mine, _normalise(other["text"])).ratio()
            if ratio >= ECHO_MIN_SIMILARITY:
                is_echo = True
                break
        if is_echo:
            logger.info(f"Dropped echo segment at {seg['start_time']:.1f}s: {seg['text'][:60]!r}")
        else:
            kept.append(seg)
    return kept


def merge_channels(me: list[dict], them: list[dict], filter_echo: bool = True) -> list[dict]:
    """
    Combine the two per-channel transcripts into one timeline.

    Every segment gets speaker_label ME or THEM. When both sides speak at
    once the segments stay separate and are ordered by start time.
    """
    if filter_echo and me and them:
        me = drop_echo(me, them)

    merged = []
    for label, segments in ((ME, me), (THEM, them)):
        for seg in segments:
            out = {k: v for k, v in seg.items() if k != "words"}
            out["speaker_label"] = label
            merged.append(out)
    merged.sort(key=lambda s: (s["start_time"], s["end_time"], s["speaker_label"]))
    return merged
