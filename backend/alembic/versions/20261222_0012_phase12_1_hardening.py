"""phase12_1 risk hardening constraints and columns

Revision ID: 20261222_0012
Revises: 20261222_0011
Create Date: 2026-12-22 22:55:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261222_0012"
down_revision = "20261222_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_risk_eval_episode", "risk_trade_evaluations", type_="unique")
    op.create_unique_constraint(
        "uq_risk_eval_episode_v2",
        "risk_trade_evaluations",
        [
            "mode",
            "config_version",
            "account_uid",
            "decision_timestamp",
            "source_episode_key",
            "ml_model_uid",
            "ml_policy_version",
        ],
    )

    op.add_column(
        "risk_trade_proposals",
        sa.Column("account_uid", sa.String(length=64), nullable=False, server_default="SIM_RESEARCH_DEFAULT"),
    )
    op.add_column(
        "risk_trade_proposals",
        sa.Column(
            "ml_model_uid",
            sa.String(length=64),
            nullable=False,
            server_default="full_99_baseline_control_binary_lr_906a5473",
        ),
    )
    op.drop_constraint("uq_risk_prop_episode", "risk_trade_proposals", type_="unique")
    op.create_unique_constraint(
        "uq_risk_prop_episode_v2",
        "risk_trade_proposals",
        [
            "mode",
            "config_version",
            "account_uid",
            "decision_timestamp",
            "source_episode_key",
            "ml_model_uid",
            "ml_policy_version",
        ],
    )


def downgrade() -> None:
    op.drop_constraint("uq_risk_prop_episode_v2", "risk_trade_proposals", type_="unique")
    op.create_unique_constraint(
        "uq_risk_prop_episode",
        "risk_trade_proposals",
        ["mode", "decision_timestamp", "source_episode_key", "ml_policy_version"],
    )
    op.drop_column("risk_trade_proposals", "ml_model_uid")
    op.drop_column("risk_trade_proposals", "account_uid")

    op.drop_constraint("uq_risk_eval_episode_v2", "risk_trade_evaluations", type_="unique")
    op.create_unique_constraint(
        "uq_risk_eval_episode",
        "risk_trade_evaluations",
        ["mode", "config_version", "decision_timestamp", "source_episode_key", "ml_policy_version"],
    )
