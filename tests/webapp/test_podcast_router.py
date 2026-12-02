from unittest.mock import Mock

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from services import podcast_sources
from webapp.dependencies import get_current_user
from webapp.routers import content


async def test_podcast_playback_endpoints_require_access_and_keep_resume_separate(monkeypatch):
    repo = Mock()
    repo.get_content_by_id.return_value = {
        "id": "episode",
        "provider": "podcast",
        "original_url": "https://feeds.example.org/show",
        "metadata_json": {
            "audio_url": "https://publisher.example.org/episode.mp3",
            "transcript_url": "https://publisher.example.org/episode.vtt",
        },
    }
    repo.get_user_content.return_value = {"last_position": 41, "position_unit": "seconds"}
    repo.can_access_content.return_value = False
    fetch = Mock(return_value=[{"start": 2, "end": 3, "text": "Bonjour."}])
    monkeypatch.setattr(podcast_sources, "podcast_transcript", fetch)
    monkeypatch.setattr(content, "get_content_repo", lambda: repo)
    app = FastAPI()
    app.include_router(content.router)
    app.dependency_overrides[get_current_user] = lambda: 7

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        path = "/api/content/episode/podcast"
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path + "/transcript")).status_code == 404
        assert (await client.patch(path + "/position", json={"seconds": 85})).status_code == 404
        fetch.assert_not_called()
        repo.update_user_content_progress.assert_not_called()

        repo.can_access_content.return_value = True
        result = await client.get(path)
        assert result.json()["last_position"] == 41
        assert (await client.get(path + "/transcript")).json()["cues"][0]["text"] == "Bonjour."
        assert (await client.patch(path + "/position", json={"seconds": 85})).status_code == 200
        repo.update_user_content_progress.assert_called_once_with("7", "episode", last_position=85, position_unit="seconds")
