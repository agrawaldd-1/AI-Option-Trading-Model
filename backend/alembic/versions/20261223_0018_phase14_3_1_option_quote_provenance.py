"""phase14_3_1 option_quote provenance and same-second uniqueness

Revision ID: 20261223_0018
Revises: 20261223_0017
Create Date: 2026-12-23 12:15:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0018"
down_revision = "20261223_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("option_quotes", sa.Column("event_uid", sa.String(length=64), nullable=True))
    op.add_column("option_quotes", sa.Column("received_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("option_quotes", sa.Column("local_sequence", sa.BigInteger(), nullable=True))
    op.add_column("option_quotes", sa.Column("provider_sequence", sa.BigInteger(), nullable=True))

    # Preserve existing rows safely by backfilling event_uid from row id
    op.execute("UPDATE option_quotes SET event_uid = 'legacy_' || id::text WHERE event_uid IS NULL")
    op.alter_column("option_quotes", "event_uid", nullable=False)

    op.drop_constraint("uq_oq_inst_ts_src", "option_quotes", type_="unique")
    op.create_unique_constraint("uq_oq_event_uid", "option_quotes", ["instrument_id", "event_uid", "data_source"])
    op.create_index("ix_oq_inst_exch_ts", "option_quotes", ["instrument_id", "exchange_timestamp"])


def downgrade() -> None:
    op.drop_index("ix_oq_inst_exch_ts", table_name="option_quotes")
    op.drop_constraint("uq_oq_event_uid", "option_quotes", type_="unique")
    op.create_unique_constraint("uq_oq_inst_ts_src", "option_quotes", ["instrument_id", "exchange_timestamp", "data_source"])
    op.drop_column("option_quotes", "provider_sequence")
    op.drop_column("option_quotes", "local_sequence")
    op.drop_column("option_quotes", "received_at")
    op.drop_column("option_quotes", "event_uid")
