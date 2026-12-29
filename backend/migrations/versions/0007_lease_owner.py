"""lease fencing token"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.add_column("trials", sa.Column("lease_owner", sa.String(32)))


def downgrade():
    op.drop_column("trials", "lease_owner")
