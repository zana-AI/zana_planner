import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ExternalLink, Link2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiClient } from '../api/client';
import type { PodcastOpenResponse, TranscriptCue } from '../types';
import './PodcastPage.css';

function formatTime(seconds: number) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

export function PodcastPage({ contentId, clubId }: { contentId: string; clubId?: string }) {
  const { t } = useTranslation();
  const audio = useRef<HTMLAudioElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const checkpoint = useRef(0);
  const savedPosition = useRef(0);
  const pendingWrite = useRef(Promise.resolve());
  const [item, setItem] = useState<PodcastOpenResponse>();
  const [cues, setCues] = useState<TranscriptCue[]>();
  const [activeCue, setActiveCue] = useState(-1);
  const [openFailed, setOpenFailed] = useState(!contentId);
  const [playFailed, setPlayFailed] = useState(false);
  const [captionsFailed, setCaptionsFailed] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [shareStatus, setShareStatus] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);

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
    if (!item?.has_transcript) return;
    let active = true;
    apiClient.getPodcastTranscript(contentId, clubId)
      .then(({ cues: rows }) => { if (active) setCues(rows); })
      .catch(() => { if (active) setCaptionsFailed(true); });
    return () => { active = false; };
  }, [clubId, contentId, item]);

  useEffect(() => {
    const list = transcript.current;
    const line = list?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!list || !line || line.offsetParent !== list) return;
    if (line.offsetTop < list.scrollTop || line.offsetTop + line.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = Math.max(0, line.offsetTop - list.clientHeight / 3);
    }
  }, [activeCue]);

  const savePosition = (interval = 0.5, media = audio.current) => {
    const position = media?.currentTime;
    if (position === undefined || !Number.isFinite(position) || Math.abs(position - checkpoint.current) < interval) return;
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
        <Link className="pdf-reader-icon-btn" to="/my-contents" aria-label={t('pdfReader.backToLibrary')}>
          <ArrowLeft size={18} />
        </Link>
        <h1 dir="auto">{item?.title || t('podcast.title')}</h1>
      </header>
      {openFailed ? (
        <div className="podcast-player">
          <p role="alert">{t('podcast.openFailed')}</p>
          {contentId && <button className="btn btn-ghost" onClick={() => setLoadAttempt((attempt) => attempt + 1)}>{t('common.retry')}</button>}
        </div>
      ) : !item ? <p className="podcast-player" role="status">{t('common.loading')}</p> : (
        <>
          <section className="podcast-player" aria-label={t('podcast.title')}>
            {item.show && <p className="podcast-show" dir="auto">{item.show}</p>}
            {item.audio_url && (
              <audio
                ref={audio}
                aria-label={t('podcast.title')}
                controls
                preload="metadata"
                src={item.audio_url}
                onLoadedMetadata={({ currentTarget: media }) => {
                  if (media.duration > checkpoint.current + 1) media.currentTime = checkpoint.current;
                }}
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
            {(!item.audio_url || playFailed) && <p role="status">{t('podcast.sourceOnly')}</p>}
            {saveFailed && <p role="status">{t('podcast.saveFailed')}</p>}
            <div className="podcast-actions">
              {item.source_url && <a className="btn btn-ghost" href={item.source_url} target="_blank" rel="noopener noreferrer">
                <ExternalLink size={15} />{t('podcast.openSource')}
              </a>}
              {item.share_url && <button className="btn btn-ghost" type="button" onClick={() => void copyEpisode()}>
                <Link2 size={15} />{t('podcast.copyLink')}
              </button>}
            </div>
            {shareStatus && <p role="status">{shareStatus}</p>}
          </section>
          {item.audio_url && (
            <details className="podcast-transcript" open>
              <summary>{t('podcast.transcript')}</summary>
              {!item.has_transcript || cues?.length === 0 || captionsFailed ? (
                <p role="status">{t(captionsFailed ? 'podcast.captionsFailed' : 'podcast.noTranscript')}</p>
              ) : !cues ? <p role="status">{t('common.loading')}</p> : (
                <div ref={transcript} className="podcast-cues">
                  {cues.map((cue, index) => (
                    <button
                      type="button"
                      key={index}
                      aria-current={index === activeCue ? 'true' : undefined}
                      onClick={() => {
                        if (!audio.current?.readyState) return;
                        audio.current.currentTime = cue.start;
                        setActiveCue(index);
                      }}
                    >
                      <time dir="ltr">{formatTime(cue.start)}</time><span dir="auto">{cue.text}</span>
                    </button>
                  ))}
                </div>
              )}
            </details>
          )}
        </>
      )}
    </main>
  );
}
