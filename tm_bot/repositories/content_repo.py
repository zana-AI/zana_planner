"""
Repository for content catalog, user_content, consumption events, and rollup heatmaps.
"""
import json
import logging
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from db.postgres_db import get_db_session, utc_now_iso, resolve_promise_uuid

logger = logging.getLogger(__name__)


def _now() -> str:
    return utc_now_iso()


class ContentRepository:
    """PostgreSQL-backed content and user_content repository."""

    def __init__(self) -> None:
        pass

    def upsert_content(
        self,
        canonical_url: str,
        original_url: str,
        provider: str,
        content_type: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        author_channel: Optional[str] = None,
        language: Optional[str] = None,
        published_at: Optional[str] = None,
        duration_seconds: Optional[float] = None,
        estimated_read_seconds: Optional[int] = None,
        thumbnail_url: Optional[str] = None,
        metadata_json: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Insert or update content by canonical_url; returns content id."""
        now = _now()
        meta = json.dumps(metadata_json or {})
        content_id = str(uuid.uuid4())
        with get_db_session() as session:
            session.execute(
                text("""
                    INSERT INTO content (
                        id, canonical_url, original_url, provider, content_type,
                        title, description, author_channel, language, published_at,
                        duration_seconds, estimated_read_seconds, thumbnail_url,
                        metadata_json, created_at, updated_at
                    ) VALUES (
                        :id, :canonical_url, :original_url, :provider, :content_type,
                        :title, :description, :author_channel, :language, :published_at,
                        :duration_seconds, :estimated_read_seconds, :thumbnail_url,
                        CAST(:metadata_json AS jsonb), :created_at, :updated_at
                    )
                    ON CONFLICT (canonical_url) DO UPDATE SET
                        original_url = EXCLUDED.original_url,
                        provider = EXCLUDED.provider,
                        content_type = EXCLUDED.content_type,
                        title = COALESCE(EXCLUDED.title, content.title),
                        description = COALESCE(EXCLUDED.description, content.description),
                        author_channel = COALESCE(EXCLUDED.author_channel, content.author_channel),
                        language = COALESCE(EXCLUDED.language, content.language),
                        published_at = COALESCE(EXCLUDED.published_at, content.published_at),
                        duration_seconds = COALESCE(EXCLUDED.duration_seconds, content.duration_seconds),
                        estimated_read_seconds = COALESCE(EXCLUDED.estimated_read_seconds, content.estimated_read_seconds),
                        thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, content.thumbnail_url),
                        -- Refreshing provider fields must retain editorial tags and provenance.
                        metadata_json = COALESCE(content.metadata_json, '{}'::jsonb)
                            || COALESCE(EXCLUDED.metadata_json, '{}'::jsonb),
                        updated_at = EXCLUDED.updated_at
                """),
                {
                    "id": content_id,
                    "canonical_url": canonical_url,
                    "original_url": original_url,
                    "provider": provider,
                    "content_type": content_type,
                    "title": title,
                    "description": description,
                    "author_channel": author_channel,
                    "language": language,
                    "published_at": published_at,
                    "duration_seconds": duration_seconds,
                    "estimated_read_seconds": estimated_read_seconds,
                    "thumbnail_url": thumbnail_url,
                    "metadata_json": meta,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            row = session.execute(
                text("SELECT id FROM content WHERE canonical_url = :canonical_url"),
                {"canonical_url": canonical_url},
            ).mappings().fetchone()
            if row:
                content_id = str(row["id"])
        return content_id

    def get_content_by_id(self, content_id: str) -> Optional[Dict[str, Any]]:
        """Return content row as dict or None."""
        with get_db_session() as session:
            row = session.execute(
                text("""
                    SELECT id, canonical_url, original_url, provider, content_type,
                           title, description, author_channel, language, published_at,
                           duration_seconds, estimated_read_seconds, thumbnail_url,
                           metadata_json, owner_user_id, visibility, club_id,
                           created_at, updated_at
                    FROM content WHERE id = :content_id
                """),
                {"content_id": content_id},
            ).mappings().fetchone()
        if not row:
            return None
        return dict(row)

    def get_content_by_canonical_url(self, canonical_url: str) -> Optional[Dict[str, Any]]:
        """Return content row as dict or None."""
        with get_db_session() as session:
            row = session.execute(
                text("""
                    SELECT id, canonical_url, original_url, provider, content_type,
                           title, description, author_channel, language, published_at,
                           duration_seconds, estimated_read_seconds, thumbnail_url,
                           metadata_json, owner_user_id, visibility, club_id,
                           created_at, updated_at
                    FROM content WHERE canonical_url = :canonical_url
                """),
                {"canonical_url": canonical_url},
            ).mappings().fetchone()
        if not row:
            return None
        return dict(row)

    def claim_content_owner(self, content_id: str, user_id: str) -> None:
        """Assign the first saver as owner without stealing an existing item."""
        with get_db_session() as session:
            session.execute(
                text(
                    "UPDATE content SET owner_user_id = :user_id "
                    "WHERE id = :content_id AND owner_user_id IS NULL"
                ),
                {"content_id": str(content_id), "user_id": str(user_id)},
            )

    def list_unclassified_pdf_assets(self) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = session.execute(text("""
                SELECT c.id AS content_id, asset.id AS asset_id, asset.storage_uri
                FROM content c
                JOIN LATERAL (
                    SELECT id, storage_uri FROM content_asset
                    WHERE content_id = c.id AND asset_type = 'pdf_source'
                    ORDER BY created_at DESC, id DESC LIMIT 1
                ) asset ON TRUE
                WHERE c.provider = 'telegram_pdf' AND NULLIF(TRIM(c.language), '') IS NULL
            """)).mappings().all()
        return [dict(row) for row in rows]

    def fill_pdf_language(self, content_id: str, asset_id: str, language: str) -> bool:
        with get_db_session() as session:
            changed = session.execute(text("""
                UPDATE content SET language = :language
                WHERE id = :content_id AND provider = 'telegram_pdf'
                  AND NULLIF(TRIM(language), '') IS NULL AND :asset_id = (
                    SELECT id FROM content_asset WHERE content_id = :content_id AND asset_type = 'pdf_source'
                    ORDER BY created_at DESC, id DESC LIMIT 1
                  )
            """), {"content_id": content_id, "asset_id": asset_id, "language": language})
            return bool(changed.rowcount)

    def can_access_content(self, user_id: str, content_id: str) -> bool:
        """Whether a user may save/open content under its current access policy."""
        with get_db_session() as session:
            row = session.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM content c
                        WHERE c.id = :content_id
                          AND (
                            c.owner_user_id = :user_id
                            OR c.visibility = 'public'
                            OR EXISTS (
                                SELECT 1 FROM user_content uc
                                WHERE uc.content_id = c.id AND uc.user_id = :user_id
                            )
                            OR (
                                c.visibility = 'club'
                                AND c.club_id IS NOT NULL
                                AND EXISTS (
                                    SELECT 1 FROM club_members cm
                                    WHERE cm.club_id = c.club_id
                                      AND cm.user_id = :user_id
                                      AND cm.status = 'active'
                                )
                            )
                              OR EXISTS (
                                  SELECT 1 FROM content_club_shares s
                                  JOIN club_members cm ON cm.club_id = s.club_id
                                  JOIN clubs cl ON cl.club_id = s.club_id
                                  WHERE s.content_id = c.id AND s.status = 'sent'
                                    AND cm.user_id = :user_id AND cm.status = 'active'
                                    AND COALESCE(cl.status, 'active') = 'active'
                              )
                          )
                    )
                    """
                ),
                {"content_id": str(content_id), "user_id": str(user_id)},
            ).scalar()
        return bool(row)

    def make_curated_video_public(self, content_id: str) -> None:
        """Repair a legacy Explore video whose row was left private."""
        with get_db_session() as session:
            session.execute(text("""UPDATE content SET visibility='public', updated_at=now()
                WHERE id=:content_id AND provider='youtube' AND visibility='private'"""),
                {"content_id": content_id})

    def add_user_content(
        self,
        user_id: str,
        content_id: str,
        assigned_promise_id: Optional[str] = None,
    ) -> str:
        """Add user_content; returns user_content id (existing or new)."""
        uc_id = str(uuid.uuid4())
        now = _now()
        with get_db_session() as session:
            session.execute(
                text("""
                    INSERT INTO user_content (
                        id, user_id, content_id, status, added_at,
                        assigned_promise_id, assigned_at
                    )
                    VALUES (
                        :id, :user_id, :content_id, 'saved', :added_at,
                        :assigned_promise_id,
                        CASE WHEN :assigned_promise_id IS NULL THEN NULL ELSE :added_at END
                    )
                    ON CONFLICT (user_id, content_id) DO UPDATE SET
                        assigned_promise_id = COALESCE(EXCLUDED.assigned_promise_id, user_content.assigned_promise_id),
                        assigned_at = CASE
                            WHEN EXCLUDED.assigned_promise_id IS NULL THEN user_content.assigned_at
                            ELSE EXCLUDED.assigned_at
                        END
                """),
                {
                    "id": uc_id,
                    "user_id": user_id,
                    "content_id": content_id,
                    "added_at": now,
                    "assigned_promise_id": assigned_promise_id,
                },
            )
            row = session.execute(
                text("SELECT id FROM user_content WHERE user_id = :user_id AND content_id = :content_id"),
                {"user_id": user_id, "content_id": content_id},
            ).mappings().fetchone()
            saved_id = str(row["id"]) if row else uc_id
        self.request_youtube_transcript(content_id)
        return saved_id

    def request_youtube_transcript(self, content_id: str) -> None:
        """Queue a server-first caption fetch; queue errors never fail the save."""
        try:
            content = self.get_content_by_id(content_id) or {}
            if str(content.get("provider") or "").lower() != "youtube":
                return
            metadata = content.get("metadata_json") or {}
            if isinstance(metadata, str):
                metadata = json.loads(metadata)
            video_id = metadata.get("video_id") if isinstance(metadata, dict) else None
            if not video_id:
                from utils.youtube_utils import extract_video_id
                video_id = extract_video_id(content.get("original_url") or content.get("canonical_url") or "")
            if not video_id:
                return
            from repositories.video_transcript_fetch_queue_repo import VideoTranscriptFetchQueueRepository
            VideoTranscriptFetchQueueRepository().enqueue(str(video_id))
        except Exception as exc:
            logger.warning("Could not queue transcript for content %s: %s", content_id, exc)

    def assign_user_content_to_promise(self, user_id: str, content_id: str, promise_id: str) -> str:
        """Ensure content is saved and linked to a promise/task.

        Also creates a watch/read plan_session on the promise for this content
        (deduped, best-effort) so the consumption shows up in the user's plan.
        """
        # FK references promises.promise_uuid — resolve short current_id first
        promise_uuid = None
        try:
            with get_db_session() as session:
                promise_uuid = resolve_promise_uuid(session, str(user_id), str(promise_id))
        except Exception:
            pass
        uc_id = self.add_user_content(
            str(user_id), str(content_id), assigned_promise_id=promise_uuid or str(promise_id)
        )
        # Session creation is best-effort: never let it break the assignment.
        if promise_uuid:
            self._ensure_watch_session(str(user_id), str(content_id), promise_uuid)
        return uc_id

    # Verb shown in the auto-created session title, keyed by content_type.
    _SESSION_VERB_BY_TYPE = {
        "video": "Watch",
        "youtube": "Watch",
        "pdf": "Read",
        "article": "Read",
        "blog": "Read",
        "web": "Read",
        "audio": "Listen",
        "podcast": "Listen",
    }

    def _ensure_watch_session(self, user_id: str, content_id: str, promise_uuid: str) -> None:
        """Create a single watch/read session for this content on the promise."""
        try:
            from repositories.plan_sessions_repo import PlanSessionsRepository

            repo = PlanSessionsRepository()
            if repo.find_for_content(promise_uuid, user_id, content_id):
                return  # already has a session for this content

            content = self.get_content_by_id(content_id) or {}
            content_type = (content.get("content_type") or "").lower()
            verb = self._SESSION_VERB_BY_TYPE.get(content_type, "Review")
            title = (content.get("title") or content_type or "content").strip()
            session_title = f"{verb}: {title}"[:200]

            duration_min = None
            duration_seconds = content.get("duration_seconds") or content.get("estimated_read_seconds")
            if duration_seconds:
                try:
                    duration_min = max(1, round(float(duration_seconds) / 60.0))
                except (TypeError, ValueError):
                    duration_min = None

            repo.create(
                promise_uuid,
                user_id,
                {
                    "title": session_title,
                    "planned_duration_min": duration_min,
                    "content_id": content_id,
                },
            )
        except Exception as e:
            logger.debug("Could not create watch/read session for content %s: %s", content_id, e)

    def get_user_content(self, user_id: str, content_id: str) -> Optional[Dict[str, Any]]:
        """Return single user_content row (with content) or None."""
        with get_db_session() as session:
            row = session.execute(
                text("""
                    SELECT uc.id, uc.user_id, uc.content_id, uc.status, uc.added_at, uc.last_interaction_at,
                           uc.completed_at, uc.last_position, uc.position_unit, uc.progress_ratio,
                           uc.total_consumed_seconds, uc.notes, uc.rating,
                           uc.assigned_promise_id, uc.assigned_at
                    FROM user_content uc
                    WHERE uc.user_id = :user_id AND uc.content_id = :content_id
                """),
                {"user_id": user_id, "content_id": content_id},
            ).mappings().fetchone()
        return dict(row) if row else None

    def get_user_contents(
        self,
        user_id: str,
        status: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = 20,
        q: Optional[str] = None,
        content_type: Optional[str] = None,
        language: Optional[str] = None,
        sort: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return joined content + user_content + rollup rows for the library."""
        params: Dict[str, Any] = {"user_id": user_id, "limit": max(1, min(int(limit or 20), 101))}
        conditions = []
        if status and status != "all":
            conditions.append("COALESCE(uc.status, 'saved') = :status")
            params["status"] = status
        else:
            # The main Library excludes archived items. They remain available
            # through the explicit Archived filter, with all learning data.
            conditions.append("COALESCE(uc.status, 'saved') != 'archived'")
        if content_type and content_type != "all":
            if content_type == "pdf":
                conditions.append(
                    "(LOWER(c.content_type) = 'pdf' OR LOWER(c.provider) = 'telegram_pdf' OR LOWER(COALESCE(c.metadata_json->>'mime_type', '')) = 'application/pdf')"
                )
            else:
                conditions.append("c.content_type = :content_type")
                params["content_type"] = content_type
        if language and language != "all":
            if language == "unknown":
                conditions.append("NULLIF(TRIM(c.language), '') IS NULL")
            else:
                conditions.append("LOWER(SPLIT_PART(c.language, '-', 1)) = :language")
                params["language"] = language.lower()
        if q and q.strip():
            params["q"] = f"%{q.strip()}%"
            conditions.append(
                """
                (
                    c.title ILIKE :q
                    OR c.description ILIKE :q
                    OR c.author_channel ILIKE :q
                    OR c.provider ILIKE :q
                    OR c.original_url ILIKE :q
                    OR c.canonical_url ILIKE :q
                )
                """
            )
        offset = 0
        if cursor and cursor.startswith("offset:"):
            try:
                offset = max(0, int(cursor.split(":", 1)[1]))
            except (TypeError, ValueError):
                offset = 0
        elif cursor:
            conditions.append(
                """
                (
                    uc.last_interaction_at IS NOT NULL AND uc.last_interaction_at::timestamptz < :cursor
                    OR uc.last_interaction_at IS NULL AND COALESCE(uc.added_at::timestamptz, shares.shared_at) < :cursor
                )
                """
            )
            params["cursor"] = cursor
        params["offset"] = offset

        sort_key = sort or "recent"
        order_by = {
            "added": "COALESCE(uc.added_at::timestamptz, shares.shared_at) DESC",
            "title": "LOWER(COALESCE(c.title, '')) ASC, COALESCE(uc.added_at::timestamptz, shares.shared_at) DESC",
            "progress": "uc.progress_ratio DESC NULLS LAST, uc.last_interaction_at::timestamptz DESC NULLS LAST, COALESCE(uc.added_at::timestamptz, shares.shared_at) DESC",
            # Never-opened content has a null last_interaction_at, and NULLS LAST
            # buried it below everything ever touched — so a link saved a minute
            # ago sorted beneath an article read last year. Falling back to
            # added_at makes "recent" mean recently added *or* read, which is
            # what the word means to someone who just saved something.
            "recent": "COALESCE(uc.last_interaction_at::timestamptz, uc.added_at::timestamptz, shares.shared_at) DESC, COALESCE(uc.added_at::timestamptz, shares.shared_at) DESC",
        }.get(sort_key, "COALESCE(uc.last_interaction_at::timestamptz, uc.added_at::timestamptz, shares.shared_at) DESC")

        with get_db_session() as session:
            rows = session.execute(
                text(f"""
                    SELECT c.id AS content_id, c.canonical_url, c.original_url, c.provider, c.content_type,
                           c.title, c.description, c.author_channel, c.language, c.published_at,
                           c.duration_seconds, c.estimated_read_seconds, c.thumbnail_url, c.metadata_json,
                           c.owner_user_id, c.visibility, c.club_id,
                           uc.id AS user_content_id, COALESCE(uc.status, 'saved') AS status,
                           COALESCE(uc.added_at::timestamptz, shares.shared_at) AS added_at, uc.last_interaction_at,
                           uc.completed_at, uc.last_position, uc.position_unit, uc.progress_ratio,
                           uc.total_consumed_seconds, uc.notes, uc.rating,
                           uc.assigned_promise_id, uc.assigned_at,
                           r.bucket_count, r.buckets, shares.club_ids, shares.club_names,
                           thumbnail_asset.id AS thumbnail_asset_id,
                           CASE WHEN transcript.cue_count > 0 THEN TRUE ELSE FALSE END AS has_subtitles
                    FROM (
                        SELECT uc.content_id FROM user_content uc WHERE uc.user_id = :user_id
                        UNION
                        SELECT s.content_id FROM content_club_shares s
                        JOIN clubs cl ON cl.club_id = s.club_id AND cl.status = 'active'
                        JOIN club_members m ON m.club_id = s.club_id AND m.user_id = :user_id AND m.status = 'active'
                        WHERE s.status = 'sent'
                    ) accessible
                    JOIN content c ON c.id = accessible.content_id
                    LEFT JOIN user_content uc ON uc.content_id = c.id AND uc.user_id = :user_id
                    LEFT JOIN LATERAL (
                        SELECT ARRAY_AGG(s.club_id::text ORDER BY cl.name) AS club_ids,
                               ARRAY_AGG(cl.name ORDER BY cl.name) AS club_names,
                               MAX(s.created_at) AS shared_at
                        FROM content_club_shares s
                        JOIN clubs cl ON cl.club_id = s.club_id AND cl.status = 'active'
                        JOIN club_members m ON m.club_id = s.club_id AND m.user_id = :user_id AND m.status = 'active'
                        WHERE s.content_id = c.id AND s.status = 'sent'
                    ) shares ON TRUE
                    LEFT JOIN user_content_rollup r ON r.user_id = :user_id AND r.content_id = c.id
                    LEFT JOIN video_transcript transcript ON transcript.video_id = COALESCE(
                        NULLIF(c.metadata_json->>'video_id', ''),
                        CASE
                            WHEN c.canonical_url LIKE '%youtu.be/%' THEN split_part(split_part(c.canonical_url, 'youtu.be/', 2), '?', 1)
                            WHEN c.canonical_url LIKE '%/shorts/%' THEN split_part(split_part(c.canonical_url, '/shorts/', 2), '?', 1)
                            WHEN c.canonical_url LIKE '%/embed/%' THEN split_part(split_part(c.canonical_url, '/embed/', 2), '?', 1)
                            WHEN c.canonical_url LIKE '%v=%' THEN split_part(split_part(c.canonical_url, 'v=', 2), '&', 1)
                        END,
                        CASE
                            WHEN c.original_url LIKE '%youtu.be/%' THEN split_part(split_part(c.original_url, 'youtu.be/', 2), '?', 1)
                            WHEN c.original_url LIKE '%/shorts/%' THEN split_part(split_part(c.original_url, '/shorts/', 2), '?', 1)
                            WHEN c.original_url LIKE '%/embed/%' THEN split_part(split_part(c.original_url, '/embed/', 2), '?', 1)
                            WHEN c.original_url LIKE '%v=%' THEN split_part(split_part(c.original_url, 'v=', 2), '&', 1)
                        END
                    )
                    LEFT JOIN LATERAL (
                        SELECT a.id
                        FROM content_asset a
                        WHERE a.content_id = c.id AND a.asset_type = 'pdf_thumbnail'
                        ORDER BY a.created_at DESC
                        LIMIT 1
                    ) thumbnail_asset ON TRUE
                    WHERE {" AND ".join(conditions)}
                    ORDER BY {order_by}, c.id
                    LIMIT :limit
                    OFFSET :offset
                """),
                params,
            ).mappings().fetchall()
        return [dict(r) for r in rows]

    def get_user_content_facets(self, user_id: str, q: Optional[str] = None, status: Optional[str] = None) -> Dict[str, Dict[str, int]]:
        """Return lightweight facet counts for the user's library."""
        params: Dict[str, Any] = {"user_id": user_id}
        where = []
        if q and q.strip():
            params["q"] = f"%{q.strip()}%"
            where.append(
                """
                (
                    c.title ILIKE :q
                    OR c.description ILIKE :q
                    OR c.author_channel ILIKE :q
                    OR c.provider ILIKE :q
                    OR c.original_url ILIKE :q
                    OR c.canonical_url ILIKE :q
                )
                """
            )
        with get_db_session() as session:
            rows = session.execute(
                text(f"""
                    SELECT COALESCE(uc.status, 'saved') AS status, c.content_type, c.provider, c.metadata_json, c.language
                    FROM (
                        SELECT uc.content_id FROM user_content uc WHERE uc.user_id = :user_id
                        UNION
                        SELECT s.content_id FROM content_club_shares s
                        JOIN clubs cl ON cl.club_id = s.club_id AND cl.status = 'active'
                        JOIN club_members m ON m.club_id = s.club_id AND m.user_id = :user_id AND m.status = 'active'
                        WHERE s.status = 'sent'
                    ) accessible
                    JOIN content c ON c.id = accessible.content_id
                    LEFT JOIN user_content uc ON uc.content_id = c.id AND uc.user_id = :user_id
                    {"WHERE " + " AND ".join(where) if where else ""}
                """),
                params,
            ).mappings().fetchall()

        status_counts: Dict[str, int] = {}
        type_counts: Dict[str, int] = {}
        language_counts: Dict[str, int] = {}
        for row in rows:
            status_value = str(row.get("status") or "saved")
            status_counts[status_value] = status_counts.get(status_value, 0) + 1
            # Status counts include Archived, but type counts describe the
            # selected shelf rather than leaking archived items into All.
            if status and status != "all":
                if status_value != status:
                    continue
            elif status_value == "archived":
                continue
            metadata = row.get("metadata_json")
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except Exception:
                    metadata = {}
            mime = str((metadata or {}).get("mime_type") or "").lower() if isinstance(metadata, dict) else ""
            provider = str(row.get("provider") or "").lower()
            type_value = "pdf" if provider == "telegram_pdf" or mime == "application/pdf" else str(row.get("content_type") or "other")
            type_counts[type_value] = type_counts.get(type_value, 0) + 1
            language_value = str(row.get("language") or "").strip().lower().split("-", 1)[0] or "unknown"
            language_counts[language_value] = language_counts.get(language_value, 0) + 1
        return {"status": status_counts, "content_type": type_counts, "language": language_counts}

    def update_user_content_progress(
        self,
        user_id: str,
        content_id: str,
        last_position: Optional[float] = None,
        position_unit: Optional[str] = None,
        progress_ratio: Optional[float] = None,
        status: Optional[str] = None,
        total_consumed_seconds: Optional[float] = None,
        completed_at: Optional[str] = None,
    ) -> None:
        """Update user_content progress fields."""
        now = _now()
        with get_db_session() as session:
            session.execute(
                text("""
                    UPDATE user_content
                    SET last_interaction_at = :now,
                        last_position = COALESCE(:last_position, last_position),
                        position_unit = COALESCE(:position_unit, position_unit),
                        progress_ratio = COALESCE(:progress_ratio, progress_ratio),
                        status = CASE WHEN status = 'archived' THEN status ELSE COALESCE(:status, status) END,
                        total_consumed_seconds = COALESCE(:total_consumed_seconds, total_consumed_seconds),
                        completed_at = COALESCE(:completed_at, completed_at)
                    WHERE user_id = :user_id AND content_id = :content_id
                """),
                {
                    "user_id": user_id,
                    "content_id": content_id,
                    "now": now,
                    "last_position": last_position,
                    "position_unit": position_unit,
                    "progress_ratio": progress_ratio,
                    "status": status,
                    "total_consumed_seconds": total_consumed_seconds,
                    "completed_at": completed_at,
                },
            )

    def update_user_content_meta(
        self,
        user_id: str,
        content_id: str,
        status: Optional[str] = None,
        notes: Optional[str] = None,
        rating: Optional[int] = None,
    ) -> None:
        """Update user_content status, notes, rating."""
        with get_db_session() as session:
            session.execute(
                text("""
                    UPDATE user_content
                    SET status = COALESCE(:status, status),
                        notes = COALESCE(:notes, notes),
                        rating = COALESCE(:rating, rating)
                    WHERE user_id = :user_id AND content_id = :content_id
                """),
                {"user_id": user_id, "content_id": content_id, "status": status, "notes": notes, "rating": rating},
            )

    def insert_consumption_event(
        self,
        user_id: str,
        content_id: str,
        start_pos: float,
        end_pos: float,
        unit: str,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
        client: Optional[str] = None,
        device_id: Optional[str] = None,
    ) -> str:
        """Insert content_consumption_event; returns event id."""
        event_id = str(uuid.uuid4())
        now = _now()
        with get_db_session() as session:
            session.execute(
                text("""
                    INSERT INTO content_consumption_event (
                        id, user_id, content_id, event_type, start_position, end_position,
                        position_unit, started_at, ended_at, client, device_id, created_at
                    ) VALUES (
                        :id, :user_id, :content_id, 'consume', :start_position, :end_position,
                        :position_unit, :started_at, :ended_at, :client, :device_id, :created_at
                    )
                """),
                {
                    "id": event_id,
                    "user_id": user_id,
                    "content_id": content_id,
                    "start_position": start_pos,
                    "end_position": end_pos,
                    "position_unit": unit,
                    "started_at": started_at,
                    "ended_at": ended_at,
                    "client": client,
                    "device_id": device_id,
                    "created_at": now,
                },
            )
        return event_id

    def get_or_create_rollup(self, user_id: str, content_id: str, bucket_count: int = 120) -> Dict[str, Any]:
        """Get or create user_content_rollup; buckets is list of ints."""
        now = _now()
        empty_buckets = json.dumps([0] * bucket_count)
        with get_db_session() as session:
            session.execute(
                text("""
                    INSERT INTO user_content_rollup (user_id, content_id, bucket_count, buckets, updated_at)
                    VALUES (:user_id, :content_id, :bucket_count, CAST(:buckets AS jsonb), :updated_at)
                    ON CONFLICT (user_id, content_id) DO NOTHING
                """),
                {"user_id": user_id, "content_id": content_id, "bucket_count": bucket_count, "buckets": empty_buckets, "updated_at": now},
            )
            row = session.execute(
                text("SELECT user_id, content_id, bucket_count, buckets, updated_at FROM user_content_rollup WHERE user_id = :user_id AND content_id = :content_id"),
                {"user_id": user_id, "content_id": content_id},
            ).mappings().fetchone()
        if not row:
            return {"user_id": user_id, "content_id": content_id, "bucket_count": bucket_count, "buckets": [0] * bucket_count, "updated_at": now}
        buckets = row["buckets"] if isinstance(row["buckets"], list) else json.loads(row["buckets"]) if isinstance(row["buckets"], str) else []
        return {"user_id": str(row["user_id"]), "content_id": str(row["content_id"]), "bucket_count": int(row["bucket_count"]), "buckets": buckets, "updated_at": str(row["updated_at"])}

    def update_rollup_buckets(self, user_id: str, content_id: str, buckets: List[int], updated_at: str) -> None:
        """Update rollup buckets (list of ints)."""
        buckets_json = json.dumps(buckets)
        with get_db_session() as session:
            session.execute(
                text("""
                    UPDATE user_content_rollup SET buckets = CAST(:buckets AS jsonb), updated_at = :updated_at
                    WHERE user_id = :user_id AND content_id = :content_id
                """),
                {"user_id": user_id, "content_id": content_id, "buckets": buckets_json, "updated_at": updated_at},
            )

    def get_heatmap(self, user_id: str, content_id: str) -> Optional[Dict[str, Any]]:
        """Return bucket_count and buckets for content heatmap."""
        with get_db_session() as session:
            row = session.execute(
                text("SELECT bucket_count, buckets FROM user_content_rollup WHERE user_id = :user_id AND content_id = :content_id"),
                {"user_id": user_id, "content_id": content_id},
            ).mappings().fetchone()
        if not row:
            return None
        buckets = row["buckets"] if isinstance(row["buckets"], list) else json.loads(row["buckets"]) if isinstance(row["buckets"], str) else []
        return {"bucket_count": int(row["bucket_count"]), "buckets": buckets}

    def add_content_asset(
        self,
        content_id: str,
        asset_type: str,
        storage_uri: str,
        size_bytes: Optional[int] = None,
        checksum: Optional[str] = None,
    ) -> str:
        """Insert content_asset row and return asset id."""
        asset_id = str(uuid.uuid4())
        now = _now()
        with get_db_session() as session:
            session.execute(
                text(
                    """
                    INSERT INTO content_asset (id, content_id, asset_type, storage_uri, size_bytes, checksum, created_at)
                    VALUES (:id, :content_id, :asset_type, :storage_uri, :size_bytes, :checksum, :created_at)
                    """
                ),
                {
                    "id": asset_id,
                    "content_id": str(content_id),
                    "asset_type": str(asset_type),
                    "storage_uri": str(storage_uri),
                    "size_bytes": size_bytes,
                    "checksum": checksum,
                    "created_at": now,
                },
            )
        return asset_id

    def get_content_asset(self, content_id: str, asset_id: str) -> Optional[Dict[str, Any]]:
        """Return a single content_asset by id and content_id."""
        with get_db_session() as session:
            row = session.execute(
                text(
                    """
                    SELECT id, content_id, asset_type, storage_uri, size_bytes, checksum, created_at
                    FROM content_asset
                    WHERE id = :asset_id AND content_id = :content_id
                    LIMIT 1
                    """
                ),
                {"asset_id": str(asset_id), "content_id": str(content_id)},
            ).mappings().fetchone()
        return dict(row) if row else None

    def get_latest_content_asset(self, content_id: str, asset_type: str) -> Optional[Dict[str, Any]]:
        """Return latest content_asset for a given content and asset_type."""
        with get_db_session() as session:
            row = session.execute(
                text(
                    """
                    SELECT id, content_id, asset_type, storage_uri, size_bytes, checksum, created_at
                    FROM content_asset
                    WHERE content_id = :content_id AND asset_type = :asset_type
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"content_id": str(content_id), "asset_type": str(asset_type)},
            ).mappings().fetchone()
        return dict(row) if row else None

    def list_content_assets(self, content_id: str, asset_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """List content_asset rows for a content item."""
        with get_db_session() as session:
            if asset_type:
                rows = session.execute(
                    text(
                        """
                        SELECT id, content_id, asset_type, storage_uri, size_bytes, checksum, created_at
                        FROM content_asset
                        WHERE content_id = :content_id AND asset_type = :asset_type
                        ORDER BY created_at DESC
                        """
                    ),
                    {"content_id": str(content_id), "asset_type": str(asset_type)},
                ).mappings().fetchall()
            else:
                rows = session.execute(
                    text(
                        """
                        SELECT id, content_id, asset_type, storage_uri, size_bytes, checksum, created_at
                        FROM content_asset
                        WHERE content_id = :content_id
                        ORDER BY created_at DESC
                        """
                    ),
                    {"content_id": str(content_id)},
                ).mappings().fetchall()
        return [dict(r) for r in rows]

    def create_highlight(
        self,
        user_id: str,
        content_id: str,
        asset_id: str,
        page_index: int,
        rects: List[Dict[str, Any]],
        selected_text: Optional[str] = None,
        note: Optional[str] = None,
        color: Optional[str] = None,
        copied_from_highlight_id: Optional[str] = None,
        migration_status: Optional[str] = None,
    ) -> str:
        """Insert content highlight and return id."""
        highlight_id = str(uuid.uuid4())
        now = _now()
        with get_db_session() as session:
            session.execute(
                text(
                    """
                    INSERT INTO content_highlight (
                        id, user_id, content_id, asset_id, page_index, rects_json, selected_text,
                        note, color, created_at, updated_at, copied_from_highlight_id, migration_status
                    ) VALUES (
                        :id, :user_id, :content_id, :asset_id, :page_index, CAST(:rects_json AS jsonb), :selected_text,
                        :note, :color, :created_at, :updated_at, :copied_from_highlight_id, :migration_status
                    )
                    """
                ),
                {
                    "id": highlight_id,
                    "user_id": str(user_id),
                    "content_id": str(content_id),
                    "asset_id": str(asset_id),
                    "page_index": int(page_index),
                    "rects_json": json.dumps(rects or []),
                    "selected_text": selected_text,
                    "note": note,
                    "color": color,
                    "created_at": now,
                    "updated_at": now,
                    "copied_from_highlight_id": copied_from_highlight_id,
                    "migration_status": migration_status,
                },
            )
        return highlight_id

    def list_visible_highlights(
        self,
        viewer_user_id: str,
        content_id: str,
        asset_id: str,
        teacher_user_id: Optional[str] = None,
        as_user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Highlights the viewer is allowed to see on a (possibly shared) content item.

        On private content `teacher_user_id` is None and this behaves exactly
        like `list_highlights` — own highlights only. On club-shared content:
          - a member always sees their own highlights plus the teacher's
            (so a teacher can pre-highlight a passage before class);
          - the teacher additionally sees any one student's highlights on
            request (`as_user_id`), never several students blended together,
            so one card never gets crowded with a whole class's marks.
        Never lets a non-teacher view another student's highlights.
        """
        viewer = str(viewer_user_id)
        teacher = str(teacher_user_id) if teacher_user_id else None
        target = str(as_user_id) if as_user_id else None

        if target and target != viewer:
            if teacher is None or viewer != teacher:
                raise PermissionError("Only the club owner may view another member's highlights")
            visible_ids = [target]
        elif teacher:
            visible_ids = sorted({viewer, teacher})
        else:
            visible_ids = [viewer]

        with get_db_session() as session:
            rows = session.execute(
                text(
                    """
                    SELECT h.id, h.user_id, h.content_id, h.asset_id, h.page_index, h.rects_json,
                           h.selected_text, h.note, h.color, h.created_at, h.updated_at, h.club_visible,
                           h.copied_from_highlight_id, h.migration_status,
                           COALESCE(u.first_name, u.username, 'User') AS author_name
                    FROM content_highlight h
                    LEFT JOIN users u ON u.user_id = h.user_id
                    WHERE h.content_id = :content_id AND h.asset_id = :asset_id
                      AND h.user_id = ANY(:user_ids)
                    ORDER BY h.page_index ASC, h.created_at ASC
                    """
                ),
                {"content_id": str(content_id), "asset_id": str(asset_id), "user_ids": visible_ids},
            ).mappings().fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            rects = item.get("rects_json")
            item["rects_json"] = rects if isinstance(rects, list) else json.loads(rects) if isinstance(rects, str) else []
            item["is_mine"] = str(item["user_id"]) == viewer
            item["is_teacher_author"] = teacher is not None and str(item["user_id"]) == teacher
            out.append(item)
        return out

    def list_co_readers(self, content_id: str, member_user_ids: List[str]) -> List[Dict[str, Any]]:
        """Per-member progress, time spent, and highlight count for a shared content item.

        Used by the teacher's roster view. `member_user_ids` is the caller's
        already-verified club roster — this method does no membership checks
        of its own.
        """
        ids = [str(uid) for uid in member_user_ids]
        if not ids:
            return []
        with get_db_session() as session:
            rows = session.execute(
                text(
                    """
                    SELECT
                        u.user_id,
                        COALESCE(users.first_name, users.username, 'User') AS name,
                        COALESCE(uc.progress_ratio, 0) AS progress_ratio,
                        COALESCE(uc.total_consumed_seconds, 0) AS total_consumed_seconds,
                        uc.last_interaction_at,
                        COALESCE(hc.highlight_count, 0) AS highlight_count
                    FROM unnest(:user_ids) AS u(user_id)
                    LEFT JOIN users ON users.user_id = u.user_id
                    LEFT JOIN user_content uc ON uc.user_id = u.user_id AND uc.content_id = :content_id
                    LEFT JOIN (
                        SELECT user_id, COUNT(*) AS highlight_count
                        FROM content_highlight
                        WHERE content_id = :content_id
                        GROUP BY user_id
                    ) hc ON hc.user_id = u.user_id
                    ORDER BY name ASC
                    """
                ),
                {"content_id": str(content_id), "user_ids": ids},
            ).mappings().fetchall()
        return [dict(row) for row in rows]

    def list_highlights(self, user_id: str, content_id: str, asset_id: str) -> List[Dict[str, Any]]:
        """Return highlights for one user/content/version."""
        with get_db_session() as session:
            rows = session.execute(
                text(
                    """
                    SELECT id, user_id, content_id, asset_id, page_index, rects_json, selected_text,
                           note, color, created_at, updated_at, club_visible, copied_from_highlight_id, migration_status
                    FROM content_highlight
                    WHERE user_id = :user_id AND content_id = :content_id AND asset_id = :asset_id
                    ORDER BY page_index ASC, created_at ASC
                    """
                ),
                {"user_id": str(user_id), "content_id": str(content_id), "asset_id": str(asset_id)},
            ).mappings().fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            rects = item.get("rects_json")
            item["rects_json"] = rects if isinstance(rects, list) else json.loads(rects) if isinstance(rects, str) else []
            out.append(item)
        return out

    def get_highlight(self, user_id: str, content_id: str, highlight_id: str) -> Optional[Dict[str, Any]]:
        """Return a highlight owned by user for content."""
        with get_db_session() as session:
            row = session.execute(
                text(
                    """
                    SELECT id, user_id, content_id, asset_id, page_index, rects_json, selected_text,
                           note, color, created_at, updated_at, club_visible, copied_from_highlight_id, migration_status
                    FROM content_highlight
                    WHERE user_id = :user_id AND content_id = :content_id AND id = :highlight_id
                    LIMIT 1
                    """
                ),
                {"user_id": str(user_id), "content_id": str(content_id), "highlight_id": str(highlight_id)},
            ).mappings().fetchone()
        if not row:
            return None
        item = dict(row)
        rects = item.get("rects_json")
        item["rects_json"] = rects if isinstance(rects, list) else json.loads(rects) if isinstance(rects, str) else []
        return item

    def update_highlight(
        self,
        user_id: str,
        content_id: str,
        highlight_id: str,
        rects: Optional[List[Dict[str, Any]]] = None,
        selected_text: Optional[str] = None,
        note: Optional[str] = None,
        color: Optional[str] = None,
        club_visible: Optional[bool] = None,
    ) -> bool:
        """Update mutable highlight fields; returns True if row updated."""
        now = _now()
        with get_db_session() as session:
            result = session.execute(
                text(
                    """
                    UPDATE content_highlight
                    SET rects_json = COALESCE(CAST(:rects_json AS jsonb), rects_json),
                        selected_text = COALESCE(:selected_text, selected_text),
                        note = COALESCE(:note, note),
                        color = COALESCE(:color, color),
                        club_visible = COALESCE(:club_visible, club_visible),
                        updated_at = :updated_at
                    WHERE user_id = :user_id AND content_id = :content_id AND id = :highlight_id
                    """
                ),
                {
                    "user_id": str(user_id),
                    "content_id": str(content_id),
                    "highlight_id": str(highlight_id),
                    "rects_json": json.dumps(rects) if rects is not None else None,
                    "selected_text": selected_text,
                    "note": note,
                    "color": color,
                    "club_visible": club_visible,
                    "updated_at": now,
                },
            )
            return bool(result.rowcount and result.rowcount > 0)

    def delete_highlight(self, user_id: str, content_id: str, highlight_id: str) -> bool:
        """Delete user-owned highlight; returns True if row deleted."""
        with get_db_session() as session:
            result = session.execute(
                text(
                    """
                    DELETE FROM content_highlight
                    WHERE user_id = :user_id AND content_id = :content_id AND id = :highlight_id
                    """
                ),
                {"user_id": str(user_id), "content_id": str(content_id), "highlight_id": str(highlight_id)},
            )
            return bool(result.rowcount and result.rowcount > 0)

    def copy_highlights_to_asset(
        self,
        user_id: str,
        content_id: str,
        from_asset_id: str,
        to_asset_id: str,
        max_page_index: Optional[int] = None,
    ) -> Dict[str, int]:
        """
        Copy highlights from one asset to another with same anchors.
        If max_page_index is provided, only pages <= max_page_index are copied.
        """
        now = _now()
        copied = 0
        skipped = 0
        with get_db_session() as session:
            rows = session.execute(
                text(
                    """
                    SELECT id, page_index, rects_json, selected_text, note, color
                    FROM content_highlight
                    WHERE user_id = :user_id AND content_id = :content_id AND asset_id = :asset_id
                    ORDER BY created_at ASC
                    """
                ),
                {"user_id": str(user_id), "content_id": str(content_id), "asset_id": str(from_asset_id)},
            ).mappings().fetchall()

            for row in rows:
                page_index = int(row["page_index"])
                if max_page_index is not None and page_index > int(max_page_index):
                    skipped += 1
                    continue
                rects = row["rects_json"] if isinstance(row["rects_json"], list) else []
                session.execute(
                    text(
                        """
                        INSERT INTO content_highlight (
                            id, user_id, content_id, asset_id, page_index, rects_json, selected_text,
                            note, color, created_at, updated_at, copied_from_highlight_id, migration_status
                        ) VALUES (
                            :id, :user_id, :content_id, :asset_id, :page_index, CAST(:rects_json AS jsonb), :selected_text,
                            :note, :color, :created_at, :updated_at, :copied_from_highlight_id, :migration_status
                        )
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "user_id": str(user_id),
                        "content_id": str(content_id),
                        "asset_id": str(to_asset_id),
                        "page_index": page_index,
                        "rects_json": json.dumps(rects),
                        "selected_text": row.get("selected_text"),
                        "note": row.get("note"),
                        "color": row.get("color"),
                        "created_at": now,
                        "updated_at": now,
                        "copied_from_highlight_id": str(row["id"]),
                        "migration_status": "copied",
                    },
                )
                copied += 1
        return {"copied": copied, "skipped": skipped}
