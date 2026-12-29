"""trial leases and cancellation"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.add_column("trials", sa.Column("lease_until", sa.DateTime(timezone=True)))
    op.add_column("trials", sa.Column("cancelled", sa.Boolean, nullable=False,
                                      server_default=sa.false()))
    op.add_column("report_cards", sa.Column("state", sa.String(20), nullable=False,
                                            server_default="Pending"))


def downgrade():
    op.drop_column("report_cards", "state")
    op.drop_column("trials", "cancelled")
    op.drop_column("trials", "lease_until")
