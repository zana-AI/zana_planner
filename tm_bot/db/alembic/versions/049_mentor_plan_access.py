"""Add scoped, revocable mentor access to a learner's study plan."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "049_mentor_plan_access"
down_revision = "048_club_content_activity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mentor_plan_access",
        sa.Column("learner_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mentor_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("promise_uuids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("session_ids", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.CheckConstraint("learner_id <> mentor_id", name="ck_mentor_plan_access_distinct_users"),
    )
    op.create_index("ix_mentor_plan_access_mentor", "mentor_plan_access", ["mentor_id"])


def downgrade() -> None:
    op.drop_table("mentor_plan_access")
