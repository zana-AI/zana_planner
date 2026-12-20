import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from telegram import Update
from telegram.error import BadRequest

from services.club_media_archive import archive_club_media, is_reply_only_group


@pytest.mark.parametrize(
    ("kind", "attachment", "extension"),
    [
        ("photo", [
            {"file_id": "small", "file_unique_id": "1", "width": 10, "height": 10},
            {"file_id": "original", "file_unique_id": "2", "width": 100, "height": 100},
        ], ".jpg"),
        ("voice", {"file_id": "original", "file_unique_id": "2", "duration": 3}, ".ogg"),
        ("document", {
            "file_id": "original", "file_unique_id": "2", "file_name": "schedule.pdf",
        }, ".pdf"),
        ("document", {
            "file_id": "original", "file_unique_id": "2", "file_name": "schedule.json",
        }, ".json"),
    ],
)
def test_group_media_retains_caption_and_file_across_a_failed_download(tmp_path, kind, attachment, extension):
    update = Update.de_json(
        {
            "update_id": 60,
            "message": {
                "message_id": 40,
                "date": 1760000000,
                "chat": {"id": -20, "type": "group"},
                "caption": "برنامه آزمون",
                kind: attachment,
            },
        },
        bot=None,
    )
    telegram_file = AsyncMock()

    async def download(custom_path):
        custom_path.write_bytes(b"media")

    telegram_file.download_to_drive.side_effect = download
    bot = AsyncMock()
    bot.get_file.side_effect = [BadRequest("File temporarily unavailable"), telegram_file]
    club_id = str(uuid4())
    directory = tmp_path / "_club_media" / club_id

    asyncio.run(archive_club_media(tmp_path, club_id, update, bot))
    metadata = json.loads((directory / "-20_40_60.metadata.json").read_text(encoding="utf-8"))
    assert metadata["caption"] == "برنامه آزمون"
    assert metadata["file_id"] == "original"
    assert metadata["kind"] == kind
    assert metadata["local_file"].endswith(extension)
    assert not (directory / metadata["local_file"]).exists()

    asyncio.run(archive_club_media(tmp_path, club_id, update, bot))
    asyncio.run(archive_club_media(tmp_path, club_id, update, bot))
    assert (directory / metadata["local_file"]).read_bytes() == b"media"
    assert bot.get_file.await_count == 2
    assert len(list(directory.iterdir())) == 2


def test_reply_only_mode_is_scoped_to_configured_chats(monkeypatch):
    monkeypatch.setenv("CLUB_REPLY_ONLY_CHAT_IDS", "-20, -40")
    assert is_reply_only_group(-20)
    assert is_reply_only_group("-40")
    assert not is_reply_only_group(-2)
    assert not is_reply_only_group(None)
