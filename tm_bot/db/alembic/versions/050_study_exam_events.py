"""Store each learner's dated exams and scope Mentor access to selected events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "050_study_exam_events"
down_revision = "049_mentor_plan_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "study_exam_events",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("event_key", sa.Text(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("countdown_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("time_zone", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('scheduled', 'attended', 'absent', 'tentative')", name="ck_study_exam_events_status"),
        sa.CheckConstraint("(countdown_at IS NULL) = (time_zone IS NULL)", name="ck_study_exam_events_countdown_zone"),
    )
    op.add_column(
        "mentor_plan_access",
        sa.Column("exam_event_keys", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("mentor_plan_access", "exam_event_keys")
    op.drop_table("study_exam_events")
