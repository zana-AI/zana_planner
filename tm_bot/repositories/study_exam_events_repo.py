"""Private exam dates and countdowns shown on a learner's dashboard."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from db.postgres_db import get_db_session


def list_study_exam_events(
    session: Session, user_id: str, event_keys: list[str] | None = None,
) -> list[dict]:
    query = """
        SELECT event_key, title, exam_date, status, countdown_at, time_zone
        FROM study_exam_events
        WHERE user_id = :user_id
    """
    if event_keys is not None:
        query += " AND event_key = ANY(CAST(:event_keys AS text[]))"
    query += " ORDER BY exam_date, event_key"
    rows = session.execute(text(query), {"user_id": user_id, "event_keys": event_keys}).mappings()
    return [dict(row) for row in rows]


class StudyExamEventsRepository:
    def list_for_user(self, user_id: str) -> list[dict]:
        with get_db_session() as session:
            return list_study_exam_events(session, user_id)

    def save_events(self, user_id: str, events: list[dict]) -> None:
        if not events:
            return
        with get_db_session() as session:
            session.execute(text("""
                INSERT INTO study_exam_events (user_id, event_key, title, exam_date, status, countdown_at, time_zone)
                VALUES (:user_id, :event_key, :title, :exam_date, :status, :countdown_at, :time_zone)
                ON CONFLICT (user_id, event_key) DO UPDATE SET
                    title = EXCLUDED.title, exam_date = EXCLUDED.exam_date, status = EXCLUDED.status,
                    countdown_at = EXCLUDED.countdown_at, time_zone = EXCLUDED.time_zone
            """), [{**event, "user_id": user_id} for event in events])
