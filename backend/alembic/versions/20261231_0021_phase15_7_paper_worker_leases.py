"""Phase 15.7 durable paper worker leases."""

from alembic import op
import sqlalchemy as sa

revision = "20261231_0021"
down_revision = "20261231_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_worker_leases",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("worker_name", sa.String(length=64), nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("owner_uid", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="ACTIVE"),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("worker_name", "account_uid", name="uq_paper_worker_lease"),
    )


def downgrade() -> None:
    op.drop_table("paper_worker_leases")
