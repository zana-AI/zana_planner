import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ExternalLink, Link2 } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import type { PodcastOpenResponse, PodcastTranscriptResponse } from '../types';
import { PodcastTranscript } from './PodcastTranscript';
import './PodcastPage.css';

export function PodcastPage({ contentId, clubId }: { contentId: string; clubId?: string }) {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const offset = Number(params.get('start')?.trim() || NaN);
  const start = Number.isFinite(offset) && offset >= 0 ? offset : undefined;
  const audio = useRef<HTMLAudioElement>(null);
  // Opening a flashcard's source should only move the listening bookmark after playback starts.
  const rememberPosition = useRef(start === undefined);
  const initialSeek = useRef(start);
  const checkpoint = useRef(0);
  const savedPosition = useRef(0);
  const pendingWrite = useRef(Promise.resolve());
  const [item, setItem] = useState<PodcastOpenResponse>();
  const [captions, setCaptions] = useState<PodcastTranscriptResponse>();
  const [activeCue, setActiveCue] = useState(-1);
  const [openFailed, setOpenFailed] = useState(!contentId);
  const [playFailed, setPlayFailed] = useState(false);
  const [captionsFailed, setCaptionsFailed] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [shareStatus, setShareStatus] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  const cues = captions?.cues;
  const episodeTitle = item?.title || t('podcast.title');

  useEffect(() => {
    if (!contentId) return;
    let active = true;
    setOpenFailed(false);
    apiClient.openPodcast(contentId, clubId).then((response) => {
      if (active) {
        checkpoint.current = response.last_position || 0;
        savedPosition.current = checkpoint.current;
        setItem(response);
      }
    }).catch(() => { if (active) setOpenFailed(true); });
    return () => { active = false; };
  }, [clubId, contentId, loadAttempt]);

  useEffect(() => {
    if (!item?.audio_url) return;
    let active = true;
    apiClient.getPodcastTranscript(contentId, clubId)
      .then((response) => { if (active) setCaptions(response); })
      .catch(() => { if (active) setCaptionsFailed(true); });
    return () => { active = false; };
  }, [clubId, contentId, item]);

  useEffect(() => {
    if (!item) return;
    const previousTitle = document.title;
    const pageTitle = `${episodeTitle} · Xaana`;
    document.title = pageTitle;
    const session = navigator.mediaSession;
    let metadata: MediaMetadata | undefined;
    if (item.audio_url && session && typeof MediaMetadata === 'function') {
      metadata = new MediaMetadata({
        title: episodeTitle,
        artist: item.show || '',
        artwork: item.artwork_url ? [{ src: item.artwork_url }] : [{ src: '/assets/xaana_icon_512.png?v=2027', type: 'image/png' }],
      });
      session.metadata = metadata;
    }
    return () => {
      if (document.title === pageTitle) document.title = previousTitle;
      if (metadata && session?.metadata === metadata) session.metadata = null;
    };
  }, [episodeTitle, item]);

  const savePosition = (interval = 0.5, media = audio.current) => {
    const position = media?.currentTime;
    if (!rememberPosition.current || position === undefined || !Number.isFinite(position) || Math.abs(position - checkpoint.current) < interval) return;
    checkpoint.current = position;
    pendingWrite.current = pendingWrite.current.then(async () => {
      try {
        await apiClient.savePodcastPosition(contentId, position);
        savedPosition.current = position;
        setSaveFailed(false);
      } catch {
        if (checkpoint.current === position) checkpoint.current = savedPosition.current;
        setSaveFailed(true);
      }
    });
  };

  useEffect(() => {
    const media = audio.current;
    const flush = () => { if (media?.readyState) savePosition(0.5, media); };
    window.addEventListener('pagehide', flush);
    return () => {
      window.removeEventListener('pagehide', flush);
      flush();
    };
  }, [contentId, item]);

  const copyEpisode = async () => {
    if (!item?.share_url) return;
    try {
      await navigator.clipboard.writeText(item.share_url);
      setShareStatus(t('content.linkCopied'));
    } catch {
      setShareStatus(t('content.shareFailed'));
    }
  };

  return (
    <main className="podcast-page">
      <header className="podcast-header">
        <Link className="podcast-icon" to="/my-contents" aria-label={t('pdfReader.backToLibrary')} title={t('pdfReader.backToLibrary')}>
          <ArrowLeft size={18} aria-hidden="true" />
        </Link>
        <div className="podcast-heading">
          <h1 dir="auto" title={episodeTitle}>{episodeTitle}</h1>
          {item?.show && <p dir="auto">{item.show}</p>}
        </div>
        {item?.share_url && (
          <button className="podcast-icon" type="button" onClick={() => void copyEpisode()}
            aria-label={t('podcast.copyLink')} title={t('podcast.copyLink')}>
            <Link2 size={17} aria-hidden="true" />
          </button>
        )}
        {item?.source_url && (
          <a className="podcast-icon" href={item.source_url} target="_blank" rel="noopener noreferrer"
            aria-label={t('podcast.openSource')} title={t('podcast.openSource')}>
            <ExternalLink size={17} aria-hidden="true" />
          </a>
        )}
      </header>
      {openFailed ? (
        <div className="podcast-player">
          <p role="alert">{t('podcast.openFailed')}</p>
          {contentId && <button className="btn btn-ghost" onClick={() => setLoadAttempt((attempt) => attempt + 1)}>{t('common.retry')}</button>}
        </div>
      ) : !item ? <p className="podcast-player" role="status">{t('common.loading')}</p> : (
        <>
          <section className="podcast-player" aria-label={t('podcast.title')}>
            {item.audio_url && (
              <audio
                ref={audio}
                aria-label={t('podcast.title')}
                controls
                preload="metadata"
                src={item.audio_url}
                onLoadedMetadata={({ currentTarget: media }) => {
                  if (initialSeek.current !== undefined) media.currentTime = Math.min(initialSeek.current, media.duration);
                  else if (media.duration > checkpoint.current + 1) media.currentTime = checkpoint.current;
                }}
                onPlay={() => { rememberPosition.current = true; }}
                onTimeUpdate={({ currentTarget: media }) => {
                  setActiveCue(cues?.findIndex((cue) => cue.start <= media.currentTime && media.currentTime < cue.end) ?? -1);
                  if (!media.paused && !media.seeking) savePosition(12);
                }}
                onPause={() => savePosition()}
                onSeeked={() => savePosition()}
                onEnded={() => savePosition()}
                onError={() => setPlayFailed(true)}
              />
            )}
            {!item.audio_url && item.embed_url && <iframe
              className="podcast-embed"
              src={item.embed_url}
              title={episodeTitle}
              allow="autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture"
              allowFullScreen
            />}
            {((!item.audio_url && !item.embed_url) || playFailed) && <p role="status">{t('podcast.sourceOnly')}</p>}
            {saveFailed && <p role="status">{t('podcast.saveFailed')}</p>}
            {shareStatus && <p role="status">{shareStatus}</p>}
          </section>
          {!!cues?.length && <PodcastTranscript contentId={contentId} clubId={clubId} cues={cues}
            language={captions?.language} activeCue={activeCue} canSeek={!playFailed}
            onPause={() => audio.current?.pause()} onSeek={(index) => {
              const media = audio.current;
              if (!media) return;
              rememberPosition.current = true;
              const time = cues[index].start;
              if (media.readyState) media.currentTime = time;
              else initialSeek.current = time;
              setActiveCue(index);
              void media.play().catch(() => undefined);
            }} />}
          {item.audio_url && !cues?.length && (
            <div className="podcast-transcript-note">
              {captions?.publisher_url && (
                <a href={captions.publisher_url} target="_blank" rel="noopener noreferrer">
                  {t('podcast.publisherTranscript')} <ExternalLink size={14} aria-hidden="true" />
                </a>
              )}
              <p role="status">{t(captionsFailed ? 'podcast.captionsFailed'
                : captions ? 'podcast.noTranscript' : 'podcast.checkingTranscript')}</p>
            </div>
          )}
        </>
      )}
    </main>
  );
}
