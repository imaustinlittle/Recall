"""
Unit tests for phone-call support: schema validation and the call summary
prompt. Pure logic, no database needed. Run with: pytest backend/tests
"""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.models.meeting import MeetingKind, CallDirection
from app.schemas.meeting import MeetingCreate, MeetingUpdate


def test_meeting_create_defaults_to_meeting_kind():
    m = MeetingCreate(title="Standup")
    assert m.kind == MeetingKind.meeting
    assert m.contact_name is None


def test_call_create_accepts_call_fields():
    m = MeetingCreate(
        kind="call",
        contact_name="  Jane Doe  ",
        contact_phone="+1 (404) 555-0100",
        contact_org="Acme",
        call_direction="incoming",
        duration_seconds=125,
    )
    assert m.kind == MeetingKind.call
    assert m.contact_name == "Jane Doe"
    assert m.call_direction == CallDirection.incoming
    assert m.duration_seconds == 125


def test_blank_contact_fields_become_none():
    m = MeetingCreate(kind="call", contact_name="   ", contact_phone="")
    assert m.contact_name is None
    assert m.contact_phone is None


@pytest.mark.parametrize("phone", ["555-0100; drop table", "abc", "<script>"])
def test_phone_rejects_non_phone_characters(phone):
    with pytest.raises(ValidationError):
        MeetingCreate(kind="call", contact_phone=phone)


@pytest.mark.parametrize("seconds", [-1, 24 * 3600 + 1])
def test_duration_bounds(seconds):
    with pytest.raises(ValidationError):
        MeetingCreate(kind="call", duration_seconds=seconds)


def test_contact_name_length_limit():
    with pytest.raises(ValidationError):
        MeetingCreate(kind="call", contact_name="x" * 201)


def test_bad_direction_rejected():
    with pytest.raises(ValidationError):
        MeetingCreate(kind="call", call_direction="sideways")


def test_update_only_sets_given_fields():
    u = MeetingUpdate(contact_phone="555 0100")
    assert u.model_dump(exclude_unset=True) == {"contact_phone": "555 0100"}


def test_call_summary_prompt_includes_details_and_note_import_headings():
    from app.workers.tasks import _call_summary_prompt

    meeting = SimpleNamespace(
        contact_name="Jane Doe",
        contact_org="Acme",
        call_direction=CallDirection.outgoing,
        recorded_at=datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc),
        description="Asked about the renewal quote",
    )
    prompt = _call_summary_prompt(meeting, "[Speaker 1]: hello")
    assert "Jane Doe" in prompt
    assert "Acme" in prompt
    assert "outgoing" in prompt
    assert "2026-12-21 14:30" in prompt
    assert "renewal quote" in prompt
    assert "[Speaker 1]: hello" in prompt
    # The Summary -> Notes importer keys on these words.
    assert "Decisions" in prompt
    assert "Action Items" in prompt


def test_call_summary_prompt_without_details():
    from app.workers.tasks import _call_summary_prompt

    meeting = SimpleNamespace(
        contact_name=None, contact_org=None, call_direction=None,
        recorded_at=None, description=None,
    )
    prompt = _call_summary_prompt(meeting, "[Speaker 1]: hi")
    assert "CALL DETAILS" not in prompt
    assert "phone call" in prompt


@pytest.mark.parametrize(
    "typed, saved",
    [
        ("6784138400", "(678) 413-8400"),
        ("678-413-8400", "(678) 413-8400"),
        ("678.413.8400", "(678) 413-8400"),
        ("16784138400", "(678) 413-8400"),
        ("+16784138400", "+1 (678) 413-8400"),
        ("+1 (404) 555-0100", "+1 (404) 555-0100"),
        ("+44 20 7946 0958", "+44 20 7946 0958"),
        ("678-413-8400 x12", "678-413-8400 x12"),
        ("555 0100", "555 0100"),
    ],
)
def test_us_phone_numbers_are_formatted(typed, saved):
    assert MeetingCreate(kind="call", contact_phone=typed).contact_phone == saved
