"""Phase 15.4 durable paper sessions and reconciliation reports."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261231_0020"
down_revision = "20261231_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_sessions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_uid", sa.String(length=64), nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("session_date_ist", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="NOT_AUTHORIZED"),
        sa.Column("authorized_by", sa.String(length=64), nullable=True),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=64), nullable=True),
        sa.Column("revoked_reason", sa.String(length=256), nullable=True),
        sa.Column("reconciliation_status", sa.String(length=32), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("paper_only", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_uid"),
        sa.UniqueConstraint("account_uid", "session_date_ist", name="uq_paper_sess_acc_date"),
    )
    op.create_index("ix_paper_sessions_account_uid", "paper_sessions", ["account_uid"])
    op.create_index("ix_paper_sessions_session_date_ist", "paper_sessions", ["session_date_ist"])

    op.create_table(
        "paper_reconciliation_reports",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("report_uid", sa.String(length=64), nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("session_date_ist", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("mismatches_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("reconstructed_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("report_uid"),
    )
    op.create_index("ix_paper_recon_acc_date", "paper_reconciliation_reports", ["account_uid", "session_date_ist"])


def downgrade() -> None:
    op.drop_index("ix_paper_recon_acc_date", table_name="paper_reconciliation_reports")
    op.drop_table("paper_reconciliation_reports")
    op.drop_index("ix_paper_sessions_session_date_ist", table_name="paper_sessions")
    op.drop_index("ix_paper_sessions_account_uid", table_name="paper_sessions")
    op.drop_table("paper_sessions")
