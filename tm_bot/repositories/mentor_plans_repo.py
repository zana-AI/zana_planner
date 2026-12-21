"""Study-plan sharing. Every read is scoped to an explicit learner–mentor grant."""

from zoneinfo import ZoneInfo

from sqlalchemy import text

from db.postgres_db import get_db_session
from repositories.study_exam_events_repo import list_study_exam_events


class MentorPlansRepository:
    def grant(
        self, learner_id: str, mentor_id: str, title: str, timezone: str,
        promise_uuids: list[str], session_ids: list[int],
    ) -> None:
        """Create or replace the exact sharing scope, after checking ownership."""
        ZoneInfo(timezone)
        params = dict(
            learner_id=learner_id, mentor_id=mentor_id, title=title, timezone=timezone,
            promise_uuids=list(dict.fromkeys(promise_uuids)), session_ids=list(dict.fromkeys(session_ids)),
        )
        with get_db_session() as session:
            row = session.execute(text("""
                INSERT INTO mentor_plan_access (learner_id, mentor_id, title, timezone, promise_uuids, session_ids)
                SELECT :learner_id, :mentor_id, :title, :timezone, :promise_uuids, :session_ids
                WHERE (SELECT count(*) FROM promises WHERE user_id = :learner_id
                         AND is_deleted = 0 AND promise_uuid = ANY(:promise_uuids)) = cardinality(CAST(:promise_uuids AS text[]))
                  AND (SELECT count(*) FROM plan_sessions WHERE user_id = :learner_id
                         AND id = ANY(:session_ids)) = cardinality(CAST(:session_ids AS integer[]))
                ON CONFLICT (learner_id, mentor_id) DO UPDATE SET title = EXCLUDED.title,
                    timezone = EXCLUDED.timezone, promise_uuids = EXCLUDED.promise_uuids, session_ids = EXCLUDED.session_ids
                RETURNING mentor_id
            """), params).scalar_one_or_none()
            if row is None:
                raise ValueError("Selected books and sessions must belong to the learner")

    def list_access(self, user_id: str) -> dict:
        with get_db_session() as session:
            rows = session.execute(text("""
                SELECT g.learner_id, g.mentor_id, g.title,
                       NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), '') AS name
                FROM mentor_plan_access g
                JOIN users u ON u.user_id = CASE WHEN g.mentor_id = :uid THEN g.learner_id ELSE g.mentor_id END
                WHERE g.learner_id = :uid OR g.mentor_id = :uid
                ORDER BY g.title, u.user_id
            """), {"uid": user_id}).mappings().all()
        return {
            "plans": [{"learner_id": r["learner_id"], "title": r["title"], "name": r["name"]}
                      for r in rows if r["mentor_id"] == user_id],
            "shared_with": [{"mentor_id": r["mentor_id"], "title": r["title"], "name": r["name"]}
                            for r in rows if r["learner_id"] == user_id],
        }

    def get_plan(self, learner_id: str, mentor_id: str) -> dict | None:
        params = {"learner_id": learner_id, "mentor_id": mentor_id}
        with get_db_session() as session:
            grant = session.execute(text("""
                SELECT g.title, g.timezone, g.exam_event_keys,
                       NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), '') AS name
                FROM mentor_plan_access g JOIN users u ON u.user_id = g.learner_id
                WHERE g.learner_id = :learner_id AND g.mentor_id = :mentor_id
                FOR SHARE OF g
            """), params).mappings().one_or_none()
            if grant is None:
                return None

            books = session.execute(text("""
                SELECT p.current_id AS id, replace(p.text, '_', ' ') AS title,
                    COALESCE(sum(a.time_spent_hours), 0) AS hours,
                    count(a.action_uuid) AS session_count,
                    (max(a.at_utc)::timestamptz AT TIME ZONE g.timezone)::date AS last_studied
                FROM mentor_plan_access g
                JOIN promises p ON p.user_id = g.learner_id AND p.promise_uuid = ANY(g.promise_uuids)
                LEFT JOIN actions a ON a.user_id = g.learner_id AND a.promise_uuid = p.promise_uuid
                    AND a.action_type = 'log_time' AND a.time_spent_hours > 0
                WHERE g.learner_id = :learner_id AND g.mentor_id = :mentor_id AND p.is_deleted = 0
                GROUP BY p.promise_uuid, g.timezone
                ORDER BY hours DESC, p.current_id
            """), params).mappings().all()
            sessions = session.execute(text("""
                SELECT s.id, s.title, s.planned_start, s.planned_duration_min, s.status, s.notes,
                    (s.promise_uuid IS NULL AND s.content_id IS NULL AND s.planned_duration_min IS NULL) AS standalone,
                    COALESCE((
                        SELECT json_agg(json_build_object(
                            'id', c.id, 'text', c.text, 'done', c.done = 1, 'position', c.position
                        ) ORDER BY c.position, c.id)
                        FROM checklist_items c WHERE c.session_id = s.id
                    ), '[]'::json) AS checklist
                FROM mentor_plan_access g
                JOIN plan_sessions s ON s.user_id = g.learner_id AND s.id = ANY(g.session_ids)
                WHERE g.learner_id = :learner_id AND g.mentor_id = :mentor_id
                ORDER BY s.planned_start NULLS LAST, s.id
            """), params).mappings().all()
            exam_keys = grant["exam_event_keys"]
            return {
                "title": grant["title"],
                "timezone": grant["timezone"],
                "name": grant["name"],
                "books": [dict(row) for row in books],
                "sessions": [dict(row) for row in sessions],
                "exam_events": list_study_exam_events(session, learner_id, exam_keys) if exam_keys else [],
            }

    def share_exam_events(self, learner_id: str, mentor_id: str, event_keys: list[str]) -> None:
        params = dict(learner_id=learner_id, mentor_id=mentor_id, event_keys=list(dict.fromkeys(event_keys)))
        with get_db_session() as session:
            grant = session.execute(text("""
                UPDATE mentor_plan_access
                SET exam_event_keys = :event_keys
                WHERE learner_id = :learner_id AND mentor_id = :mentor_id
                  AND (SELECT count(*) FROM study_exam_events
                       WHERE user_id = :learner_id AND event_key = ANY(:event_keys))
                      = cardinality(CAST(:event_keys AS text[]))
                RETURNING mentor_id
            """), params).scalar_one_or_none()
            if grant is None:
                raise ValueError("An existing Mentor grant and learner-owned exam events are required")

    def revoke(self, learner_id: str, mentor_id: str) -> bool:
        with get_db_session() as session:
            return bool(session.execute(text("""
                DELETE FROM mentor_plan_access WHERE learner_id = :learner_id AND mentor_id = :mentor_id
            """), {"learner_id": learner_id, "mentor_id": mentor_id}).rowcount)
