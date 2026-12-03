import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Archive, FileText, Headphones, MoreHorizontal, Play, UsersRound } from 'lucide-react';
import { apiClient } from '../api/client';
import { formatMediaTime } from '../i18n/format';
import { HeatmapBar } from './HeatmapBar';
import { YouTubeThumbnailMark } from './YouTubeThumbnailMark';
import { ContentMetadataBadges } from './ContentMetadataBadges';
import type { UserContentWithDetails } from '../types';

interface ContentCardProps {
  item: UserContentWithDetails;
  onClick?: () => void;
  onActions?: (trigger: HTMLButtonElement) => void;
  /** Reveal the reversible archive action by swiping. */
  onArchive?: () => void;
  updating?: boolean;
}

/** Pixels the card slides to reveal the archive action. Matches the button's
 * own width plus its side padding, so the reveal stops exactly at its edge. */
const REVEAL_WIDTH = 72;
// A move shorter than this is a tap, not a swipe — keeps a slightly shaky
// finger from accidentally starting a drag.
const SWIPE_START_THRESHOLD = 8;

function formatDuration(seconds: number, t: TFunction): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return seconds % 60 >= 1 ? formatMediaTime(seconds) : t('content.durationMinutes', { count: minutes });
  }
  const hours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  return remaining
    ? t('content.durationHoursMinutes', { hours, minutes: remaining })
    : t('content.durationHours', { count: hours });
}

function getDisplayType(item: UserContentWithDetails): 'pdf' | 'video' | 'audio' | 'text' | 'other' {
  const provider = (item.provider || '').toLowerCase();
  const mime = String(item.metadata_json?.['mime_type'] || '').toLowerCase();
  if (provider === 'telegram_pdf' || mime === 'application/pdf') return 'pdf';
  return (item.content_type || 'other') as 'video' | 'audio' | 'text' | 'other';
}

function TypeIcon({ type }: { type: ReturnType<typeof getDisplayType> }) {
  if (type === 'video') return <Play size={17} />;
  if (type === 'audio') return <Headphones size={17} />;
  return <FileText size={17} />;
}

export function ContentCard({ item, onClick, onActions, onArchive, updating = false }: ContentCardProps) {
  const { t } = useTranslation();
  const [generatedThumbnailUrl, setGeneratedThumbnailUrl] = useState('');
  const title = item.title || t('content.untitled');
  const provider = (item.provider || '').toLowerCase();
  const displayType = getDisplayType(item);
  const isYouTubeVideo = displayType === 'video' && (item.provider || '').toLowerCase() === 'youtube';
  const durationSeconds = item.duration_seconds ?? item.estimated_read_seconds;
  const duration = durationSeconds != null && durationSeconds > 0 ? formatDuration(durationSeconds, t) : '';
  const durationLabel = duration && (displayType === 'text' || displayType === 'pdf')
    ? t('content.readDuration', { duration })
    : duration;
  const progressRatio = Math.max(0, Math.min(1, Number(item.progress_ratio || 0)));
  const markerRatio = item.position_unit === 'ratio' && typeof item.last_position === 'number'
    ? item.last_position
    : null;
  const buckets = item.buckets ?? [];
  const bucketCount = item.bucket_count ?? 120;
  const isPodcast = provider === 'podcast';
  const fallbackSource = isPodcast ? t('podcast.title') : t(`content.types.${displayType}`);
  const source = item.author_channel || (isYouTubeVideo ? 'YouTube' : fallbackSource);
  const podcastResume = isPodcast && item.last_position != null && item.last_position > 0
    ? formatMediaTime(item.last_position)
    : '';
  const thumbnailUrl = item.thumbnail_url || generatedThumbnailUrl;
  const pageCount = Number(item.metadata_json?.['page_count'] || 0);
  const level = typeof item.metadata_json?.['level'] === 'string' ? item.metadata_json['level'] : null;
  const hasCoverage = !isPodcast && ((markerRatio ?? 0) > 0 || buckets.some((value) => value > 0));
  const hasProgress = !isPodcast && (progressRatio > 0 || hasCoverage);
  const readingPage = displayType === 'pdf' && item.status !== 'completed' && markerRatio != null && markerRatio > 0 && pageCount > 0
    ? Math.min(pageCount, Math.floor(markerRatio * pageCount) + 1)
    : null;
  let progressLabel = '';
  if (readingPage != null) {
    progressLabel = t('content.resumeReading', { page: readingPage });
  } else if (hasProgress) {
    progressLabel = t(displayType === 'video' ? 'content.progressWatched' : 'content.progressRead', { percent: Math.round(progressRatio * 100) });
  }

  useEffect(() => {
    if (item.thumbnail_url || !item.thumbnail_asset_id || displayType !== 'pdf') {
      setGeneratedThumbnailUrl('');
      return undefined;
    }
    let active = true;
    let objectUrl = '';
    void apiClient.fetchContentThumbnailBlob(item.content_id || item.id)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setGeneratedThumbnailUrl(objectUrl);
      })
      .catch(() => {
        if (active) setGeneratedThumbnailUrl('');
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [displayType, item.content_id, item.id, item.thumbnail_asset_id, item.thumbnail_url]);

  // --- swipe-to-reveal-archive -------------------------------------------
  // A card slides away from its inline-end edge to reveal one fixed
  // archive button behind it. The gesture only reveals the action; it never
  // archives by itself. Archived items can be restored from Library filters.
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const revealedRef = useRef(false);
  // The authoritative position lives here, not in `dragX` state: several
  // pointermove events can fire before React commits the re-render they
  // triggered, so a release handler reading `dragX` from its own closure can
  // see a stale (often still-zero) value. `dragX` state exists only to
  // trigger the re-render that paints the transform.
  const dragXRef = useRef(0);
  // `sign` is the direction the card slides to uncover the button, which
  // sits on the inline-end edge: the right in LTR, so the card slides left
  // (-1); the left in RTL, so it slides right (+1).
  const dragRef = useRef<{ startX: number; startY: number; originX: number; axis: 'x' | 'y' | null; pointerId: number; sign: 1 | -1 } | null>(null);

  const snapTo = (x: number) => {
    revealedRef.current = x !== 0;
    dragXRef.current = x;
    setDragX(x);
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLElement>) => {
    // Pointer Events cover touch and mouse the same way, so a click-drag
    // reveals the archive button on a trackpad exactly as a swipe on a phone.
    if (!onArchive || updating || (event.target as HTMLElement).closest('button')) return;
    const sign = getComputedStyle(event.currentTarget).direction === 'rtl' ? 1 : -1;
    dragRef.current = { startX: event.clientX, startY: event.clientY, originX: dragXRef.current, axis: null, pointerId: event.pointerId, sign };
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (drag.axis === null) {
      if (Math.abs(dx) < SWIPE_START_THRESHOLD && Math.abs(dy) < SWIPE_START_THRESHOLD) return;
      drag.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
      if (drag.axis === 'x') {
        event.currentTarget.setPointerCapture(event.pointerId);
        setDragging(true);
      }
    }
    if (drag.axis !== 'x') return;
    event.preventDefault();
    // Distance slid toward the button's side, clamped to [0, a little past it].
    const progress = Math.min(REVEAL_WIDTH + 24, Math.max(0, drag.sign * (drag.originX + dx)));
    const next = drag.sign * progress;
    dragXRef.current = next;
    setDragX(next);
  };

  const endDrag = (event: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    dragRef.current = null;
    setDragging(false);
    if (!drag || drag.axis !== 'x') return;
    snapTo(Math.abs(dragXRef.current) > REVEAL_WIDTH / 2 ? drag.sign * REVEAL_WIDTH : 0);
  };

  const handleCardClick = () => {
    if (revealedRef.current) {
      snapTo(0);
      return;
    }
    onClick?.();
  };

  return (
    <>
      <div className="content-card-swipe">
        {/* Mounted only while dragging/revealed: the card's own background is
            translucent by design, so a button sitting behind it at rest would
            tint the card's edge even when nothing is happening. */}
        {onArchive && dragX !== 0 && (
          <button
            type="button"
            className="content-card-swipe-archive"
            style={{ width: REVEAL_WIDTH }}
            onClick={() => { snapTo(0); onArchive(); }}
            disabled={updating}
            aria-label={t('content.archive')}
          >
            <Archive size={18} />
          </button>
        )}
        <article
          className={onActions ? 'content-card content-card--with-actions' : 'content-card'}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          style={{ transform: dragX ? `translateX(${dragX}px)` : undefined, transition: dragging ? 'none' : undefined }}
        >
          <div className="content-card-open"
            role={onClick ? 'button' : undefined}
            tabIndex={onClick ? 0 : undefined}
            onClick={handleCardClick}
            aria-label={onClick ? title : undefined}
            onKeyDown={(event) => {
              if (onClick && (event.key === 'Enter' || event.key === ' ')) {
                event.preventDefault();
                handleCardClick();
              }
            }}>
            <div className="content-card-media" aria-hidden="true">
              {thumbnailUrl ? (
                <img src={thumbnailUrl} alt="" loading="lazy" className={displayType === 'pdf' ? 'content-card-pdf-thumbnail' : undefined} />
              ) : (
                <div className="content-card-media-fallback">
                  <TypeIcon type={displayType} />
                </div>
              )}
              {isYouTubeVideo && <YouTubeThumbnailMark />}
            </div>
            <div className="content-card-body">
              <h3 className="content-card-title" dir="auto" title={title}>{title}</h3>
              <div className="content-card-meta-row">
                <ContentMetadataBadges language={item.language} subject={!item.language ? t('myContents.unknownLanguage') : null} level={level}
                  duration={durationLabel} pages={pageCount > 0 ? pageCount : undefined}
                  subtitles={item.has_subtitles && (displayType === 'video' || isPodcast)} />
              </div>
              <div className="content-card-subtitle">
                <bdi title={source}>{source}</bdi>
                {!!item.club_names?.length && <span className="content-card-club-badge" title={item.club_names.join(', ')}>
                  <UsersRound size={12} aria-hidden="true" /><span>{item.club_names.join(', ')}</span>
                </span>}
                {podcastResume && <span>{t('podcast.resumeAt', { time: podcastResume })}</span>}
                {progressLabel && <span>{progressLabel}</span>}
              </div>
              {hasCoverage && <HeatmapBar
                data={{ bucket_count: bucketCount, buckets }}
                markerRatio={markerRatio}
                ariaLabel={t(displayType === 'video' ? 'content.watchCoverageTimeline' : 'content.readCoverageTimeline')}
                className="content-card-timeline"
                style={{ height: 3 }}
              />}
            </div>
          </div>
          {onActions && <button
            type="button"
            className="content-card-options"
            aria-label={t('content.itemActions')}
            aria-haspopup="dialog"
            title={t('content.itemActions')}
            onClick={(event) => { snapTo(0); onActions(event.currentTarget); }}>
            <MoreHorizontal size={19} aria-hidden="true" />
          </button>}
        </article>
      </div>

    </>
  );
}
