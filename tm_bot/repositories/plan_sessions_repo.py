"""
Repository for plan_sessions and checklist_items tables.
Follows the existing raw-SQL + get_db_session() pattern.
"""
from datetime import datetime, timezone
from typing import List, Optional
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from db.postgres_db import dt_from_utc_iso, get_db_session, get_table_columns, resolve_promise_uuid, utc_now_iso


PLAN_SESSION_BASE_COLUMNS = [
    "id",
    "promise_uuid",
    "user_id",
    "title",
    "status",
    "planned_start",
    "planned_duration_min",
    "notes",
    "created_at",
]


def _plan_session_columns(session) -> set[str]:
    return set(get_table_columns(session, "plan_sessions"))


def _plan_session_select(columns: set[str], alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    parts = [f"{prefix}{column}" for column in PLAN_SESSION_BASE_COLUMNS]
    optional_columns = {
        "content_id": "NULL::text",
        "notified_at": "NULL::text",
        "reminder_enabled": "1",
        "reminder_offset_min": "10",
        "actual_duration_min": "NULL::integer",
        "completed_at_utc": "NULL::text",
    }
    for column, fallback in optional_columns.items():
        if column in columns:
            parts.append(f"{prefix}{column}")
        else:
            parts.append(f"{fallback} AS {column}")
    return ", ".join(parts)


def _row_to_dict(row) -> dict:
    data = dict(row)
    data["reminder_enabled"] = bool(data.get("reminder_enabled", True))
    if data.get("reminder_offset_min") is None:
        data["reminder_offset_min"] = 10
    return data


class PlanSessionsRepository:

    def __init__(self) -> None:
        pass

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    def list_for_promise(self, promise_uuid: str, user_id: int) -> List[dict]:
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            rows = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns)}
                    FROM plan_sessions
                    WHERE promise_uuid = :promise_uuid AND user_id = :user_id
                    ORDER BY planned_start NULLS LAST, created_at
                """),
                {"promise_uuid": promise_uuid, "user_id": user},
            ).mappings().fetchall()

            results = []
            for r in rows:
                checklist = self._get_checklist(session, r["id"])
                results.append({**_row_to_dict(r), "checklist": checklist})
            return results

    def create(self, promise_uuid: Optional[str], user_id: int, data: dict) -> dict:
        """Create a planned session.

        `promise_uuid` may be None: since migration 037 a session needs only a
        time, and may point at content, at a promise, at both, or at neither.
        """
        user = str(user_id)
        checklist_data = data.pop("checklist", [])
        reminder_enabled = data.get("reminder_enabled", True)
        reminder_offset_min = data.get("reminder_offset_min", 10)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            insert_columns = [
                "promise_uuid",
                "user_id",
                "title",
                "status",
                "planned_start",
                "planned_duration_min",
                "notes",
                "created_at",
            ]
            values = [
                ":promise_uuid",
                ":user_id",
                ":title",
                "'planned'",
                ":planned_start",
                ":planned_duration_min",
                ":notes",
                ":created_at",
            ]
            params = {
                "promise_uuid": promise_uuid,
                "user_id": user,
                "title": data.get("title"),
                "planned_start": data.get("planned_start"),
                "planned_duration_min": data.get("planned_duration_min"),
                "notes": data.get("notes"),
                "created_at": utc_now_iso(),
            }
            if "content_id" in columns:
                insert_columns.append("content_id")
                values.append(":content_id")
                params["content_id"] = data.get("content_id")
            if "reminder_enabled" in columns:
                insert_columns.append("reminder_enabled")
                values.append(":reminder_enabled")
                params["reminder_enabled"] = 1 if reminder_enabled else 0
            if "reminder_offset_min" in columns:
                insert_columns.append("reminder_offset_min")
                values.append(":reminder_offset_min")
                params["reminder_offset_min"] = int(reminder_offset_min)
            result = session.execute(
                text(f"""
                    INSERT INTO plan_sessions
                        ({", ".join(insert_columns)})
                    VALUES
                        ({", ".join(values)})
                    RETURNING {_plan_session_select(columns)}
                """),
                params,
            ).mappings().fetchone()

            session_id = result["id"]
            for i, item in enumerate(checklist_data):
                session.execute(
                    text("""
                        INSERT INTO checklist_items (session_id, text, done, position)
                        VALUES (:session_id, :text, :done, :position)
                    """),
                    {
                        "session_id": session_id,
                        "text": item["text"],
                        "done": int(item.get("done", False)),
                        "position": i,
                    },
                )
            checklist = self._get_checklist(session, session_id)
            return {**_row_to_dict(result), "checklist": checklist}

    def find_for_content(self, promise_uuid: str, user_id: int, content_id: str) -> Optional[dict]:
        """Return an existing session linking this content to this promise, or None.

        Used to avoid creating duplicate watch/read sessions when content is
        re-assigned to the same promise.
        """
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            if "content_id" not in columns:
                return None
            row = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns)}
                    FROM plan_sessions
                    WHERE promise_uuid = :promise_uuid
                      AND user_id = :user_id
                      AND content_id = :content_id
                    ORDER BY created_at
                    LIMIT 1
                """),
                {"promise_uuid": promise_uuid, "user_id": user, "content_id": content_id},
            ).mappings().fetchone()
            return _row_to_dict(row) if row else None

    def get(self, session_id: int, user_id: int) -> Optional[dict]:
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            row = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns)}
                    FROM plan_sessions
                    WHERE id = :session_id AND user_id = :user_id
                """),
                {"session_id": session_id, "user_id": user},
            ).mappings().fetchone()
            if not row:
                return None
            checklist = self._get_checklist(session, row["id"])
            return {**_row_to_dict(row), "checklist": checklist}

    def update_status(
        self, session_id: int, user_id: int, status: str, *, activity_already_logged: bool = False,
        actual_duration_min: Optional[int] = None,
    ) -> Optional[dict]:
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            previous = session.execute(
                text("""
                    SELECT status, promise_uuid, title, notes, planned_start, planned_duration_min
                    FROM plan_sessions
                    WHERE id = :session_id AND user_id = :user_id
                    FOR UPDATE
                """),
                {"session_id": session_id, "user_id": user},
            ).mappings().fetchone()
            if not previous:
                return None
            transition_to_done = status == "done" and previous["status"] != "done"
            transition_from_done = status != "done" and previous["status"] == "done"
            changes = ["status = :status"]
            params = {"status": status, "session_id": session_id, "user_id": user}
            if "actual_duration_min" in columns and (transition_to_done or transition_from_done):
                changes.append("actual_duration_min = :actual_duration_min")
                params["actual_duration_min"] = actual_duration_min if transition_to_done else None
            if "completed_at_utc" in columns and (transition_to_done or transition_from_done):
                changes.append("completed_at_utc = :completed_at_utc")
                params["completed_at_utc"] = utc_now_iso() if transition_to_done else None
            result = session.execute(
                text(f"""
                    UPDATE plan_sessions SET {', '.join(changes)}
                    WHERE id = :session_id AND user_id = :user_id
                    RETURNING {_plan_session_select(columns)}
                """),
                params,
            ).mappings().fetchone()

            # The bot, web app, and LLM all update this repository. Keep the
            # completion log in the same transaction as the status change.
            # A stable action UUID prevents duplicate logs on retries.
            action_uuid = str(uuid5(NAMESPACE_URL, f"xaana:plan-session:{session_id}"))
            if transition_to_done and not activity_already_logged:
                duration_min = actual_duration_min or previous["planned_duration_min"]
                if previous["promise_uuid"] and duration_min and duration_min > 0:
                    promise_id = session.execute(
                        text("""
                            SELECT current_id FROM promises
                            WHERE promise_uuid = :promise_uuid AND user_id = :user_id
                        """),
                        {"promise_uuid": previous["promise_uuid"], "user_id": user},
                    ).scalar()
                    if promise_id:
                        now = datetime.now(timezone.utc)
                        planned_at = dt_from_utc_iso(previous["planned_start"])
                        at_utc = planned_at.isoformat().replace("+00:00", "Z") if planned_at and planned_at <= now else utc_now_iso()
                        notes = "\n".join(part for part in (previous["title"], previous["notes"]) if part) or None
                        session.execute(
                            text("""
                                INSERT INTO actions (
                                    action_uuid, user_id, promise_uuid, promise_id_text,
                                    action_type, time_spent_hours, at_utc, notes
                                ) VALUES (
                                    :action_uuid, :user_id, :promise_uuid, :promise_id,
                                    'log_time', :hours, :at_utc, :notes
                                ) ON CONFLICT (action_uuid) DO NOTHING
                            """),
                            {"action_uuid": action_uuid, "user_id": user,
                             "promise_uuid": previous["promise_uuid"], "promise_id": promise_id,
                             "hours": duration_min / 60.0, "at_utc": at_utc, "notes": notes},
                        )
            elif transition_from_done:
                session.execute(
                    text("DELETE FROM actions WHERE action_uuid = :action_uuid AND user_id = :user_id"),
                    {"action_uuid": action_uuid, "user_id": user},
                )
            checklist = self._get_checklist(session, result["id"])
            return {**_row_to_dict(result), "checklist": checklist}

    def delete(self, session_id: int, user_id: int) -> bool:
        user = str(user_id)
        with get_db_session() as session:
            result = session.execute(
                text("DELETE FROM plan_sessions WHERE id = :session_id AND user_id = :user_id"),
                {"session_id": session_id, "user_id": user},
            )
            return result.rowcount > 0

    def update(self, session_id: int, user_id: int, data: dict) -> Optional[dict]:
        """Patch mutable fields for a planned session."""
        user = str(user_id)
        allowed = {
            "title",
            "planned_start",
            "planned_duration_min",
            "notes",
            "reminder_enabled",
            "reminder_offset_min",
        }
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            allowed = {field for field in allowed if field in columns}
            fields = {k: v for k, v in data.items() if k in allowed}
            if not fields:
                return self.get(session_id, int(user_id))
            if "reminder_enabled" in fields:
                fields["reminder_enabled"] = 1 if fields["reminder_enabled"] else 0
            set_clause = ", ".join(f"{k} = :{k}" for k in fields)
            if (
                "notified_at" in columns
                and ("planned_start" in fields or "reminder_offset_min" in fields or "reminder_enabled" in fields)
            ):
                set_clause += ", notified_at = NULL"
            params = {**fields, "session_id": session_id, "user_id": user}
            result = session.execute(
                text(f"""
                    UPDATE plan_sessions SET {set_clause}
                    WHERE id = :session_id AND user_id = :user_id
                    RETURNING {_plan_session_select(columns)}
                """),
                params,
            ).mappings().fetchone()
            if not result:
                return None
            checklist = self._get_checklist(session, result["id"])
            return {**_row_to_dict(result), "checklist": checklist}

    # ------------------------------------------------------------------
    # Checklist items
    # ------------------------------------------------------------------

    def toggle_checklist_item(self, item_id: int, session_id: int, user_id: int, done: bool) -> Optional[dict]:
        user = str(user_id)
        with get_db_session() as session:
            # Serialize ticks on a list so two devices cannot miss the last step.
            owner = session.execute(
                text("SELECT id FROM plan_sessions WHERE id = :sid AND user_id = :uid FOR UPDATE"),
                {"sid": session_id, "uid": user},
            ).fetchone()
            if not owner:
                return None
            changed = session.execute(
                text("""
                    UPDATE checklist_items SET done = :done
                    WHERE id = :item_id AND session_id = :session_id
                """),
                {"done": int(done), "item_id": item_id, "session_id": session_id},
            )
            if not changed.rowcount:
                return None
            # Standalone, untimed lists (e.g. arranging a class) carry no
            # study credit. A book or video still needs explicit completion.
            session.execute(text("""
                UPDATE plan_sessions SET status = :state, completed_at_utc = :completed
                WHERE id = :sid AND user_id = :uid AND status = :previous
                  AND promise_uuid IS NULL AND content_id IS NULL
                  AND planned_duration_min IS NULL AND actual_duration_min IS NULL
                  AND (:undo OR NOT EXISTS (
                      SELECT 1 FROM checklist_items WHERE session_id = :sid AND done = 0
                  ))
            """), {"sid": session_id, "uid": user, "undo": not done,
                   "state": "done" if done else "planned", "previous": "planned" if done else "done",
                   "completed": utc_now_iso() if done else None})
        # Re-fetch with a fresh session (get_db_session commits on exit)
        return self.get(session_id, user_id)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def list_sessions_needing_reminder(self, lookahead_minutes: int = 1) -> List[dict]:
        """Find planned sessions whose reminder window is due.

        The reminder time is planned_start minus reminder_offset_min. To avoid
        notifying for very stale sessions, ignore sessions whose planned_start is
        more than 30 minutes in the past.
        """
        from datetime import datetime, timedelta, timezone

        now_utc = datetime.now(timezone.utc).replace(microsecond=0)
        lower_bound = (now_utc - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        max_upper_bound = (now_utc + timedelta(minutes=1440 + lookahead_minutes)).isoformat().replace("+00:00", "Z")

        with get_db_session() as session:
            columns = _plan_session_columns(session)
            select_columns = _plan_session_select(columns, alias="ps")
            reminder_enabled_filter = "AND ps.reminder_enabled = 1" if "reminder_enabled" in columns else ""
            notified_filter = "AND ps.notified_at IS NULL" if "notified_at" in columns else ""
            rows = session.execute(
                text(f"""
                    SELECT {select_columns},
                           p.current_id AS promise_id, p.text AS promise_text
                    FROM plan_sessions ps
                    LEFT JOIN promises p ON p.promise_uuid = ps.promise_uuid
                    WHERE ps.status = 'planned'
                      AND (ps.promise_uuid IS NULL OR (p.is_deleted = 0 AND p.suspended_at_utc IS NULL))
                      {reminder_enabled_filter}
                      AND ps.planned_start IS NOT NULL
                      AND ps.planned_start >= :lower_bound
                      AND ps.planned_start <= :max_upper_bound
                      {notified_filter}
                    ORDER BY ps.planned_start
                """),
                {"lower_bound": lower_bound, "max_upper_bound": max_upper_bound},
            ).mappings().fetchall()

            due = []
            for r in rows:
                data = _row_to_dict(r)
                try:
                    planned_start = datetime.fromisoformat(str(data["planned_start"]).replace("Z", "+00:00"))
                    offset = data.get("reminder_offset_min")
                    reminder_at = planned_start - timedelta(minutes=int(10 if offset is None else offset))
                    if reminder_at <= now_utc + timedelta(minutes=lookahead_minutes):
                        due.append(data)
                except Exception:
                    continue
            return due

    def mark_plan_session_notified(self, session_id: int) -> None:
        """Mark a planned session as notified by setting notified_at to now."""
        with get_db_session() as session:
            session.execute(
                text("""
                    UPDATE plan_sessions
                    SET notified_at = :notified_at
                    WHERE id = :session_id
                """),
                {"session_id": session_id, "notified_at": utc_now_iso()},
            )

    def clear_plan_session_notified(self, session_id: int) -> None:
        """Clear notified_at so a failed reminder can be retried."""
        with get_db_session() as session:
            session.execute(
                text("UPDATE plan_sessions SET notified_at = NULL WHERE id = :session_id"),
                {"session_id": session_id},
            )

    def snooze_plan_session(self, session_id: int, user_id: int, new_planned_start: str) -> Optional[dict]:
        """Update planned_start and reset notified_at so a new reminder will fire."""
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            extra_sets = ""
            if "notified_at" in columns:
                extra_sets += ", notified_at = NULL"
            if "reminder_offset_min" in columns:
                extra_sets += ", reminder_offset_min = 0"
            result = session.execute(
                text(f"""
                    UPDATE plan_sessions
                    SET planned_start = :planned_start{extra_sets}
                    WHERE id = :session_id AND user_id = :user_id
                    RETURNING {_plan_session_select(columns)}
                """),
                {"session_id": session_id, "user_id": user, "planned_start": new_planned_start},
            ).mappings().fetchone()
            if not result:
                return None
            checklist = self._get_checklist(session, result["id"])
            return {**_row_to_dict(result), "checklist": checklist}

    def list_planned_by_promise_uuids(self, promise_uuids: List[str], user_id: int) -> dict:
        """Bulk-fetch all planned sessions for a list of promise_uuids, grouped by promise_uuid."""
        if not promise_uuids:
            return {}
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            rows = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns)}
                    FROM plan_sessions
                    WHERE promise_uuid = ANY(:uuids) AND user_id = :user_id
                      AND status = 'planned'
                    ORDER BY planned_start NULLS LAST, created_at
                """),
                {"uuids": promise_uuids, "user_id": user},
            ).mappings().fetchall()

            result: dict = {}
            for r in rows:
                uuid = r["promise_uuid"]
                if uuid not in result:
                    result[uuid] = []
                result[uuid].append(_row_to_dict(r))
            return result

    def list_upcoming_for_user(self, user_id: int, since_iso: str, until_iso: str) -> List[dict]:
        """List all planned sessions for a user between two ISO datetime strings.

        Joins with the promises table to include promise_id and promise_text.
        Only returns sessions with status='planned'.
        """
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            rows = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns, alias="ps")},
                           p.current_id AS promise_id, p.text AS promise_text
                    FROM plan_sessions ps
                    LEFT JOIN promises p ON p.promise_uuid = ps.promise_uuid
                    WHERE ps.user_id = :user_id
                      AND ps.status = 'planned'
                      AND (ps.promise_uuid IS NULL OR (p.is_deleted = 0 AND p.suspended_at_utc IS NULL))
                      AND ps.planned_start >= :since_iso
                      AND ps.planned_start <= :until_iso
                    ORDER BY ps.planned_start
                """),
                {"user_id": user, "since_iso": since_iso, "until_iso": until_iso},
            ).mappings().fetchall()
            return [
                {**_row_to_dict(r), "checklist": self._get_checklist(session, r["id"])}
                for r in rows
            ]

    def list_active_planned_for_user(self, user_id: int, since_iso: str) -> List[dict]:
        """List planned sessions that still lie ahead: dated today/future, or with no
        time set yet (e.g. accepted from a proposal). Past-dated planned sessions are
        excluded so stale leftovers don't surface. Joined with the promise for grouping.
        """
        user = str(user_id)
        with get_db_session() as session:
            columns = _plan_session_columns(session)
            rows = session.execute(
                text(f"""
                    SELECT {_plan_session_select(columns, alias="ps")},
                           p.current_id AS promise_id, p.text AS promise_text
                    FROM plan_sessions ps
                    LEFT JOIN promises p ON p.promise_uuid = ps.promise_uuid
                    WHERE ps.user_id = :user_id
                      AND ps.status = 'planned'
                      AND (ps.promise_uuid IS NULL OR (p.is_deleted = 0 AND p.suspended_at_utc IS NULL))
                      AND (ps.planned_start IS NULL OR ps.planned_start >= :since_iso)
                    ORDER BY ps.planned_start NULLS LAST
                """),
                {"user_id": user, "since_iso": since_iso},
            ).mappings().fetchall()
            return [
                {**_row_to_dict(r), "checklist": self._get_checklist(session, r["id"])}
                for r in rows
            ]

    @staticmethod
    def _get_checklist(session, plan_session_id: int) -> List[dict]:
        rows = session.execute(
            text("""
                SELECT id, session_id, text, done, position
                FROM checklist_items
                WHERE session_id = :sid
                ORDER BY position
            """),
            {"sid": plan_session_id},
        ).mappings().fetchall()
        return [
            {
                "id": r["id"],
                "text": r["text"],
                "done": bool(r["done"]),
                "position": r["position"],
            }
            for r in rows
        ]
