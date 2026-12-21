"""Reprocessing must replace the earlier transcript, not append to it."""
import uuid
from types import SimpleNamespace

from app import models
from app.workers.tasks import _clear_previous_transcript


class _FakeQuery:
    def __init__(self, log, model, counts):
        self.log, self.model, self.counts = log, model, counts

    def filter(self, *_):
        return self

    def delete(self, synchronize_session=None):
        self.log.append(self.model.__name__)
        return self.counts.get(self.model.__name__, 0)


class _FakeSession:
    def __init__(self, meeting, counts):
        self.deleted = []
        self.meeting = meeting
        self.counts = counts

    def query(self, model):
        return _FakeQuery(self.deleted, model, self.counts)

    def get(self, model, _id):
        assert model is models.Meeting
        return self.meeting


def test_clears_segments_speakers_chunks_and_summary():
    meeting = SimpleNamespace(summary="old summary", title="Keep me")
    db = _FakeSession(meeting, {"TranscriptSegment": 114, "Speaker": 1, "TranscriptChunk": 5})

    _clear_previous_transcript(db, uuid.uuid4())

    # Segments go before speakers because segments reference speakers.
    assert db.deleted == ["TranscriptSegment", "Speaker", "TranscriptChunk"]
    assert meeting.summary is None
    assert meeting.title == "Keep me"


def test_first_run_with_nothing_to_clear_is_harmless():
    meeting = SimpleNamespace(summary=None)
    db = _FakeSession(meeting, {})
    _clear_previous_transcript(db, uuid.uuid4())
    assert meeting.summary is None


def test_reprocess_route_is_registered():
    from app.routers.upload import router

    paths = {(r.path, tuple(sorted(r.methods))) for r in router.routes}
    assert ("/meetings/{meeting_id}/reprocess", ("POST",)) in paths
