"""
Desktop call-recording agent.

Two routers live here, kept apart on purpose:

  tokens_router  /api/agent-tokens   Create, list and revoke tokens. Normal user
                                     auth (browser session, behind forward-auth).

  agent_router   /api/agent          What the agent calls. Authenticated ONLY by
                                     a bearer token. It never looks at the
                                     forward-auth headers, because this path is
                                     routed around Authentik and anyone on the
                                     internet could forge those headers.
"""
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.database import get_async_db
from app.deps import get_current_user
from app.limiter import limiter
from app.routers.upload import ingest_media
from app.schemas.job import JobOut
from app.schemas.meeting import MeetingCreate
from app.services import agent_auth

logger = logging.getLogger(__name__)

MAX_TOKENS_PER_USER = 10

tokens_router = APIRouter()
agent_router = APIRouter()


# ── Token management (browser session) ───────────────────────────────────────

class TokenCreate(BaseModel):
    name: str


class TokenOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class TokenCreated(TokenOut):
    # The only time the full token is ever returned.
    token: str


@tokens_router.get("", response_model=list[TokenOut])
async def list_tokens(
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    rows = await db.execute(
        select(models.AgentToken)
        .where(models.AgentToken.user_id == current_user.id)
        .order_by(models.AgentToken.created_at.desc())
    )
    return rows.scalars().all()


@tokens_router.post("", response_model=TokenCreated, status_code=201)
async def create_token(
    body: TokenCreate,
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    name = body.name.strip()
    if not name or len(name) > 100:
        raise HTTPException(status_code=422, detail="Name must be 1 to 100 characters")

    active = await db.execute(
        select(models.AgentToken).where(
            models.AgentToken.user_id == current_user.id,
            models.AgentToken.revoked_at.is_(None),
        )
    )
    if len(active.scalars().all()) >= MAX_TOKENS_PER_USER:
        raise HTTPException(
            status_code=409,
            detail=f"You already have {MAX_TOKENS_PER_USER} active tokens. Revoke one first.",
        )

    token = agent_auth.new_token()
    row = models.AgentToken(
        user_id=current_user.id,
        name=name,
        token_hash=agent_auth.hash_token(token),
        prefix=agent_auth.display_prefix(token),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info(f"Agent token created for user {current_user.id} ({row.prefix}...)")
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=token)


@tokens_router.delete("/{token_id}", status_code=204)
async def revoke_token(
    token_id: uuid.UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(
        select(models.AgentToken).where(
            models.AgentToken.id == token_id,
            models.AgentToken.user_id == current_user.id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Token not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info(f"Agent token revoked for user {current_user.id} ({row.prefix}...)")


# ── Agent endpoint (bearer token only) ───────────────────────────────────────

_UNAUTHORIZED = HTTPException(
    status_code=401,
    detail="Invalid or revoked agent token",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_agent_user(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
) -> models.User:
    """
    Resolve the user from an agent bearer token. Deliberately ignores cookies and
    every X-Authentik-* header.
    """
    token = agent_auth.bearer_token(request.headers.get("Authorization"))
    if token is None:
        raise _UNAUTHORIZED

    result = await db.execute(
        select(models.AgentToken).where(
            models.AgentToken.token_hash == agent_auth.hash_token(token)
        )
    )
    row = result.scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        raise _UNAUTHORIZED

    user = await db.get(models.User, row.user_id)
    if user is None or not user.is_active:
        raise _UNAUTHORIZED

    row.last_used_at = datetime.now(timezone.utc)
    await db.commit()
    return user


@agent_router.post("/calls", response_model=JobOut, status_code=201)
@limiter.limit("30/minute")
async def upload_call(
    request: Request,
    file: UploadFile = File(...),
    contact_phone: Optional[str] = Form(None),
    contact_name: Optional[str] = Form(None),
    call_direction: Optional[str] = Form(None),
    started_at: Optional[datetime] = Form(None),
    duration_seconds: Optional[int] = Form(None),
    db: AsyncSession = Depends(get_async_db),
    user: models.User = Depends(get_agent_user),
):
    """
    Create a call entry and attach its stereo recording (me left, them right) in
    one request. The recording is queued for transcription like any other upload.
    """
    try:
        details = MeetingCreate(
            kind=models.MeetingKind.call,
            contact_phone=contact_phone or None,
            contact_name=contact_name or None,
            call_direction=call_direction or None,
            duration_seconds=duration_seconds,
            recorded_at=started_at,
        )
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise HTTPException(status_code=422, detail=msg)

    data = details.model_dump()
    who = data.get("contact_name") or data.get("contact_phone") or "unknown"
    data["title"] = f"Call with {who}"[:500]
    data["tags"] = ["auto-recorded"]

    meeting = models.Meeting(user_id=user.id, **data)
    db.add(meeting)
    await db.commit()
    await db.refresh(meeting)

    try:
        return await ingest_media(db, meeting, file, "dual")
    except Exception:
        # Do not leave an empty call entry behind when the upload is rejected.
        await db.rollback()
        orphan = await db.get(models.Meeting, meeting.id)
        if orphan is not None:
            await db.delete(orphan)
            await db.commit()
        raise
