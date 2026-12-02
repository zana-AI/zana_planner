import json

import pytest

from services import podcast_sources
from services.content_service import ContentService

FEED_URL = "https://feeds.example.org/show"
APPLE_URL = "https://podcasts.apple.com/us/podcast/show/id12?i=34"
RSS = b"""<rss xmlns:podcast="https://podcastindex.org/namespace/1.0"
    xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
    <title>Example Podcast</title><language>fr</language>
    <item><title>First episode</title><guid>newer</guid>
        <description><![CDATA[<a href="/first-transcript">Lire la transcription</a>]]></description>
        <enclosure url="https://media.example.org/first.mp3" type="audio/mpeg"/></item>
    <item><title>Selected episode</title><guid>target</guid>
        <itunes:duration>42:17</itunes:duration>
        <enclosure url="https://media.example.org/selected" type="audio/mpeg"/>
        <podcast:transcript type="application/x-subrip" url="/selected.srt" language="fr-CA"/>
    </item></channel></rss>"""


def test_apple_uses_exact_episode_and_share_link_round_trips(monkeypatch):
    def fetch(url, _max_bytes):
        if url.startswith("https://itunes.apple.com/"):
            return url, json.dumps({"results": [
                {"trackId": 12, "feedUrl": FEED_URL},
                {"trackId": 34, "episodeGuid": "target", "feedUrl": FEED_URL},
            ]}).encode()
        return FEED_URL, RSS

    monkeypatch.setattr(podcast_sources, "_read_public_url", fetch)
    item = podcast_sources.describe_podcast(APPLE_URL)
    assert item["title"] == "Selected episode"
    assert item["metadata"]["audio_url"] == "https://media.example.org/selected"
    assert item["metadata"]["transcript_url"] == "https://feeds.example.org/selected.srt"
    assert item["metadata"]["transcript_language"] == "fr-CA"
    assert item["duration"] * 3600 == pytest.approx(2537)
    assert ContentService().detect_urls(item["canonical_url"]) == [item["canonical_url"]]
    assert podcast_sources.describe_podcast(item["canonical_url"]) == item
    first = podcast_sources.describe_podcast(FEED_URL)
    assert first["title"] == "First episode"
    assert first["metadata"]["transcript_page_url"] == "https://feeds.example.org/first-transcript"
    assert first["metadata"]["transcript_url"] is None

    archived = {"canonical_url": item["canonical_url"], "metadata_json": {"audio_url": item["metadata"]["audio_url"]}}
    assert podcast_sources.saved_podcast_transcript_metadata(archived)["transcript_url"] == item["metadata"]["transcript_url"]
    archived["metadata_json"]["audio_url"] = "https://media.example.org/previous.mp3"
    assert not podcast_sources.saved_podcast_transcript_metadata(archived).get("transcript_url")


def test_missing_apple_episode_never_plays_a_different_one(monkeypatch):
    monkeypatch.setattr(podcast_sources, "_read_public_url", lambda url, _max_bytes: (
        url, json.dumps({"results": [{"trackId": 12, "feedUrl": FEED_URL}]}).encode(),
    ))
    item = podcast_sources.describe_podcast(APPLE_URL)
    assert not item["metadata"].get("audio_url")


def test_timed_transcript_supports_srt_and_rejects_malformed_timing(monkeypatch):
    payload = b"1\n00:00:02,100 --> 00:00:04,250\nBonjour &amp; bienvenue.\n\n2\ninvalid --> invalid\nIgnored\n"
    monkeypatch.setattr(podcast_sources, "_read_public_url", lambda url, _max_bytes: (url, payload))
    assert podcast_sources.podcast_transcript(FEED_URL) == [
        {"start": 2.1, "end": 4.25, "text": "Bonjour & bienvenue."},
    ]


def test_spotify_share_uses_the_official_embed_and_only_metadata(monkeypatch):
    share = "https://open.spotify.com/intl-fr/episode/6nzQFB4fga55ME8mc93IfS?si=shared"
    embed = "https://open.spotify.com/embed/episode/6nzQFB4fga55ME8mc93IfS"
    assert podcast_sources.spotify_embed_url(share) == embed
    assert not podcast_sources.spotify_embed_url(share.replace("open.spotify.com", "example.org"))

    def fetch(url, _max_bytes):
        assert url.startswith("https://open.spotify.com/oembed?")
        return url, b'{"title": "Episode title", "html": "<iframe src=\\"https://other.example.org\\"></iframe>"}'

    monkeypatch.setattr(podcast_sources, "_read_public_url", fetch)
    item = podcast_sources.describe_podcast(share)
    assert item["title"] == "Episode title"
    assert not item["metadata"].get("audio_url")
