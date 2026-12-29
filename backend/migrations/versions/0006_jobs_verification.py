"""preparation jobs and email verification"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    # Existing accounts stay usable.
    op.add_column("users", sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("verify_hash", sa.String(64)))
    op.add_column("users", sa.Column("verify_expires", sa.DateTime(timezone=True)))
    op.create_table("preparation_jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32)),
        sa.Column("repo", sa.String(300), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("error", sa.String(300)),
        sa.Column("trial_id", sa.String(32)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_preparation_jobs_trial_id", "preparation_jobs", ["trial_id"])


def downgrade():
    op.drop_table("preparation_jobs")
    for name in ("verify_expires", "verify_hash", "verified"):
        op.drop_column("users", name)
