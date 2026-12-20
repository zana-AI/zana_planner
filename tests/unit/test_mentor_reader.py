from contextlib import contextmanager
import hashlib
import json
import os
import secrets

import pytest
from fastapi.testclient import TestClient

import mentor_reader as mr


@pytest.fixture()
def client(tmp_path, monkeypatch):
    @contextmanager
    def db():
        yield None

    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("READER_DIGEST", hashlib.sha256(secret.encode()).hexdigest())
    monkeypatch.setattr(mr, "ROOT", tmp_path)
    monkeypatch.setattr(mr, "get_db_session", db)
    monkeypatch.setattr(mr, "scope", lambda _: {"chat_id": "-42", "hidden_messages": [30]})
    # The deployed service runs on Linux. Windows CI can still exercise normal files.
    for flag in ("O_NOFOLLOW", "O_NONBLOCK"):
        if not hasattr(os, flag):
            monkeypatch.setattr(os, flag, 0, raising=False)
    return TestClient(mr.app, headers={"Authorization": "Bearer " + secret})


def archive(folder, number, **kwargs):
    stem = f"-42_{number}_10"
    obj = dict(chat_id=-42, message_id=number, date="2026-12-19T15:00:00+03:30",
               kind="document", mime_type="application/pdf", local_file=stem+".pdf",
               file_size=3, sender_username="private", file_id="private", caption="practice")
    obj.update(kwargs)
    (folder / (stem+".metadata.json")).write_text(json.dumps(obj), encoding="utf-8")
    (folder / (stem+".pdf")).write_bytes(b"pdf")


def test_no_auth_or_wrong_scope(client, monkeypatch):
    url = mr.PREFIX + "/media"
    assert TestClient(mr.app).get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer " + "x"*43}).status_code == 401
    assert client.get(url, headers={"Origin": "https://example.org"}).status_code == 400
    assert client.get(url+"?chat_id=1").status_code == 400
    assert client.get(url, headers={"X-After": "invalid"}).status_code == 400
    assert client.get(url+"/missing").status_code == 404
    assert client.get("/docs").status_code == 404
    for method in ("post", "put", "patch", "delete"):
        assert client.request(method, url).status_code == 405
    monkeypatch.delenv("READER_DIGEST")
    assert client.get(url).status_code == 401


def test_only_scoped_intact_media(client, tmp_path):
    archive(tmp_path, 10)
    archive(tmp_path, 11, chat_id=-1)
    archive(tmp_path, 12, local_file="../secret")
    archive(tmp_path, 13, file_size=5)
    archive(tmp_path, 14, local_file="-42_10_10.pdf")
    archive(tmp_path, 30)
    url = mr.PREFIX + "/media"
    res = client.get(url)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert "private" not in res.text and "local_file" not in res.text
    records = {r["message_id"]: r for r in res.json()["items"]}
    assert set(records) == {10, 13}
    assert client.get(url+"/"+records[10]["media_id"]).content == b"pdf"
    assert client.get(url+"/"+records[13]["media_id"]).status_code == 404
    cursor = res.json()["cursor"]
    assert client.get(url, headers={"X-After": cursor}).json()["items"] == []


@pytest.mark.parametrize("value", ["example123", "۰۹۱۲۳۴۵۶۷۸۹", "password test",
                                    "رمز عبور", "user@example.com", "https://example.com"])
def test_redaction(value):
    assert mr.clean(value) == "[redacted]"
    assert mr.clean("حسابان ۲ ساعت") == "حسابان ۲ ساعت"
