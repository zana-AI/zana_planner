"""Isolate machine readers by DB login, club link and revocable mentor grant."""
from alembic import op

revision = "051_mentor_reader"
down_revision = "050_study_exam_events"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA mentor_reader")
    op.execute("REVOKE ALL ON SCHEMA mentor_reader FROM PUBLIC")
    op.execute("""
        CREATE TABLE mentor_reader.bindings (
            login name PRIMARY KEY,
            learner_id text NOT NULL,
            mentor_id text NOT NULL,
            club_id text NOT NULL REFERENCES public.clubs(club_id) ON DELETE CASCADE,
            chat_id text NOT NULL,
            hidden_messages integer[] NOT NULL DEFAULT '{}',
            FOREIGN KEY (learner_id, mentor_id)
                REFERENCES public.mentor_plan_access(learner_id, mentor_id) ON DELETE CASCADE
        )
    """)
    # Never grant the login access to bindings, scope, or public base tables.
    views = {
        "scope": """
            SELECT b.club_id, b.chat_id, b.hidden_messages, g.*
            FROM mentor_reader.bindings b
            JOIN public.mentor_plan_access g USING (learner_id, mentor_id)
            JOIN public.clubs c ON c.club_id=b.club_id AND c.telegram_chat_id=b.chat_id
                AND c.owner_user_id=b.mentor_id
            WHERE b.login=current_user AND c.status='active'
              AND c.telegram_status IN ('ready','connected')
        """,
        "access": "SELECT club_id, chat_id, title, timezone, hidden_messages FROM mentor_reader.scope",
        "messages": """
            SELECT m.id, m.message_id, m.created_at_utc::timestamptz AS at,
                CASE WHEN m.message_type='bot' THEN 'bot'
                     WHEN m.user_id=g.learner_id THEN 'learner'
                     WHEN m.user_id=g.mentor_id THEN 'mentor' ELSE 'participant' END AS sender,
                CASE WHEN m.message_id=ANY(g.hidden_messages) THEN '[redacted]'
                     ELSE m.content END AS body
            FROM mentor_reader.scope g JOIN public.conversations m ON m.chat_id=g.chat_id
            WHERE m.message_type IN ('user','bot')
        """,
        "books": """
            SELECT p.current_id AS id, replace(p.text, '_', ' ') AS title,
                coalesce(sum(a.time_spent_hours),0) AS hours, count(a.action_uuid) AS session_count,
                max(a.at_utc::timestamptz) AS last_studied
            FROM mentor_reader.scope g JOIN public.promises p
              ON p.user_id=g.learner_id AND p.promise_uuid=ANY(g.promise_uuids)
            LEFT JOIN public.actions a ON a.user_id=g.learner_id AND a.promise_uuid=p.promise_uuid
              AND a.action_type='log_time' AND a.time_spent_hours>0
            WHERE p.is_deleted=0 GROUP BY p.promise_uuid,p.current_id,p.text
        """,
        "study_log": """
            SELECT p.current_id AS book_id, a.at_utc::timestamptz AS at, a.time_spent_hours AS hours
            FROM mentor_reader.scope g JOIN public.promises p
              ON p.user_id=g.learner_id AND p.promise_uuid=ANY(g.promise_uuids)
            JOIN public.actions a ON a.user_id=g.learner_id AND a.promise_uuid=p.promise_uuid
            WHERE p.is_deleted=0 AND a.action_type='log_time' AND a.time_spent_hours>0
        """,
        "sessions": """
            SELECT s.title,s.planned_start,s.planned_duration_min,s.status,s.notes
            FROM mentor_reader.scope g JOIN public.plan_sessions s
              ON s.user_id=g.learner_id AND s.id=ANY(g.session_ids)
        """,
        "exams": """
            SELECT e.title,e.exam_date,e.status,e.countdown_at,e.time_zone
            FROM mentor_reader.scope g JOIN public.study_exam_events e
              ON e.user_id=g.learner_id AND e.event_key=ANY(g.exam_event_keys)
        """,
    }
    for name, query in views.items():
        op.execute(f"CREATE VIEW mentor_reader.{name} WITH (security_barrier=true) AS {query}")


def downgrade():
    for name in ("exams", "sessions", "study_log", "books", "messages", "access", "scope"):
        op.execute(f"DROP VIEW mentor_reader.{name}")
    op.execute("DROP TABLE mentor_reader.bindings")
    op.execute("DROP SCHEMA mentor_reader")
