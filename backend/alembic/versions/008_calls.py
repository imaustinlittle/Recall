"""Phone calls: meetings.kind + call detail columns

Revision ID: 008_calls
Revises: 007_voice_profiles
Create Date: 2026-12-21
"""
from alembic import op

revision = "008_calls"
down_revision = "007_voice_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE meetingkind AS ENUM ('meeting', 'call');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE calldirection AS ENUM ('incoming', 'outgoing');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    """)
    op.execute("""
        ALTER TABLE meetings
            ADD COLUMN IF NOT EXISTS kind meetingkind NOT NULL DEFAULT 'meeting',
            ADD COLUMN IF NOT EXISTS contact_name VARCHAR(200),
            ADD COLUMN IF NOT EXISTS contact_phone VARCHAR(50),
            ADD COLUMN IF NOT EXISTS contact_org VARCHAR(200),
            ADD COLUMN IF NOT EXISTS call_direction calldirection,
            ADD COLUMN IF NOT EXISTS duration_seconds INTEGER
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_meetings_kind ON meetings (kind)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_meetings_kind")
    op.execute("""
        ALTER TABLE meetings
            DROP COLUMN IF EXISTS duration_seconds,
            DROP COLUMN IF EXISTS call_direction,
            DROP COLUMN IF EXISTS contact_org,
            DROP COLUMN IF EXISTS contact_phone,
            DROP COLUMN IF EXISTS contact_name,
            DROP COLUMN IF EXISTS kind
    """)
    op.execute("DROP TYPE IF EXISTS calldirection")
    op.execute("DROP TYPE IF EXISTS meetingkind")
