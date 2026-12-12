"""Private disk archive for attachments received in linked Telegram clubs."""

import asyncio
import json
import mimetypes
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from telegram.error import TelegramError

from utils.logger import get_logger

logger = get_logger(__name__)


def is_reply_only_group(chat_id: int | str | None) -> bool:
    """Disable unsolicited club messages for the configured Telegram chat IDs."""
    configured = os.getenv("CLUB_REPLY_ONLY_CHAT_IDS", "")
    return str(chat_id) in {value.strip() for value in configured.split(",") if value.strip()}


async def archive_club_media(root_dir, club_id: str, update, bot) -> None:
    """Keep the original file and metadata, using Telegram's file ID for recovery."""
    message = update.effective_message
    for kind in ("photo", "voice", "video", "video_note", "audio", "animation", "document", "sticker"):
        attachment = getattr(message, kind, None)
        if attachment:
            break
    else:
        return
    if kind == "photo":
        attachment = attachment[-1]

    file_name = getattr(attachment, "file_name", None)
    mime_type = "image/jpeg" if kind == "photo" else getattr(attachment, "mime_type", None)
    extension = Path(file_name).suffix if file_name else ""
    if not re.fullmatch(r"\.[a-zA-Z0-9]{1,10}", extension):
        extension = {
            "photo": ".jpg", "voice": ".ogg", "video_note": ".mp4",
        }.get(kind) or mimetypes.guess_extension(mime_type or "application/octet-stream") or ".media"

    directory = Path(root_dir) / "_club_media" / str(UUID(club_id))
    prefix = f"{message.chat_id}_{message.message_id}_{update.update_id}"
    manifest = directory / f"{prefix}.metadata.json"
    payload = directory / f"{prefix}{extension}"
    sender = message.from_user
    details = {
        "chat_id": message.chat_id,
        "message_id": message.message_id,
        "date": message.date.isoformat(),
        "edit_date": message.edit_date.isoformat() if message.edit_date else None,
        "sender_id": sender.id if sender else None,
        "sender_name": sender.full_name if sender else None,
        "sender_username": sender.username if sender else None,
        "reply_to_message_id": message.reply_to_message.message_id if message.reply_to_message else None,
        "media_group_id": message.media_group_id,
        "caption": message.caption,
        "kind": kind,
        "file_id": attachment.file_id,
        "file_name": file_name,
        "mime_type": mime_type,
        "file_size": attachment.file_size,
        "local_file": payload.name,
    }

    def write_manifest():
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as temp:
            temp_path = Path(temp.name)
            try:
                json.dump(details, temp, ensure_ascii=False)
                temp.close()
                temp_path.replace(manifest)
            finally:
                temp_path.unlink(missing_ok=True)

    await asyncio.to_thread(write_manifest)
    if payload.is_file():
        return
    with NamedTemporaryFile(dir=directory, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        telegram_file = await bot.get_file(attachment.file_id)
        await telegram_file.download_to_drive(custom_path=temp_path)
        temp_path.replace(payload)
    except TelegramError as error:
        logger.warning(
            "Could not download club media (chat %s, message %s, %s)",
            message.chat_id, message.message_id, type(error).__name__,
        )
    finally:
        temp_path.unlink(missing_ok=True)
