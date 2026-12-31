"""Phase 16B.1: Add durable claiming and priority columns to paper_notification_outbox."""

from alembic import op
import sqlalchemy as sa

revision = "20261231_0023"
down_revision = "20261231_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("paper_notification_outbox", sa.Column("priority", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("paper_notification_outbox", sa.Column("claimed_by", sa.String(length=64), nullable=True))
    op.add_column("paper_notification_outbox", sa.Column("claim_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_paper_notif_priority_id", "paper_notification_outbox", ["priority", "id"])


def downgrade() -> None:
    op.drop_index("ix_paper_notif_priority_id", table_name="paper_notification_outbox")
    op.drop_column("paper_notification_outbox", "claim_expires_at")
    op.drop_column("paper_notification_outbox", "claimed_by")
    op.drop_column("paper_notification_outbox", "priority")
