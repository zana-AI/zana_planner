from datetime import datetime

from sqlalchemy import text

from db.postgres_db import get_db_session, utc_now_iso, dt_from_utc_iso, dt_to_utc_iso
from models.models import UserSettings
from services.name_variant_service import guess_name_variants


class SettingsRepository:
    """PostgreSQL-backed settings repository."""

    def __init__(self) -> None:
        pass

    def get_settings(self, user_id: int) -> UserSettings:
        user = str(user_id)
        with get_db_session() as session:
            # Use .mappings() so rows are dict-like (row["timezone"]) even for text() queries.
            row = session.execute(
                text("""
                    SELECT timezone, nightly_hh, nightly_mm, language, voice_mode, 
                           first_name, username, last_seen_utc
                    FROM users
                    WHERE user_id = :user_id
                    LIMIT 1;
                """),
                {"user_id": user},
            ).mappings().fetchone()

        if not row:
            return UserSettings(user_id=user)

        return UserSettings(
            user_id=user,
            timezone=str(row["timezone"] or "DEFAULT"),
            nightly_hh=int(row["nightly_hh"] or 22),
            nightly_mm=int(row["nightly_mm"] or 0),
            language=str(row["language"] or "en"),
            voice_mode=row["voice_mode"],
            first_name=row["first_name"],
            username=row["username"],
            last_seen=dt_from_utc_iso(row["last_seen_utc"]) if row["last_seen_utc"] else None,
        )

    def get_reminder_activity(self, user_id: int) -> tuple[str | None, datetime | None]:
        """Include reading and viewing activity from the standalone players."""
        with get_db_session() as session:
            row = session.execute(text("""
                SELECT u.timezone, GREATEST(
                    CAST(u.last_seen_utc AS timestamptz),
                    (SELECT MAX(CAST(uc.last_interaction_at AS timestamptz))
                     FROM user_content uc WHERE uc.user_id = u.user_id)
                ) AS last_activity
                FROM users u WHERE u.user_id = :user_id
            """), {"user_id": str(user_id)}).mappings().one_or_none()
        return (row["timezone"], row["last_activity"]) if row else (None, None)

    def mark_chat_not_found(self, user_id: int) -> None:
        """Mark this user's chat as unreachable by setting timezone to 'DISABLED'.

        The scheduler skips users with this sentinel on startup, and it is
        overwritten back to a real timezone the next time save_settings is called
        (e.g. when the user interacts with the bot again).
        """
        user = str(user_id)
        now = utc_now_iso()
        with get_db_session() as session:
            session.execute(
                text("""
                    UPDATE users
                    SET timezone = 'DISABLED', updated_at_utc = :updated_at_utc
                    WHERE user_id = :user_id;
                """),
                {"user_id": user, "updated_at_utc": now},
            )

    def save_settings(self, settings: UserSettings) -> None:
        user = str(settings.user_id)
        now = utc_now_iso()
        non_latin_name = None
        latin_name = None

        try:
            with get_db_session() as session:
                existing_user = session.execute(
                    text("SELECT 1 FROM users WHERE user_id = :user_id LIMIT 1;"),
                    {"user_id": user},
                ).scalar()
            if not existing_user:
                variants = guess_name_variants(
                    first_name=settings.first_name,
                    username=settings.username,
                )
                non_latin_name = variants.non_latin_name
                latin_name = variants.latin_name
        except Exception:
            non_latin_name = None
            latin_name = None

        with get_db_session() as session:
            session.execute(
                text("""
                    INSERT INTO users(
                        user_id, timezone, nightly_hh, nightly_mm, language, voice_mode,
                        first_name, username, non_latin_name, latin_name, last_seen_utc,
                        created_at_utc, updated_at_utc
                    ) VALUES (
                        :user_id, :timezone, :nightly_hh, :nightly_mm, :language, :voice_mode,
                        :first_name, :username, :non_latin_name, :latin_name, :last_seen_utc,
                        :created_at_utc, :updated_at_utc
                    )
                    ON CONFLICT (user_id) DO UPDATE SET
                        timezone = EXCLUDED.timezone,
                        nightly_hh = EXCLUDED.nightly_hh,
                        nightly_mm = EXCLUDED.nightly_mm,
                        language = EXCLUDED.language,
                        voice_mode = EXCLUDED.voice_mode,
                        first_name = EXCLUDED.first_name,
                        username = EXCLUDED.username,
                        last_seen_utc = EXCLUDED.last_seen_utc,
                        updated_at_utc = EXCLUDED.updated_at_utc;
                """),
                {
                    "user_id": user,
                    "timezone": settings.timezone or "DEFAULT",
                    "nightly_hh": int(settings.nightly_hh or 22),
                    "nightly_mm": int(settings.nightly_mm or 0),
                    "language": settings.language or "en",
                    "voice_mode": settings.voice_mode,
                    "first_name": settings.first_name,
                    "username": settings.username,
                    "non_latin_name": non_latin_name,
                    "latin_name": latin_name,
                    "last_seen_utc": dt_to_utc_iso(settings.last_seen) if settings.last_seen else None,
                    "created_at_utc": now,
                    "updated_at_utc": now,
                },
            )
