"""Phase 16B durable paper notification outbox."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261231_0022"
down_revision = "20261231_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_notification_outbox",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("outbox_uid", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column("account_uid", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("outbox_uid"),
        sa.UniqueConstraint("dedup_key"),
    )
    op.create_index("ix_paper_notif_acc", "paper_notification_outbox", ["account_uid"])
    op.create_index("ix_paper_notif_status_retry", "paper_notification_outbox", ["status", "next_retry_at"])


def downgrade() -> None:
    op.drop_index("ix_paper_notif_status_retry", table_name="paper_notification_outbox")
    op.drop_index("ix_paper_notif_acc", table_name="paper_notification_outbox")
    op.drop_table("paper_notification_outbox")
