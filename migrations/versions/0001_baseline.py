"""baseline: alerts and rule_configs (the original GuardVision schema)

Existing databases created by create_all() should be adopted with:  alembic stamp 0001_baseline
then upgraded with:  alembic upgrade head
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("rule_type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("camera_source", sa.String(255), nullable=False),
        sa.Column("tracker_id", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("thumbnail_url", sa.String(512), nullable=False),
        sa.Column("clip_url", sa.String(512), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("manager_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_alerts_id", "alerts", ["id"])
    op.create_index("ix_alerts_rule_type", "alerts", ["rule_type"])
    op.create_index("ix_alerts_status", "alerts", ["status"])
    op.create_index("ix_alerts_created_at", "alerts", ["created_at"])

    op.create_table(
        "rule_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("loiter_seconds", sa.Float(), nullable=False),
        sa.Column("unattended_seconds", sa.Float(), nullable=False),
        sa.Column("unattended_distance_px", sa.Float(), nullable=False),
        sa.Column("zone_consecutive_frames", sa.Integer(), nullable=False),
        sa.Column("cooldown_seconds", sa.Float(), nullable=False),
        sa.Column("restricted_zone_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rule_configs_id", "rule_configs", ["id"])


def downgrade() -> None:
    op.drop_table("rule_configs")
    op.drop_table("alerts")
