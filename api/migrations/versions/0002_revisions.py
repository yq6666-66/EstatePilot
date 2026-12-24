"""Keep prior requirement revisions and isolate the broker's unsaved viewing notes."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "draft_revisions",
        sa.Column("draft_id", sa.String(96), sa.ForeignKey("drafts.id"), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )
    op.create_table(
        "visit_drafts",
        sa.Column("customer_id", sa.String(96), sa.ForeignKey("customers.id"), primary_key=True),
        sa.Column("user_id", sa.String(96), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("visit_drafts")
    op.drop_table("draft_revisions")
