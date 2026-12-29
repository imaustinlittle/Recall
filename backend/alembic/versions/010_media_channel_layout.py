"""Media files: channel_layout ("dual" = me on left, them on right)

Revision ID: 010_media_channel_layout
Revises: 009_voice_embed_256
Create Date: 2026-12-29
"""
from alembic import op

revision = "010_media_channel_layout"
down_revision = "009_voice_embed_256"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE media_files ADD COLUMN IF NOT EXISTS channel_layout VARCHAR(10)")


def downgrade() -> None:
    op.execute("ALTER TABLE media_files DROP COLUMN IF EXISTS channel_layout")
