from unittest.mock import Mock

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from services import podcast_sources
from services import flashcard_service
from webapp.dependencies import get_current_user
from webapp.routers import content, flashcards


async def test_podcast_playback_endpoints_require_access_and_keep_resume_separate(monkeypatch):
    repo = Mock()
    repo.get_content_by_id.return_value = {
        "id": "episode",
        "provider": "podcast",
        "language": "en",
        "title": "Selected episode",
        "original_url": "https://feeds.example.org/show",
        "metadata_json": {
            "audio_url": "https://publisher.example.org/episode.mp3",
            "transcript_url": "https://publisher.example.org/episode.vtt",
            "transcript_language": "fr-FR",
        },
    }
    repo.get_user_content.return_value = {"last_position": 41, "position_unit": "seconds"}
    repo.can_access_content.return_value = False
    fetch = Mock(return_value=[{"start": 2, "end": 3, "text": "Bonjour."}])
    monkeypatch.setattr(podcast_sources, "podcast_transcript", fetch)
    monkeypatch.setattr(content, "get_content_repo", lambda: repo)
    save_word = Mock(return_value={"note_id": "new-word"})
    monkeypatch.setattr(flashcard_service, "save_context_note", save_word)
    app = FastAPI()
    app.include_router(content.router)
    app.dependency_overrides[get_current_user] = lambda: 7

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        path = "/api/content/episode/podcast"
        word = {"word": "Bonjour", "context": "Bonjour.", "translation": "Hello", "seconds": 2.125, "target_language": "en"}
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path + "/transcript")).status_code == 404
        assert (await client.patch(path + "/position", json={"seconds": 85})).status_code == 404
        assert (await client.post(path + "/words", json=word)).status_code == 404
        save_word.assert_not_called()
        fetch.assert_not_called()
        repo.update_user_content_progress.assert_not_called()

        repo.can_access_content.return_value = True
        result = await client.get(path)
        assert result.json()["last_position"] == 41
        assert (await client.get(path + "/transcript")).json() == {"cues": fetch.return_value, "language": "fr-FR"}
        assert (await client.post(path + "/words", json=word)).json()["note_id"] == "new-word"
        assert save_word.call_args.args == ("7",)
        assert save_word.call_args.kwargs["deck_path"] == "French::Podcasts"
        assert save_word.call_args.kwargs["fields"]["back"] == "Hello"
        assert save_word.call_args.kwargs["references"] == [{
            "kind": "content", "content_id": "episode", "label": "Selected episode",
            "locator": {"media_type": "podcast", "start_ms": 2125},
        }]
        assert (await client.patch(path + "/position", json={"seconds": 85})).status_code == 200
        repo.update_user_content_progress.assert_called_once_with("7", "episode", last_position=85, position_unit="seconds")


async def test_word_lookup_accepts_a_podcast_source_language(monkeypatch):
    translate = Mock(return_value="apple")
    monkeypatch.setattr(flashcards, "translate_learning_term", translate)
    app = FastAPI()
    app.include_router(flashcards.router)
    app.dependency_overrides[get_current_user] = lambda: 7

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        result = await client.post("/api/flashcards/lookup", json={
            "word": "manzana", "context": "Una manzana roja.", "source_language": "es", "target_language": "en",
        })
        assert result.json()["translation"] == "apple"
        translate.assert_called_once_with("manzana", "Una manzana roja.", target_lang="en", source_lang="es")
