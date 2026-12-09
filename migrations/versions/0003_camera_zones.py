"""camera zones (tripwires / restricted polygons / asset zones), rule toggles, alert metadata,
gateway error detail.

Idempotent: databases bootstrapped by ``create_all()`` (which may already contain some of these objects)
can still be upgraded safely.
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0003_camera_zones"
down_revision = "0002_ai_tables"
branch_labels = None
depends_on = None

DT = sa.DateTime(timezone=True)

ALL_RULE_TYPES = (
    "RESTRICTED_ZONE_INTRUSION",
    "UNATTENDED_OBJECT",
    "LOITERING_DETECTED",
    "UNAUTHORIZED_GATE_ENTRY",
    "WEAPON_DETECTED",
    "THEFT_DETECTED",
    "FIGHTING_DETECTED",
)
DEFAULT_ENABLED = json.dumps({r: True for r in ALL_RULE_TYPES})
DEFAULT_HOURS = '{"start": "18:00", "end": "08:00"}'
DEFAULT_POINTS = "[[0.45, 0.20], [0.95, 0.20], [0.95, 0.90], [0.45, 0.90]]"


def _columns(insp, table):
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "camera_zones" not in tables:
        op.create_table(
            "camera_zones",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("source_key", sa.String(255), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("zone_type", sa.String(40), nullable=False),
            sa.Column("points_json", sa.Text(), nullable=False),
            sa.Column("meta_json", sa.Text(), nullable=False),
            sa.Column("schedule_mode", sa.String(32), nullable=False),
            sa.Column("active_hours_json", sa.Text(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("created_at", DT, nullable=False),
        )
        op.create_index("ix_camera_zones_id", "camera_zones", ["id"])
        op.create_index("ix_camera_zones_source_key", "camera_zones", ["source_key"])

    if "rule_configs" in tables and "enabled_rules_json" not in _columns(insp, "rule_configs"):
        with op.batch_alter_table("rule_configs") as batch:
            batch.add_column(
                sa.Column("enabled_rules_json", sa.Text(), nullable=False, server_default=DEFAULT_ENABLED)
            )
    if "gateway_calls" in tables and "error_detail" not in _columns(insp, "gateway_calls"):
        with op.batch_alter_table("gateway_calls") as batch:
            batch.add_column(sa.Column("error_detail", sa.Text(), nullable=True))
    if "alerts" in tables and "meta_json" not in _columns(insp, "alerts"):
        with op.batch_alter_table("alerts") as batch:
            batch.add_column(sa.Column("meta_json", sa.Text(), nullable=True))

    # Seed a fallback restricted polygon only when no zones exist, so the pre-zone behaviour is preserved.
    count = bind.execute(sa.text("SELECT COUNT(*) FROM camera_zones")).scalar() or 0
    if count == 0:
        bind.execute(
            sa.text(
                "INSERT INTO camera_zones (source_key, name, zone_type, points_json, meta_json, schedule_mode, "
                "active_hours_json, enabled, created_at) VALUES (:sk, :name, :zt, :pts, :meta, :mode, :hours, :en, "
                "CURRENT_TIMESTAMP)"
            ),
            {
                "sk": "default",
                "name": "Restricted Zone A",
                "zt": "RESTRICTED_POLYGON",
                "pts": DEFAULT_POINTS,
                "meta": '{"min_frames": 5}',
                "mode": "ALWAYS",
                "hours": DEFAULT_HOURS,
                "en": True,
            },
        )

    # Make sure the single rule-config row has every rule toggle (all 7 rules enabled by default).
    if "rule_configs" in tables:
        rows = bind.execute(sa.text("SELECT id, enabled_rules_json FROM rule_configs")).fetchall()
        for row_id, raw in rows:
            try:
                current = json.loads(raw or "{}")
            except Exception:
                current = {}
            merged = {r: bool(current.get(r, True)) for r in ALL_RULE_TYPES}
            bind.execute(
                sa.text("UPDATE rule_configs SET enabled_rules_json = :v WHERE id = :id"),
                {"v": json.dumps(merged), "id": row_id},
            )


def downgrade() -> None:
    with op.batch_alter_table("alerts") as batch:
        batch.drop_column("meta_json")
    with op.batch_alter_table("gateway_calls") as batch:
        batch.drop_column("error_detail")
    with op.batch_alter_table("rule_configs") as batch:
        batch.drop_column("enabled_rules_json")
    op.drop_table("camera_zones")
