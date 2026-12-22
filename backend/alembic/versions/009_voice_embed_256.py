"""Voice embeddings: 512 -> 256 dims for the community-1 embedding model

The voice embedding model moved from pyannote/embedding (512-dim) to the
embedding model in pyannote/speaker-diarization-community-1 (256-dim).
Vectors from the two models cannot be compared, so stored speaker embeddings
are cleared (they are recomputed when a meeting is reprocessed) and saved
voice profiles are removed (re-enroll them from a reprocessed meeting).

Revision ID: 009_voice_embed_256
Revises: 008_calls
Create Date: 2026-12-22
"""
from alembic import op

revision = "009_voice_embed_256"
down_revision = "008_calls"
branch_labels = None
depends_on = None


def _resize(dim: int) -> None:
    op.execute("UPDATE speakers SET voice_profile_id = NULL WHERE voice_profile_id IS NOT NULL")
    op.execute("DELETE FROM voice_profiles")
    op.execute("UPDATE speakers SET embedding = NULL WHERE embedding IS NOT NULL")
    op.execute(f"ALTER TABLE voice_profiles ALTER COLUMN embedding TYPE vector({dim})")
    op.execute(f"ALTER TABLE speakers ALTER COLUMN embedding TYPE vector({dim})")


def upgrade() -> None:
    _resize(256)


def downgrade() -> None:
    _resize(512)
