"""Resolve public podcast episodes and read publisher-supplied timed captions."""

import hashlib
import html
import json
import re
import socket
from functools import lru_cache
from ipaddress import ip_address
from time import monotonic
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit

import certifi
import urllib3
from bs4 import BeautifulSoup
from lxml import etree

from utils.url_utils import canonicalize_url

_AUDIO_SUFFIXES = (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac", ".oga")
_PODCAST_HOSTS = {
    "podcasts.apple.com": "Apple Podcasts",
    "open.spotify.com": "Spotify",
    "spotify.link": "Spotify",
    "castbox.fm": "Castbox",
    "anchor.fm": "Spotify for Creators",
}
_ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
_TRANSCRIPT_TAGS = {
    f"{{{scheme}://podcastindex.org/namespace/1.0}}transcript"
    for scheme in ("http", "https")
}
_SPOTIFY_PATH = re.compile(r"/(?:intl-[a-zA-Z-]+/)?(episode|show)/([a-zA-Z0-9]{22})/?")
_TRANSCRIPT_LINK_LABEL = re.compile(r"\b(?:transcript(?:s|ion|ions)?|transcripci[oó]n|transcriç[aã]o|trascrizione|transkript)\b", re.I)


def podcast_link_kind(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        return None
    host = (parsed.hostname or "").removeprefix("www.")
    path = parsed.path.lower().rstrip("/")
    if path.endswith(_AUDIO_SUFFIXES):
        return "audio"
    if (
        path.endswith((".rss", ".xml"))
        or path.rsplit("/", 1)[-1] in ("feed", "rss")
        or host.startswith(("feed.", "feeds.", "rss."))
        or re.fullmatch(r"episode=[0-9a-f]{24}", parsed.fragment)
    ):
        return "feed"
    if host == "open.spotify.com" and not _SPOTIFY_PATH.fullmatch(parsed.path):
        return None
    return "platform" if host in _PODCAST_HOSTS else None


def public_https_url(value: str, base: str = "") -> str:
    """Resolve relative URLs and reject credentials, internal hosts and custom ports."""
    url = urljoin(base, value.strip()) if value.strip() else ""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return ""
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https" or parsed.username is not None
        or port not in (None, 443) or "." not in host or host.endswith((".localhost", ".local"))
    ):
        return ""
    try:
        address = ip_address(host)
    except ValueError:
        return parsed._replace(fragment="").geturl()
    return parsed._replace(fragment="").geturl() if address.is_global and not address.is_multicast else ""


def _read_public_url(url: str, max_bytes: int) -> tuple[str, bytes]:
    deadline = monotonic() + 10
    for _ in range(5):
        url = public_https_url(url)
        if not url:
            raise ValueError("A public HTTPS URL is required")
        parsed = urlsplit(url)
        host = parsed.hostname.encode("idna").decode("ascii")
        addresses = [ip_address(item[4][0]) for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
        if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
            raise ValueError("A public host is required")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Podcast source timed out")
        # Connect to the checked address while retaining the source hostname for TLS.
        address = min(addresses, key=lambda ip: ip.version)
        with urllib3.HTTPSConnectionPool(
            str(address), port=443, server_hostname=host, assert_hostname=host,
            cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
            timeout=urllib3.Timeout(total=remaining, connect=min(remaining, 4), read=min(remaining, 4)),
        ) as pool:
            target = parsed.path or "/"
            if parsed.query:
                target += f"?{parsed.query}"
            response = pool.urlopen(
                "GET", target, headers={"Host": host, "User-Agent": "XaanaLearningBot/1.0",
                                        "Accept-Encoding": "identity"},
                redirect=False, retries=False, preload_content=False,
            )
            with response:
                location = response.get_redirect_location()
                if location:
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ValueError("Podcast source is unavailable")
                payload = bytearray()
                for chunk in response.stream(65536, decode_content=False):
                    payload.extend(chunk)
                    if len(payload) > max_bytes or monotonic() >= deadline:
                        raise ValueError("Podcast source exceeds the fetch limit")
                return url, bytes(payload)
    raise ValueError("Too many redirects for podcast source")


def _apple_feed(url: str) -> tuple[str, str | None]:
    parsed = urlsplit(url)
    show = re.search(r"/id(\d+)/?$", parsed.path)
    episode = parse_qs(parsed.query).get("i", [None])[0]
    if not show:
        return "", None
    country = parsed.path.split("/")[1]
    params = {"id": show[1], "country": country if re.fullmatch(r"[a-z]{2}", country) else "us"}
    if episode:
        params.update(entity="podcastEpisode", limit="200")
    _, payload = _read_public_url(f"https://itunes.apple.com/lookup?{urlencode(params)}", 4_000_000)
    results = json.loads(payload).get("results") or []
    match = next(
        (row for row in results if str(row.get("trackId")) == (episode or show[1])),
        {},
    )
    guid = match.get("episodeGuid")
    return (match.get("feedUrl") or "", guid) if guid or not episode else ("", None)


def spotify_embed_url(url: str) -> str:
    parsed = urlsplit(public_https_url(url))
    match = _SPOTIFY_PATH.fullmatch(parsed.path) if parsed.hostname == "open.spotify.com" else None
    return f"https://open.spotify.com/embed/{match[1]}/{match[2]}" if match else ""


@lru_cache(maxsize=128)
def _spotify_oembed(episode_url: str) -> tuple[str, str]:
    query = urlencode({"url": episode_url})
    _, payload = _read_public_url(f"https://open.spotify.com/oembed?{query}", 131_072)
    entry = json.loads(payload)
    return str(entry.get("title") or "")[:200], public_https_url(entry.get("thumbnail_url") or "")


def spotify_episode_info(embed_url: str) -> tuple[str, str]:
    try:
        return _spotify_oembed(embed_url.replace("/embed/", "/", 1))
    except Exception:
        return "", ""


def _duration(value: str | None) -> int | None:
    parts = (value or "").strip().split(":")
    if not 1 <= len(parts) <= 3 or any(not re.fullmatch(r"[0-9]{1,6}", part) for part in parts):
        return None
    return sum(int(part) * 60 ** i for i, part in enumerate(reversed(parts))) or None


def _text(value: str | None) -> str:
    return BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True)


def _transcript_page(item: etree._Element, notes: BeautifulSoup, feed_url: str) -> str:
    for node in item:
        if node.tag in _TRANSCRIPT_TAGS:
            url = public_https_url(node.get("url", ""), feed_url)
            if url:
                return url
    for link in notes.find_all("a", href=True):
        if _TRANSCRIPT_LINK_LABEL.search(link.get_text(" ", strip=True)):
            url = public_https_url(link["href"], feed_url)
            if url:
                return url
    return ""


def caption_language(*values: object) -> str | None:
    for value in values:
        if not isinstance(value, str):
            continue
        tag = value.strip().replace("_", "-")
        if (
            len(tag) <= 35
            and re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", tag)
            and tag.lower().split("-", 1)[0] not in {"und", "mul", "zxx"}
        ):
            return tag
    return None


def _read_episode(feed_url: str, episode_guid: str | None, episode_key: str | None) -> dict:
    feed_url, payload = _read_public_url(feed_url, 8_000_000)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    channel = etree.fromstring(payload, parser).find("channel")
    if channel is None:
        raise ValueError("Expected a podcast RSS feed")
    language = (channel.findtext("language") or "").strip() or None
    show_title = _text(channel.findtext("title"))
    for item in channel.findall("item"):
        enclosure = item.find("enclosure")
        if enclosure is None:
            continue
        audio_url = public_https_url(enclosure.get("url", ""), feed_url)
        media_type = enclosure.get("type", "").lower()
        if not audio_url or not (
            media_type.startswith("audio/") or urlsplit(audio_url).path.lower().endswith(_AUDIO_SUFFIXES)
        ):
            continue
        guid = (item.findtext("guid") or audio_url).strip()
        key = hashlib.sha256(guid.encode()).hexdigest()[:24]
        if (episode_guid and guid != episode_guid) or (episode_key and key != episode_key):
            continue
        subtitle_tracks = (
            (public_https_url(node.get("url", ""), feed_url), caption_language(node.get("language")))
            for node in item if node.tag in _TRANSCRIPT_TAGS and (
                node.get("type", "").partition(";")[0].strip().lower() in ("text/vtt", "application/x-subrip", "application/srt")
                or urlsplit(node.get("url", "")).path.lower().endswith((".vtt", ".srt"))
            )
        )
        transcript_url, transcript_language = next((track for track in subtitle_tracks if track[0]), (None, None))
        seconds = _duration(item.findtext(f"{_ITUNES_NS}duration"))
        notes = BeautifulSoup(item.findtext("description") or "", "html.parser")
        for image in (item.find(f"{_ITUNES_NS}image"), channel.find(f"{_ITUNES_NS}image")):
            artwork = public_https_url(image.get("href", ""), feed_url) if image is not None else ""
            if artwork:
                break
        return {
            "title": _text(item.findtext("title"))[:200] or show_title[:200] or "Podcast",
            "description": notes.get_text(" ", strip=True)[:2000],
            "duration": seconds / 3600 if seconds else None,
            "canonical_url": f"{canonicalize_url(feed_url)}#episode={key}",
            "thumbnail_url": artwork,
            "metadata": {
                "channel": show_title[:200], "language": language, "audio_url": audio_url,
                "transcript_url": transcript_url, "transcript_language": transcript_language,
                "transcript_page_url": _transcript_page(item, notes, feed_url) if not transcript_url else "",
                "episode_url": public_https_url(item.findtext("link") or "", feed_url),
            },
        }
    raise ValueError("This episode has no supported public audio enclosure")


def describe_podcast(url: str) -> dict:
    kind = podcast_link_kind(url)
    if kind == "audio":
        audio_url = public_https_url(url)
        if not audio_url:
            raise ValueError("A public audio URL is required")
        title = unquote(urlsplit(audio_url).path.rsplit("/", 1)[-1])
        return {"title": title[:200], "metadata": {"audio_url": audio_url}}
    if kind == "feed":
        episode_key = parse_qs(urlsplit(url).fragment).get("episode", [None])[0]
        return _read_episode(url, None, episode_key)
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if host == "podcasts.apple.com":
        feed_url, guid = _apple_feed(url)
        if feed_url:
            return _read_episode(feed_url, guid, None)
    if embed_url := spotify_embed_url(url):
        title, artwork = spotify_episode_info(embed_url)
        return {"title": title or "Spotify", "thumbnail_url": artwork, "metadata": {"channel": "Spotify"}}
    return {"title": _PODCAST_HOSTS.get(host, "Podcast"), "metadata": {}}


@lru_cache(maxsize=128)
def _saved_feed_metadata(feed_url: str, refresh_window: int) -> dict:
    return describe_podcast(feed_url)["metadata"]


def saved_podcast_transcript_metadata(item: dict) -> dict:
    """Check the exact RSS episode for saved audio that has no timed track yet."""
    metadata = item.get("metadata_json") or {}
    feed_url = item.get("canonical_url") or ""
    if (
        metadata.get("transcript_url") or not metadata.get("audio_url")
        or not re.fullmatch(r"episode=[0-9a-f]{24}", urlsplit(feed_url).fragment)
    ):
        return metadata
    try:
        refreshed = _saved_feed_metadata(feed_url, int(monotonic() // 900))
    except Exception:
        return metadata
    # A changed audio enclosure must not inherit timestamps from the new media.
    if refreshed.get("audio_url") == metadata.get("audio_url"):
        return metadata | refreshed
    return metadata | {"transcript_page_url": refreshed.get("transcript_page_url") or metadata.get("transcript_page_url")}


def podcast_transcript(url: str) -> list:
    from services.learning_pipeline.ingestors.common import parse_vtt_to_segments

    _, payload = _read_public_url(url, 2_000_000)
    return [
        {"start": cue.start_ms / 1000, "end": cue.end_ms / 1000, "text": html.unescape(cue.text)}
        for cue in parse_vtt_to_segments(payload.decode("utf-8-sig"))
        if cue.start_ms is not None and cue.end_ms is not None and cue.end_ms > cue.start_ms
    ]
