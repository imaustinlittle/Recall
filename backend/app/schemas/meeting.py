import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, field_validator
from app.models.meeting import MeetingStatus, MeetingKind, CallDirection

_MAX_TAGS = 50
_MAX_TAG_LEN = 100
_MAX_DURATION_S = 24 * 3600


def _clean_short(v: Optional[str], field: str, max_len: int) -> Optional[str]:
    """Strip whitespace; empty becomes None; enforce a max length."""
    if v is None:
        return None
    v = v.strip()
    if not v:
        return None
    if len(v) > max_len:
        raise ValueError(f"{field} must be {max_len} characters or fewer")
    return v


def _check_duration(v: Optional[int]) -> Optional[int]:
    if v is not None and not (0 <= v <= _MAX_DURATION_S):
        raise ValueError("Duration must be between 0 and 86400 seconds")
    return v


def format_us_phone(raw: str) -> str:
    """
    Format a North American number as "(678) 413-8400" ("+1 (678) 413-8400"
    when it was typed with a leading +). Anything else (other countries,
    extensions, short codes) is kept as typed.
    """
    if any(c in raw for c in "#*x"):
        return raw
    digits = "".join(c for c in raw if c.isdigit())
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    elif len(digits) != 10 or raw.lstrip().startswith("+"):
        return raw
    national = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return f"+1 {national}" if raw.lstrip().startswith("+") else national


class CallFieldsMixin(BaseModel):
    """Call detail fields shared by create and update payloads."""
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_org: Optional[str] = None
    call_direction: Optional[CallDirection] = None
    duration_seconds: Optional[int] = None

    @field_validator("contact_name")
    @classmethod
    def validate_contact_name(cls, v: Optional[str]) -> Optional[str]:
        return _clean_short(v, "Contact name", 200)

    @field_validator("contact_phone")
    @classmethod
    def validate_contact_phone(cls, v: Optional[str]) -> Optional[str]:
        v = _clean_short(v, "Phone number", 50)
        if v is not None and not all(c.isdigit() or c in "+-() .#*x" for c in v):
            raise ValueError("Phone number may only contain digits, spaces and + - ( ) . # * x")
        return format_us_phone(v) if v is not None else None

    @field_validator("contact_org")
    @classmethod
    def validate_contact_org(cls, v: Optional[str]) -> Optional[str]:
        return _clean_short(v, "Organization", 200)

    @field_validator("duration_seconds")
    @classmethod
    def validate_duration(cls, v: Optional[int]) -> Optional[int]:
        return _check_duration(v)


class MeetingCreate(CallFieldsMixin):
    title: str = "Untitled meeting"
    kind: MeetingKind = MeetingKind.meeting
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    recorded_at: Optional[datetime] = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Title must not be empty")
        if len(v) > 500:
            raise ValueError("Title must be 500 characters or fewer")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            if len(v) > 10_000:
                raise ValueError("Description must be 10,000 characters or fewer")
        return v

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is not None:
            if len(v) > _MAX_TAGS:
                raise ValueError(f"Cannot have more than {_MAX_TAGS} tags")
            for tag in v:
                if len(tag) > _MAX_TAG_LEN:
                    raise ValueError(f"Each tag must be {_MAX_TAG_LEN} characters or fewer")
        return v


class MeetingUpdate(CallFieldsMixin):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    recorded_at: Optional[datetime] = None
    calendar_event_id: Optional[uuid.UUID] = None
    # Use the sentinel-free PATCH semantics: include folder_id=null to unfile.
    folder_id: Optional[uuid.UUID] = None
    retention_exempt: Optional[bool] = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("Title must not be empty")
            if len(v) > 500:
                raise ValueError("Title must be 500 characters or fewer")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 10_000:
            raise ValueError("Description must be 10,000 characters or fewer")
        return v

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is not None:
            if len(v) > _MAX_TAGS:
                raise ValueError(f"Cannot have more than {_MAX_TAGS} tags")
            for tag in v:
                if len(tag) > _MAX_TAG_LEN:
                    raise ValueError(f"Each tag must be {_MAX_TAG_LEN} characters or fewer")
        return v


class MeetingOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    status: MeetingStatus
    description: Optional[str]
    tags: Optional[list]
    recorded_at: Optional[datetime]
    folder_id: Optional[uuid.UUID] = None
    retention_exempt: bool = False
    summary: Optional[str] = None
    kind: MeetingKind = MeetingKind.meeting
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_org: Optional[str] = None
    call_direction: Optional[CallDirection] = None
    duration_seconds: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MeetingListOut(BaseModel):
    items: list[MeetingOut]
    total: int
    page: int
    limit: int
