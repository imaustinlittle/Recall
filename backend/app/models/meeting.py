import uuid
import enum
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Text, Boolean, DateTime, ForeignKey, Enum, Integer, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID, JSONB
from app.database import Base


class MeetingStatus(str, enum.Enum):
    pending = "pending"
    uploading = "uploading"
    queued = "queued"
    processing = "processing"
    transcribed = "transcribed"
    failed = "failed"


class MeetingKind(str, enum.Enum):
    meeting = "meeting"
    call = "call"


class CallDirection(str, enum.Enum):
    incoming = "incoming"
    outgoing = "outgoing"


class Meeting(Base):
    __tablename__ = "meetings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    calendar_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    folder_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(500), nullable=False, default="Untitled meeting"
    )
    status: Mapped[MeetingStatus] = mapped_column(
        Enum(MeetingStatus), default=MeetingStatus.pending, nullable=False, index=True
    )
    # For calls, description holds the user's call notes.
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kind: Mapped[MeetingKind] = mapped_column(
        Enum(MeetingKind, name="meetingkind"),
        default=MeetingKind.meeting,
        server_default=MeetingKind.meeting.value,
        nullable=False,
        index=True,
    )
    # ── Call details (only set when kind == call) ──────────────────────────
    contact_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    contact_org: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    call_direction: Mapped[Optional[CallDirection]] = mapped_column(
        Enum(CallDirection, name="calldirection"), nullable=True
    )
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tags: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True, default=list)
    recorded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # When true, this meeting is never touched by automatic retention cleanup.
    retention_exempt: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="meetings")
    media_files: Mapped[list["MediaFile"]] = relationship(
        back_populates="meeting", cascade="all, delete-orphan"
    )
    speakers: Mapped[list["Speaker"]] = relationship(
        back_populates="meeting", cascade="all, delete-orphan"
    )
    segments: Mapped[list["TranscriptSegment"]] = relationship(
        back_populates="meeting",
        order_by="TranscriptSegment.segment_index",
        cascade="all, delete-orphan",
    )
    notes: Mapped[list["Note"]] = relationship(
        back_populates="meeting", cascade="all, delete-orphan"
    )
    jobs: Mapped[list["Job"]] = relationship(
        back_populates="meeting", cascade="all, delete-orphan"
    )
    calendar_event: Mapped[Optional["CalendarEvent"]] = relationship(
        back_populates="meetings"
    )
    folder: Mapped[Optional["Folder"]] = relationship(back_populates="meetings")
