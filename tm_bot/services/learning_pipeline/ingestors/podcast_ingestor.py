"""Use the saved episode and its publisher transcript for learning analysis."""

from services.learning_pipeline.constants import MAX_ARTICLE_CHARS, MAX_AUDIO_DURATION_SECONDS
from services.learning_pipeline.types import IngestedContent, SegmentRecord
from services.podcast_sources import describe_podcast, podcast_transcript
from utils.logger import get_logger

logger = get_logger(__name__)


class PodcastIngestor:
    def ingest(self, url: str, content_metadata: dict | None = None) -> IngestedContent:
        content = content_metadata or {}
        playback = content.get("metadata_json") or {}
        description = content.get("description") or ""
        duration = content.get("duration_seconds")
        if not playback.get("audio_url"):
            resolved = describe_podcast(url)
            playback = resolved.get("metadata") or {}
            description = resolved.get("description") or description
            duration = duration or (resolved.get("duration") or 0) * 3600

        cues = []
        if playback.get("transcript_url"):
            try:
                cues = podcast_transcript(playback["transcript_url"])
            except Exception as exc:
                logger.info("Podcast caption fetch failed: %s", type(exc).__name__)
        segments = [
            SegmentRecord(
                text=cue["text"], start_ms=round(cue["start"] * 1000), end_ms=round(cue["end"] * 1000),
                section_path="publisher_transcript",
            )
            for cue in cues
        ]
        audio_url = playback.get("audio_url")
        return IngestedContent(
            source_type="podcast",
            language=content.get("language") or playback.get("language"),
            text=description[:MAX_ARTICLE_CHARS],
            segments=segments,
            assets=[],
            audio_url=audio_url,
            needs_transcription=bool(audio_url and not segments and (not duration or duration <= MAX_AUDIO_DURATION_SECONDS)),
            metadata={"duration_seconds": duration},
        )
