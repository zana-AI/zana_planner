import asyncio
import types
from pathlib import Path

import httpx
from fastapi import FastAPI

from webapp.dependencies import get_current_user
from webapp.routers import content as content_router


class FakeRepo:
    def __init__(self):
        self.highlights = []
        self.saved = []
        self._seq = 0

    def add_user_content(self, user_id, content_id):
        self.saved.append((user_id, content_id))
        return "saved-row"

    def get_user_content(self, user_id, content_id):
        if str(content_id) != "content-1":
            return None
        return {
            "user_id": str(user_id),
            "content_id": str(content_id),
            "notes": "Only my private note",
            "last_position": 0.25,
            "progress_ratio": 0.25,
            "assigned_promise_id": None,
        }

    def get_content_by_id(self, content_id):
        if str(content_id) != "content-1":
            return None
        return {
            "id": "content-1",
            "title": "Sample PDF",
            "estimated_read_seconds": 1200,
            "duration_seconds": None,
        }

    def get_heatmap(self, user_id, content_id):
        return {"bucket_count": 4, "buckets": [1, 0, 0, 0]}

    def get_latest_content_asset(self, content_id, asset_type):
        if str(content_id) != "content-1" or asset_type != "pdf_source":
            return None
        return {"id": "asset-1", "content_id": "content-1", "storage_uri": "s3://bucket/k1"}

    def get_content_asset(self, content_id, asset_id):
        if str(content_id) == "content-1" and str(asset_id) == "asset-1":
            return {"id": "asset-1", "content_id": "content-1", "storage_uri": "s3://bucket/k1"}
        return None

    def list_highlights(self, user_id, content_id, asset_id):
        return [
            h for h in self.highlights
            if h["user_id"] == str(user_id) and h["content_id"] == str(content_id) and h["asset_id"] == str(asset_id)
        ]

    def list_visible_highlights(self, viewer_user_id, content_id, asset_id,
                                teacher_user_id=None, as_user_id=None):
        if as_user_id and str(as_user_id) != str(viewer_user_id):
            raise PermissionError("Only the club owner may view another member's highlights")
        return [{**item, "is_mine": True} for item in
                self.list_highlights(viewer_user_id, content_id, asset_id)]

    def create_highlight(self, user_id, content_id, asset_id, page_index, rects, selected_text=None, note=None, color=None, copied_from_highlight_id=None, migration_status=None):
        self._seq += 1
        hid = f"h-{self._seq}"
        item = {
            "id": hid,
            "user_id": str(user_id),
            "content_id": str(content_id),
            "asset_id": str(asset_id),
            "page_index": int(page_index),
            "rects_json": rects or [],
            "selected_text": selected_text,
            "note": note,
            "color": color,
            "created_at": "2026-05-04T00:00:00Z",
            "updated_at": "2026-05-04T00:00:00Z",
            "copied_from_highlight_id": copied_from_highlight_id,
            "migration_status": migration_status,
            "club_visible": True,
        }
        self.highlights.append(item)
        return hid

    def get_highlight(self, user_id, content_id, highlight_id):
        for item in self.highlights:
            if item["id"] == str(highlight_id) and item["user_id"] == str(user_id) and item["content_id"] == str(content_id):
                return item
        return None

    def update_highlight(self, user_id, content_id, highlight_id, rects=None, selected_text=None,
                         note=None, color=None, club_visible=None):
        for item in self.highlights:
            if item["id"] == str(highlight_id) and item["user_id"] == str(user_id) and item["content_id"] == str(content_id):
                if rects is not None:
                    item["rects_json"] = rects
                if selected_text is not None:
                    item["selected_text"] = selected_text
                if note is not None:
                    item["note"] = note
                if color is not None:
                    item["color"] = color
                if club_visible is not None:
                    item["club_visible"] = club_visible
                return True
        return False

    def delete_highlight(self, user_id, content_id, highlight_id):
        before = len(self.highlights)
        self.highlights = [
            h for h in self.highlights
            if not (h["id"] == str(highlight_id) and h["user_id"] == str(user_id) and h["content_id"] == str(content_id))
        ]
        return len(self.highlights) < before


class FakeStorage:
    def build_signed_get_url(self, storage_uri: str):
        assert storage_uri == "s3://bucket/k1"
        return "https://signed.example/pdf", "2026-05-04T12:00:00Z"

    def build_local_file_url(self, content_id: str, asset_id: str):
        return f"/api/content/{content_id}/pdf/file?asset_id={asset_id}"


class LocalRepo(FakeRepo):
    def __init__(self, local_uri: str):
        super().__init__()
        self.local_uri = local_uri

    def get_latest_content_asset(self, content_id, asset_type):
        if str(content_id) != "content-1" or asset_type != "pdf_source":
            return None
        return {"id": "asset-1", "content_id": "content-1", "storage_uri": self.local_uri}

    def get_content_asset(self, content_id, asset_id):
        if str(content_id) == "content-1" and str(asset_id) == "asset-1":
            return {"id": "asset-1", "content_id": "content-1", "storage_uri": self.local_uri}
        return None


class LocalStorage:
    def __init__(self, file_path: Path):
        self.file_path = file_path
        self.presign_ttl = 600

    def build_local_file_url(self, content_id: str, asset_id: str):
        return f"/api/content/{content_id}/pdf/file?asset_id={asset_id}"

    def resolve_local_storage_uri(self, storage_uri: str):
        assert storage_uri.startswith("local://")
        return self.file_path


class _ASGITestClient:
    def __init__(self, app, base_url: str = "http://testserver"):
        self._app = app
        self._base_url = base_url

    def _request(self, method: str, url: str, **kwargs):
        async def _run():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self._app),
                base_url=self._base_url,
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(_run())

    def get(self, url: str, **kwargs):
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self._request("POST", url, **kwargs)

    def patch(self, url: str, **kwargs):
        return self._request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs):
        return self._request("DELETE", url, **kwargs)


def TestClient(app, base_url: str = "http://testserver"):
    return _ASGITestClient(app, base_url)


def _build_app(monkeypatch):
    app = FastAPI()
    app.include_router(content_router.router)
    app.dependency_overrides[get_current_user] = lambda: 7
    fake_repo = FakeRepo()
    monkeypatch.setattr(content_router, "get_content_repo", lambda: fake_repo)
    monkeypatch.setattr(content_router, "get_object_storage_service", lambda: FakeStorage())
    return app, fake_repo


def _build_local_app(monkeypatch, file_path: Path):
    app = FastAPI()
    app.include_router(content_router.router)
    app.dependency_overrides[get_current_user] = lambda: 7
    fake_repo = LocalRepo(local_uri="local://pdf/7/content-1/v1.pdf")
    monkeypatch.setattr(content_router, "get_content_repo", lambda: fake_repo)
    monkeypatch.setattr(content_router, "get_object_storage_service", lambda: LocalStorage(file_path))
    return app, fake_repo


def test_get_pdf_open_returns_signed_url(monkeypatch):
    app, _ = _build_app(monkeypatch)
    client = TestClient(app)

    response = client.get("/api/content/content-1/pdf")
    assert response.status_code == 200
    body = response.json()
    assert body["content_id"] == "content-1"
    assert body["asset_id"] == "asset-1"
    assert body["pdf_url"] == "https://signed.example/pdf"
    assert body["progress_ratio"] == 0.25
    assert body["bucket_count"] == 4
    assert body["buckets"] == [1, 0, 0, 0]


def test_pdf_highlight_crud(monkeypatch):
    app, _ = _build_app(monkeypatch)
    client = TestClient(app)

    create = client.post(
        "/api/content/content-1/highlights",
        json={
            "asset_id": "asset-1",
            "page_index": 2,
            "rects": [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.1}],
            "selected_text": "hello",
            "note": "note",
            "color": "#ffee00",
        },
    )
    assert create.status_code == 200
    highlight_id = create.json()["highlight_id"]

    listed = client.get("/api/content/content-1/highlights?asset_id=asset-1")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    patched = client.patch(
        f"/api/content/content-1/highlights/{highlight_id}",
        json={"note": "updated note", "club_visible": False},
    )
    assert patched.status_code == 200
    assert patched.json()["updated"] is True
    assert client.get("/api/content/content-1/highlights?asset_id=asset-1").json()["items"][0]["club_visible"] is False

    deleted = client.delete(f"/api/content/content-1/highlights/{highlight_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_club_activity_requires_active_share_membership(monkeypatch):
    from repositories import content_share_repo

    app, _ = _build_app(monkeypatch)
    calls = []

    class FakeShareRepo:
        def is_active_member_of_share(self, content_id, club_id, user_id):
            calls.append((content_id, club_id, user_id))
            return club_id == "joined-club"

        def list_activity(self, content_id, club_id):
            return [{"user_id": "7", "name": "Reader", "progress_ratio": 0.5}]

        def list_video_progress(self, content_id, club_id, viewer_user_id):
            return {"duration_seconds": 60, "items": [{"user_id": "8", "name": "Peer", "segments": [[5, 12]]}]}

        def list_club_highlights(self, content_id, club_id, asset_id, viewer_user_id, as_user_id):
            return [{"id": "mark-1", "note": "shared", "is_mine": False}]

        def list_video_annotations(self, content_id, club_id, user_id):
            return [{"id": "note-1", "body": "shared", "is_mine": False}]

    monkeypatch.setattr(content_share_repo, "ContentShareRepository", FakeShareRepo)
    client = TestClient(app)

    assert client.get("/api/content/content-1/co-readers?club_id=other-club").status_code == 403
    assert client.get("/api/content/content-1/club-video-progress?club_id=other-club").status_code == 403
    assert client.post("/api/content/content-1/club-open?club_id=other-club").status_code == 403
    assert client.get("/api/content/content-1/highlights?asset_id=asset-1&club_id=other-club").status_code == 403
    assert client.get("/api/content/content-1/club-video-annotations?club_id=other-club").status_code == 403
    assert client.get("/api/content/content-1/pdf?club_id=other-club").status_code == 403

    assert client.get("/api/content/content-1/co-readers?club_id=joined-club").json()["items"][0]["progress_ratio"] == 0.5
    assert client.get("/api/content/content-1/club-video-progress?club_id=joined-club").json()["items"][0]["segments"] == [[5, 12]]
    assert client.post("/api/content/content-1/club-open?club_id=joined-club").json()["saved"] is True
    assert client.get("/api/content/content-1/highlights?asset_id=asset-1&club_id=joined-club").json()["items"][0]["note"] == "shared"
    annotations = client.get("/api/content/content-1/club-video-annotations?club_id=joined-club").json()
    assert annotations["items"][0]["body"] == "shared"
    assert annotations["personal_note"] == "Only my private note"
    assert client.get("/api/content/content-1/pdf?club_id=joined-club").json()["club_id"] == "joined-club"
    assert calls and all(call[2] == "7" for call in calls)


def test_club_video_words_require_membership_and_use_shared_video(monkeypatch):
    from repositories import content_share_repo
    from services import flashcard_service

    app, repo = _build_app(monkeypatch)
    repo.get_content_by_id = lambda content_id: {
        "id": content_id,
        "provider": "youtube",
        "canonical_url": "https://www.youtube.com/watch?v=noiAFsYZZiY",
        "metadata_json": {},
    }

    class FakeShareRepo:
        def is_active_member_of_share(self, content_id, club_id, user_id):
            return content_id == "content-1" and club_id == "joined-club" and user_id == "7"

    monkeypatch.setattr(content_share_repo, "ContentShareRepository", FakeShareRepo)
    calls = []

    def fake_words(content_id, club_id, video_id, viewer_user_id):
        calls.append((content_id, club_id, video_id, viewer_user_id))
        return [{"note_id": "peer-note", "user_id": "8", "creator_name": "Marzieh",
                 "front": "partir", "back": "leave", "is_mine": False}]

    monkeypatch.setattr(flashcard_service, "list_club_video_words", fake_words)
    client = TestClient(app)
    assert client.get("/api/content/content-1/club-video-words?club_id=other-club").status_code == 403
    assert calls == []
    response = client.get("/api/content/content-1/club-video-words?club_id=joined-club")
    assert response.status_code == 200
    assert response.json()["items"][0]["front"] == "partir"
    assert calls == [("content-1", "joined-club", "noiAFsYZZiY", "7")]


def test_local_pdf_open_and_file(monkeypatch, tmp_path):
    file_path = tmp_path / "sample.pdf"
    file_path.write_bytes(b"%PDF-1.7 local test")
    app, _ = _build_local_app(monkeypatch, file_path=file_path)
    client = TestClient(app)

    opened = client.get("/api/content/content-1/pdf")
    assert opened.status_code == 200
    body = opened.json()
    assert body["pdf_url"] == "/api/content/content-1/pdf/file?asset_id=asset-1"
    assert body["asset_id"] == "asset-1"

    file_resp = client.get("/api/content/content-1/pdf/file?asset_id=asset-1")
    assert file_resp.status_code == 200
    assert file_resp.content == b"%PDF-1.7 local test"
    assert file_resp.headers["content-type"].startswith("application/pdf")
    byte_range = client.get(body["pdf_url"], headers={"Range": "bytes=0-4"})
    assert byte_range.status_code == 206
    assert byte_range.content == b"%PDF-"
    assert byte_range.headers["content-range"] == "bytes 0-4/19"


def test_missing_pdf_file_is_reported_at_open(monkeypatch, tmp_path):
    app, _ = _build_local_app(monkeypatch, file_path=tmp_path / "missing.pdf")
    response = TestClient(app).get("/api/content/content-1/pdf")
    assert response.status_code == 404
    assert response.json()["detail"] == "PDF file missing on server"


def test_local_pdf_thumbnail_is_ownership_checked(monkeypatch, tmp_path):
    thumbnail_path = tmp_path / "thumbnail.jpg"
    thumbnail_path.write_bytes(b"\xff\xd8preview\xff\xd9")

    class ThumbnailRepo(FakeRepo):
        def get_latest_content_asset(self, content_id, asset_type):
            if str(content_id) == "content-1" and asset_type == "pdf_thumbnail":
                return {"id": "thumb-1", "content_id": "content-1", "storage_uri": "local://thumbnail/preview.jpg"}
            return None

    app = FastAPI()
    app.include_router(content_router.router)
    app.dependency_overrides[get_current_user] = lambda: 7
    monkeypatch.setattr(content_router, "get_content_repo", lambda: ThumbnailRepo())
    monkeypatch.setattr(content_router, "get_object_storage_service", lambda: LocalStorage(thumbnail_path))
    client = TestClient(app)

    preview = client.get("/api/content/content-1/thumbnail")
    missing = client.get("/api/content/not-mine/thumbnail")

    assert preview.status_code == 200
    assert preview.content == b"\xff\xd8preview\xff\xd9"
    assert preview.headers["content-type"].startswith("image/jpeg")
    assert missing.status_code == 404


def test_consume_event_logs_assigned_content_time_to_promise(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(content_router.router)
    app.dependency_overrides[get_current_user] = lambda: 7
    app.state.root_dir = str(tmp_path)

    class AssignedRepo(FakeRepo):
        def get_user_content(self, user_id, content_id):
            row = super().get_user_content(user_id, content_id)
            if row:
                row["assigned_promise_id"] = "T01"
            return row

    class FakeProgress:
        def record_consumption(self, **kwargs):
            return {"progress_ratio": 0.5, "status": "in_progress"}

    calls = {}

    class FakePlanner:
        def __init__(self, root_dir):
            assert root_dir == str(tmp_path)

        def get_promise(self, user_id, promise_id):
            return {"id": promise_id}

        def add_action(self, user_id, promise_id, time_spent, notes=None, action_datetime=None):
            calls["action"] = (user_id, promise_id, time_spent, notes)
            return "ok"

    monkeypatch.setattr(content_router, "get_content_repo", lambda: AssignedRepo())
    monkeypatch.setattr(content_router, "get_progress_service", lambda: FakeProgress())
    monkeypatch.setitem(
        __import__("sys").modules,
        "services.planner_api_adapter",
        types.SimpleNamespace(PlannerAPIAdapter=FakePlanner),
    )

    client = TestClient(app)
    response = client.post(
        "/api/consume-event",
        json={
            "content_id": "content-1",
            "start_position": 0.0,
            "end_position": 0.25,
            "position_unit": "ratio",
            "client": "web_pdf_reader_read",
        },
    )

    assert response.status_code == 200
    assert calls["action"][0] == 7
    assert calls["action"][1] == "T01"
    assert calls["action"][2] == 0.0833
    assert "Sample PDF" in calls["action"][3]
