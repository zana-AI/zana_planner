/// <reference lib="es2022.intl" />
import { useEffect, useMemo, useRef, useState } from 'react';
import { Bookmark, Volume2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { apiClient } from '../api/client';
import type { TranscriptCue } from '../types';

interface PodcastTranscriptProps {
  contentId: string;
  clubId?: string;
  cues?: TranscriptCue[];
  language?: string | null;
  activeCue: number;
  canSeek: boolean;
  hasTranscript: boolean;
  loadFailed: boolean;
  onSeek: (index: number) => void;
  onPause: () => void;
}

interface WordSelection {
  row: number;
  token: number;
  word: string;
  context: string;
  seconds: number;
}

function formatTime(seconds: number) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

function wordKey(word: string) {
  return word.normalize('NFC').toLowerCase();
}

function tokenize(text: string, segmenter?: Intl.Segmenter) {
  if (segmenter) return Array.from(segmenter.segment(text), ({ segment, isWordLike }) => ({ text: segment, isWord: isWordLike }));
  return text.split(/([\p{L}\p{M}]+(?:['’\u200c][\p{L}\p{M}]+)*)/gu)
    .map((part) => ({ text: part, isWord: /^\p{L}/u.test(part) }));
}

export function PodcastTranscript({
  contentId, clubId, cues, language, activeCue, canSeek, hasTranscript, loadFailed, onSeek, onPause,
}: PodcastTranscriptProps) {
  const { t, i18n } = useTranslation();
  const list = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const request = useRef(0);
  const [following, setFollowing] = useState(true);
  const [selection, setSelection] = useState<WordSelection>();
  const [translation, setTranslation] = useState<string | null>();
  const [feedback, setFeedback] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [savedWords, setSavedWords] = useState<Set<string>>(() => new Set());
  const captionLanguage = language?.toLowerCase().split('-')[0] || 'und';
  const targetLanguage = captionLanguage === 'en' || ((i18n.language || 'en').startsWith('fa') && captionLanguage !== 'fa') ? 'fa' : 'en';
  const rows = useMemo(() => {
    const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'word' }) : undefined;
    return cues?.map((cue) => tokenize(cue.text, segmenter));
  }, [cues]);

  useEffect(() => {
    if (!hasTranscript) return;
    let active = true;
    apiClient.getContentWords(contentId).then(({ items }) => {
      if (active) setSavedWords((previous) => new Set([...previous, ...items.map(({ front }) => wordKey(front))]));
    }).catch(() => undefined);
    return () => { active = false; };
  }, [contentId, hasTranscript]);

  useEffect(() => {
    if (!following) return;
    const view = list.current;
    const line = view?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!view || !line || line.offsetParent !== view) return;
    if (line.offsetTop < view.scrollTop || line.offsetTop + line.offsetHeight > view.scrollTop + view.clientHeight) {
      view.scrollTop = Math.max(0, line.offsetTop - view.clientHeight / 3);
    }
  }, [activeCue, following]);

  useEffect(() => {
    if (!selection) return;
    card.current?.focus({ preventScroll: true });
    card.current?.scrollIntoView({ block: 'nearest' });
  }, [selection]);

  const pauseFollowing = () => {
    const view = list.current;
    if (view && view.scrollHeight > view.clientHeight) setFollowing(false);
  };

  const clearWord = () => {
    request.current += 1;
    setSelection(undefined);
  };

  const closeWord = () => {
    clearWord();
    trigger.current?.focus({ preventScroll: true });
  };

  const selectWord = (word: string, cue: TranscriptCue, row: number, token: number, button: HTMLButtonElement) => {
    onPause();
    trigger.current = button;
    const from = Math.max(0, cue.text.indexOf(word) - 200);
    const context = cue.text.slice(from, from + 480).trim();
    const ticket = ++request.current;
    setSelection({ row, token, word, context, seconds: cue.start });
    setTranslation(undefined);
    setFeedback('');
    setSaved(false);
    apiClient.lookupFlashcardWord({ word, context, source_language: captionLanguage, target_language: targetLanguage })
      .then((result) => {
        if (ticket === request.current) setTranslation(result.available ? result.translation || null : null);
      }).catch(() => { if (ticket === request.current) setTranslation(null); });
  };

  const pronounce = () => {
    if (!selection || !('speechSynthesis' in window) || !('SpeechSynthesisUtterance' in window)) {
      setFeedback(t('podcast.pronunciationUnavailable'));
      return;
    }
    const ticket = request.current;
    const utterance = new SpeechSynthesisUtterance(selection.word);
    if (language) utterance.lang = language;
    utterance.onerror = (event) => {
      if (event.error !== 'canceled' && event.error !== 'interrupted' && ticket === request.current) {
        setFeedback(t('podcast.pronunciationUnavailable'));
      }
    };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  };

  const saveWord = async () => {
    if (!selection || saving || saved || translation === undefined) return;
    const ticket = request.current;
    setSaving(true);
    setFeedback(t('pdfReader.saving'));
    try {
      await apiClient.savePodcastWord(contentId, {
        word: selection.word, context: selection.context, seconds: selection.seconds,
        translation: translation || '', source_language: language || undefined, target_language: targetLanguage,
      }, clubId);
      setSavedWords((previous) => new Set([...previous, wordKey(selection.word)]));
      if (ticket === request.current) {
        setSaved(true);
        setFeedback(t('pdfReader.saved'));
      }
    } catch {
      if (ticket === request.current) setFeedback(t('pdfReader.failedToSaveCard'));
    } finally { setSaving(false); }
  };

  return (
    <details className="podcast-transcript" open onKeyDown={(event) => {
      if (selection && event.key === 'Escape') closeWord();
    }}>
      <summary>{t('podcast.transcript')}</summary>
      {selection && (
        <div ref={card} className="podcast-word-card" tabIndex={-1} aria-label={t('podcast.wordLookup', { word: selection.word })}>
          <div className="podcast-word-copy">
            <strong dir="auto">{selection.word}</strong>
            <p role="status" dir="auto">{translation === undefined ? t('pdfReader.translating') : translation ?? t('podcast.translationUnavailable')}</p>
            {feedback && <p role="status">{feedback}</p>}
          </div>
          <div className="podcast-word-actions">
            <button type="button" className="pdf-reader-icon-btn" title={t('podcast.listenWord')} aria-label={t('podcast.listenWord')} onClick={pronounce}>
              <Volume2 size={18} aria-hidden="true" />
            </button>
            <button type="button" className="pdf-reader-icon-btn" title={t('pdfReader.saveCard')} aria-label={t('pdfReader.saveCard')}
              disabled={saving || saved || translation === undefined} onClick={() => void saveWord()}>
              <Bookmark size={18} fill={saved ? 'currentColor' : 'none'} aria-hidden="true" />
            </button>
            <button type="button" className="pdf-reader-icon-btn" title={t('common.close')} aria-label={t('common.close')} onClick={closeWord}>
              <X size={18} aria-hidden="true" />
            </button>
          </div>
        </div>
      )}
      {!hasTranscript || cues?.length === 0 || loadFailed ? (
        <p role="status">{t(loadFailed ? 'podcast.captionsFailed' : 'podcast.noTranscript')}</p>
      ) : !rows || !cues ? <p role="status">{t('common.loading')}</p> : (
        <>
          <div ref={list} className="podcast-cues" tabIndex={0} role="region" aria-label={t('podcast.transcript')}
            onWheel={pauseFollowing} onTouchMove={pauseFollowing}
            onKeyDown={(event) => {
              if (event.target === event.currentTarget && ['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End', ' '].includes(event.key)) pauseFollowing();
            }}>
            {rows.map((tokens, row) => (
              <div className="podcast-cue" key={row} aria-current={row === activeCue ? 'true' : undefined}>
                <button type="button" className="podcast-cue-time" disabled={!canSeek}
                  aria-label={t('podcast.playFrom', { time: formatTime(cues[row].start) })}
                  onClick={() => { clearWord(); setFollowing(true); onSeek(row); }}>
                  <time dir="ltr">{formatTime(cues[row].start)}</time>
                </button>
                <span dir="auto">
                  {tokens.map(({ text, isWord }, token) => isWord && /^\p{L}/u.test(text) && text.length <= 120 ? (
                    <button type="button" className="podcast-word" key={token}
                      aria-pressed={selection?.row === row && selection.token === token}
                      data-saved={savedWords.has(wordKey(text)) || undefined}
                      onClick={(event) => selectWord(text, cues[row], row, token, event.currentTarget)}>{text}</button>
                  ) : <span key={token}>{text}</span>)}
                </span>
              </div>
            ))}
          </div>
          {!following && <button className="btn btn-ghost podcast-follow" type="button" onClick={() => setFollowing(true)}>{t('podcast.followPlayback')}</button>}
        </>
      )}
    </details>
  );
}
