"""AI platform tables: triage, audit, gateway calls, rule change requests, workflow runs"""
from alembic import op
import sqlalchemy as sa

revision = "0002_ai_tables"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

DT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "ai_triage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("recommendation", sa.String(32), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=False),
        sa.Column("degraded", sa.Boolean(), nullable=False),
        sa.Column("created_at", DT, nullable=False),
    )
    op.create_index("ix_ai_triage_id", "ai_triage", ["id"])
    op.create_index("ix_ai_triage_alert_id", "ai_triage", ["alert_id"], unique=True)

    op.create_table(
        "ai_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), nullable=True),
        sa.Column("event", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=True),
        sa.Column("prompt_version", sa.String(64), nullable=True),
        sa.Column("input_hash", sa.String(64), nullable=True),
        sa.Column("output_json", sa.Text(), nullable=True),
        sa.Column("human_decision", sa.String(32), nullable=True),
        sa.Column("human_reviewer", sa.String(64), nullable=True),
        sa.Column("ai_human_agree", sa.Boolean(), nullable=True),
        sa.Column("created_at", DT, nullable=False),
    )
    op.create_index("ix_ai_audit_logs_id", "ai_audit_logs", ["id"])
    op.create_index("ix_ai_audit_logs_alert_id", "ai_audit_logs", ["alert_id"])
    op.create_index("ix_ai_audit_logs_event", "ai_audit_logs", ["event"])
    op.create_index("ix_ai_audit_logs_created_at", "ai_audit_logs", ["created_at"])

    op.create_table(
        "gateway_calls",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), nullable=True),
        sa.Column("task", sa.String(16), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("fallback_used", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("created_at", DT, nullable=False),
    )
    op.create_index("ix_gateway_calls_id", "gateway_calls", ["id"])
    op.create_index("ix_gateway_calls_alert_id", "gateway_calls", ["alert_id"])
    op.create_index("ix_gateway_calls_created_at", "gateway_calls", ["created_at"])

    op.create_table(
        "rule_change_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("field", sa.String(64), nullable=False),
        sa.Column("old_value", sa.String(64), nullable=True),
        sa.Column("new_value", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("decided_at", DT, nullable=True),
    )
    op.create_index("ix_rule_change_requests_id", "rule_change_requests", ["id"])
    op.create_index("ix_rule_change_requests_status", "rule_change_requests", ["status"])

    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), nullable=False),
        sa.Column("playbook", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("steps_json", sa.Text(), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("started_at", DT, nullable=False),
        sa.Column("finished_at", DT, nullable=True),
    )
    op.create_index("ix_workflow_runs_id", "workflow_runs", ["id"])
    op.create_index("ix_workflow_runs_alert_id", "workflow_runs", ["alert_id"])


def downgrade() -> None:
    for table in ("workflow_runs", "rule_change_requests", "gateway_calls", "ai_audit_logs", "ai_triage"):
        op.drop_table(table)
