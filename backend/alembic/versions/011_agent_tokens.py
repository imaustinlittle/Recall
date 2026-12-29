"""Agent tokens for the desktop call-recording agent

Revision ID: 011_agent_tokens
Revises: 010_media_channel_layout
Create Date: 2026-12-29
"""
from alembic import op

revision = "011_agent_tokens"
down_revision = "010_media_channel_layout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_tokens (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(100) NOT NULL,
            token_hash VARCHAR(64) NOT NULL,
            prefix VARCHAR(16) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_used_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_agent_tokens_token_hash ON agent_tokens (token_hash)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_agent_tokens_user_id ON agent_tokens (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS agent_tokens")
