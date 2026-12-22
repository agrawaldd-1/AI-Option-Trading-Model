"""add ml_research_decision_logs

Revision ID: 20261222_0010
Revises: 1463d2e29101
Create Date: 2026-12-22 12:30:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261222_0010"
down_revision = "1463d2e29101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ml_research_decision_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("mode", sa.String(length=24), nullable=False),
        sa.Column("as_of_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("inference_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("model_uid", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.Column("policy_version", sa.String(length=32), nullable=False),
        sa.Column("horizon_minutes", sa.Integer(), nullable=False),
        sa.Column("raw_movement_score", sa.Float(), nullable=True),
        sa.Column("calibrated_movement_probability", sa.Float(), nullable=True),
        sa.Column("threshold_value", sa.Float(), nullable=False),
        sa.Column("strategy_direction", sa.String(length=24), nullable=False),
        sa.Column("strategy_name", sa.String(length=64), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("rejection_reasons_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("feature_provenance_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mode", "model_uid", "policy_version", "as_of_timestamp", name="uq_ml_res_dec_audit"),
    )
    op.create_index("ix_ml_research_decision_logs_as_of_timestamp", "ml_research_decision_logs", ["as_of_timestamp"])


def downgrade() -> None:
    op.drop_index("ix_ml_research_decision_logs_as_of_timestamp", table_name="ml_research_decision_logs")
    op.drop_table("ml_research_decision_logs")
