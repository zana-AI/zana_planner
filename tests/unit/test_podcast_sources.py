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
    assert podcast_sources.describe_podcast(FEED_URL)["title"] == "First episode"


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
