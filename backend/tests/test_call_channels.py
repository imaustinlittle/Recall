"""Dual-channel call helpers: merge order, echo filter, speaker names, ffmpeg split."""
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from app.services import channels
from app.workers.tasks import _dual_display_name


def seg(start, end, text):
    return {"start_time": start, "end_time": end, "text": text, "confidence": -0.2,
            "speaker_label": None, "words": []}


def test_merge_orders_by_start_and_labels_sides():
    me = [seg(0.0, 2.0, "Hi, it's Austin."), seg(10.0, 12.0, "Sounds good.")]
    them = [seg(2.5, 6.0, "Hello, thanks for calling back.")]
    merged = channels.merge_channels(me, them)
    assert [(s["speaker_label"], s["start_time"]) for s in merged] == [
        ("ME", 0.0), ("THEM", 2.5), ("ME", 10.0)
    ]
    assert all("words" not in s for s in merged)


def test_merge_keeps_overlapping_talk_as_separate_segments():
    me = [seg(5.0, 8.0, "Yes I can do Thursday afternoon")]
    them = [seg(6.0, 9.0, "What about the invoice from last month")]
    merged = channels.merge_channels(me, them)
    assert len(merged) == 2
    assert {s["speaker_label"] for s in merged} == {"ME", "THEM"}


def test_echo_of_far_end_is_dropped_from_my_channel():
    them = [seg(3.0, 6.0, "We can ship the order on Friday morning.")]
    me = [seg(3.1, 6.1, "We can ship the order on Friday morning")]  # speakerphone leak
    merged = channels.merge_channels(me, them)
    assert [s["speaker_label"] for s in merged] == ["THEM"]


def test_real_reply_at_the_same_time_is_not_treated_as_echo():
    them = [seg(3.0, 6.0, "We can ship the order on Friday morning.")]
    me = [seg(3.2, 5.0, "Great, please send tracking when it goes out")]
    merged = channels.merge_channels(me, them)
    assert [s["speaker_label"] for s in merged] == ["THEM", "ME"]


def test_same_words_at_a_different_time_are_kept():
    them = [seg(3.0, 6.0, "Okay, thank you.")]
    me = [seg(30.0, 32.0, "Okay, thank you.")]
    merged = channels.merge_channels(me, them)
    assert len(merged) == 2


def test_echo_filter_can_be_turned_off():
    them = [seg(3.0, 6.0, "Same words here")]
    me = [seg(3.0, 6.0, "Same words here")]
    assert len(channels.merge_channels(me, them, filter_echo=False)) == 2


def test_empty_sides():
    assert channels.merge_channels([], []) == []
    only_them = channels.merge_channels([], [seg(0, 1, "hello")])
    assert [s["speaker_label"] for s in only_them] == ["THEM"]


def test_dual_speaker_names():
    meeting = SimpleNamespace(contact_name="Dana Ruiz")
    assert _dual_display_name("ME", meeting) == "Me"
    assert _dual_display_name("THEM", meeting) == "Dana Ruiz"
    assert _dual_display_name("THEM", SimpleNamespace(contact_name=None)) == "Caller"
    assert _dual_display_name("THEM", SimpleNamespace(contact_name="  ")) == "Caller"


needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed"
)


def _make_stereo(path, left_hz, right_hz):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", f"sine=frequency={left_hz}:duration=1",
         "-f", "lavfi", "-i", f"sine=frequency={right_hz}:duration=1",
         "-filter_complex", "[0:a][1:a]amerge=inputs=2[a]", "-map", "[a]", "-ac", "2", str(path)],
        check=True,
    )


@needs_ffmpeg
def test_split_channels_and_silence_detection(tmp_path):
    src = tmp_path / "call.wav"
    # left = tone, right = silence
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
         "-filter_complex", "[0:a][1:a]amerge=inputs=2[a]", "-map", "[a]", "-t", "1", "-ac", "2", str(src)],
        check=True,
    )
    assert channels.channel_count(str(src)) == 2
    me_wav, them_wav = channels.split_channels(str(src))
    assert channels.channel_count(me_wav) == 1
    assert not channels.is_silent(me_wav)
    assert channels.is_silent(them_wav)


@needs_ffmpeg
def test_split_rejects_mono(tmp_path):
    src = tmp_path / "mono.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=1", "-ac", "1", str(src)],
        check=True,
    )
    with pytest.raises(ValueError):
        channels.split_channels(str(src))
