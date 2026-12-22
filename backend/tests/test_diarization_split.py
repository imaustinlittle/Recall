"""Speaker assignment per word, splitting Whisper segments at speaker changes."""
from app.services.diarization import split_by_speaker
from app.workers.tasks import CALL_MAX_SPEAKERS, _labels_in_order


def _words(*spec):
    """spec: (start, end, text) tuples -> faster-whisper style word dicts."""
    return [{"start": s, "end": e, "word": f" {t}"} for s, e, t in spec]


def _seg(start, end, words=None, text="x"):
    seg = {
        "start_time": start,
        "end_time": end,
        "text": text,
        "confidence": -0.2,
        "speaker_label": None,
    }
    if words is not None:
        seg["words"] = words
    return seg


def test_segment_spanning_two_speakers_is_split():
    # An IVR menu (A) then an agent (B), all in one Whisper segment.
    words = _words(
        (0.0, 0.5, "Press"), (0.5, 1.0, "or"), (1.0, 1.5, "say"), (1.5, 2.0, "two."),
        (3.0, 3.5, "My"), (3.5, 4.0, "name"), (4.0, 4.5, "is"), (4.5, 5.0, "Teresa."),
    )
    turns = [(0.0, 2.2, "SPEAKER_00"), (2.8, 5.2, "SPEAKER_01")]

    out = split_by_speaker([_seg(0.0, 5.0, words)], turns)

    assert [s["speaker_label"] for s in out] == ["SPEAKER_00", "SPEAKER_01"]
    assert out[0]["text"] == "Press or say two."
    assert out[1]["text"] == "My name is Teresa."
    # Outer edges keep the segment bounds; the cut uses word timings.
    assert (out[0]["start_time"], out[0]["end_time"]) == (0.0, 2.0)
    assert (out[1]["start_time"], out[1]["end_time"]) == (3.0, 5.0)
    assert all("words" not in s for s in out)
    assert all(s["confidence"] == -0.2 for s in out)


def test_one_word_blip_is_folded_into_neighbour():
    words = _words(
        (0.0, 0.5, "I"), (0.5, 1.0, "called"), (1.0, 1.2, "uh"),
        (1.2, 1.7, "about"), (1.7, 2.2, "my"), (2.2, 2.7, "license."),
    )
    # A short stray turn from another speaker under the word "uh".
    turns = [(0.0, 1.0, "SPEAKER_00"), (1.0, 1.2, "SPEAKER_01"), (1.2, 3.0, "SPEAKER_00")]

    out = split_by_speaker([_seg(0.0, 2.7, words)], turns)

    assert len(out) == 1
    assert out[0]["speaker_label"] == "SPEAKER_00"


def test_words_with_no_overlapping_turn_join_a_neighbour():
    words = _words((0.0, 0.5, "Hello"), (0.5, 1.0, "there"), (5.0, 5.5, "friend"))
    turns = [(0.0, 1.2, "SPEAKER_01")]

    out = split_by_speaker([_seg(0.0, 5.5, words)], turns)

    assert len(out) == 1
    assert out[0]["speaker_label"] == "SPEAKER_01"


def test_segment_without_words_keeps_segment_level_label():
    turns = [(0.0, 1.0, "SPEAKER_00"), (1.0, 4.0, "SPEAKER_01")]

    out = split_by_speaker([_seg(0.5, 3.5, words=None, text="whole")], turns)

    assert len(out) == 1
    assert out[0]["speaker_label"] == "SPEAKER_01"
    assert out[0]["text"] == "whole"


def test_no_turns_at_all_falls_back_to_default_label():
    out = split_by_speaker([_seg(0.0, 1.0, _words((0.0, 1.0, "hi")))], [])
    assert out[0]["speaker_label"] == "SPEAKER_00"


def test_speakers_numbered_by_first_appearance():
    segs = [
        {"speaker_label": "SPEAKER_01"},
        {"speaker_label": "SPEAKER_00"},
        {"speaker_label": "SPEAKER_01"},
        {"speaker_label": None},
        {"speaker_label": "SPEAKER_02"},
    ]
    assert _labels_in_order(segs) == ["SPEAKER_01", "SPEAKER_00", "SPEAKER_02"]


def test_call_speaker_ceiling_allows_more_than_two_voices():
    assert CALL_MAX_SPEAKERS == 8
