"""Speaker editing: per-line reassignment and voice-profile unlink validation."""
import uuid

import pytest
from pydantic import ValidationError

from app.schemas.transcript import SegmentReassign, SpeakerUpdate


def test_reassign_accepts_segments_and_speaker():
    seg = [uuid.uuid4(), uuid.uuid4()]
    spk = uuid.uuid4()
    body = SegmentReassign(segment_ids=seg, speaker_id=spk)
    assert body.segment_ids == seg and body.speaker_id == spk


def test_reassign_rejects_empty_and_duplicate_ids():
    spk = uuid.uuid4()
    with pytest.raises(ValidationError):
        SegmentReassign(segment_ids=[], speaker_id=spk)
    dup = uuid.uuid4()
    with pytest.raises(ValidationError):
        SegmentReassign(segment_ids=[dup, dup], speaker_id=spk)


def test_speaker_update_can_clear_voice_profile():
    body = SpeakerUpdate(voice_profile_id=None)
    assert body.model_dump(exclude_unset=True) == {"voice_profile_id": None}


def test_speaker_update_cannot_link_a_voice_profile():
    with pytest.raises(ValidationError):
        SpeakerUpdate(voice_profile_id=uuid.uuid4())


def test_rename_alone_leaves_voice_profile_untouched():
    body = SpeakerUpdate(display_name="Austin")
    assert "voice_profile_id" not in body.model_dump(exclude_unset=True)
