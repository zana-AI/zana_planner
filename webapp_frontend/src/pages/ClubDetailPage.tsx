import { useTranslation } from 'react-i18next';
import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient, ApiError } from '../api/client';
import { useTelegramWebApp } from '../hooks/useTelegramWebApp';
import type { ClubSummary } from '../types';
import { Button } from '../components/ui/Button';
import { formatPromiseText } from '../utils/activityFormat';

// Mirrors VIBE_CHOICES in tm_bot/llms/group_router.py — the only values that
// change how often the bot speaks. The API rejects anything else.
const VIBE_CHOICES = ['quiet', 'coach', 'supportive', 'playful'];

const LANG_LABELS: Record<string, string> = {
  en: 'English',
  fa: 'Persian',
  fr: 'French',
  de: 'German',
  es: 'Spanish',
  ar: 'Arabic',
  tr: 'Turkish',
};

// Curated list — a club only needs a fixed timezone when it's tied to something
// with its own reset clock (e.g. an external game/service), not for everyday use.
const CLUB_TIMEZONE_OPTIONS: { value: string; label: string }[] = [
  { value: '', label: "Use my personal timezone (default)" },
  { value: 'UTC', label: 'UTC' },
  { value: 'Asia/Tehran', label: 'Tehran (Iran)' },
  { value: 'Europe/Paris', label: 'Paris / Berlin / Madrid' },
  { value: 'Europe/London', label: 'London' },
  { value: 'Asia/Dubai', label: 'Dubai' },
  { value: 'Asia/Kolkata', label: 'Mumbai / Delhi' },
  { value: 'Asia/Tokyo', label: 'Tokyo' },
  { value: 'America/New_York', label: 'New York' },
  { value: 'America/Los_Angeles', label: 'Los Angeles' },
  { value: 'Australia/Sydney', label: 'Sydney' },
];

export function ClubDetailPage() {
  const { t } = useTranslation();
  const { clubId } = useParams<{ clubId: string }>();
  const navigate = useNavigate();
  const { initData, hapticFeedback } = useTelegramWebApp();
  const [club, setClub] = useState<ClubSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Errors from in-page actions (save, sync, delete...) — shown as an inline banner.
  // Kept separate from `error` above, which gates the full-page "club not found" state.
  const [actionError, setActionError] = useState('');
  const [editingPromise, setEditingPromise] = useState(false);
  const [editText, setEditText] = useState('');
  const [editTarget, setEditTarget] = useState<number | ''>('');
  const [editingSettings, setEditingSettings] = useState(false);
  const [editReminderTime, setEditReminderTime] = useState('');
  const [editLanguage, setEditLanguage] = useState('en');
  const [editTimezone, setEditTimezone] = useState('');
  const [editLeaderboardTime, setEditLeaderboardTime] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editGoal, setEditGoal] = useState('');
  const [editVibe, setEditVibe] = useState('');
  const [editCheckinCounts, setEditCheckinCounts] = useState('');
  const [contextNote, setContextNote] = useState('');
  const [contextFiles, setContextFiles] = useState<File[]>([]);
  const [contextFileKey, setContextFileKey] = useState(0);
  const [contextQuestions, setContextQuestions] = useState<string[]>([]);
  const [contextNotice, setContextNotice] = useState('');
  const [botUsername, setBotUsername] = useState('');

  useEffect(() => {
    if (initData) {
      apiClient.setInitData(initData);
    }
  }, [initData]);

  useEffect(() => {
    fetch('/api/auth/bot-username')
      .then((r) => r.ok ? r.json() : null)
      .then((d) => { if (d?.bot_username) setBotUsername(d.bot_username.trim()); })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!clubId) {
      setError(t('clubDetail.clubIdIsRequired'));
      setLoading(false);
      return;
    }

    const fetchClub = async () => {
      setLoading(true);
      setError('');
      try {
        const response = await apiClient.getMyClubs();
        const found = response.clubs.find((item) => item.club_id === clubId);
        if (!found) {
          setError(t('clubDetail.clubNotFound'));
          setClub(null);
          return;
        }
        setClub(found);
      } catch (err) {
        console.error('Failed to fetch club:', err);
        setError(err instanceof ApiError ? err.message : 'Failed to load club');
      } finally {
        setLoading(false);
      }
    };

    fetchClub();
  }, [clubId]);

  const handleRemoveClub = async () => {
    if (!club) return;

    const isOwner = club.role === 'owner';
    const actionLabel = isOwner ? 'cancel this club' : 'leave this club';
    if (!window.confirm(`Are you sure you want to ${actionLabel}?`)) {
      return;
    }

    setBusy(true);
    setActionError('');
    try {
      await apiClient.removeMyClub(club.club_id);
      hapticFeedback('success');
      navigate('/community', { replace: true });
    } catch (err) {
      console.error('Failed to update club:', err);
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to update club.');
    } finally {
      setBusy(false);
    }
  };

  const handleEditPromise = () => {
    if (!club) return;
    setEditText(club.promise_text || '');
    setEditTarget(club.target_count_per_week ?? '');
    setEditingPromise(true);
  };

  const maybeSyncDescription = async (clubId: string, hasTelegram: boolean) => {
    if (!hasTelegram) return;
    if (window.confirm('Update the Telegram group description with the latest promise and reminder?')) {
      try {
        await apiClient.syncClubDescription(clubId);
      } catch {
        setActionError('Saved, but failed to update group description.');
      }
    }
  };

  const handleSavePromise = async () => {
    if (!club?.promise_uuid) return;
    setBusy(true);
    setActionError('');
    try {
      const updated = await apiClient.updateClubPromise(club.club_id, club.promise_uuid, {
        promise_text: editText || undefined,
        target_count_per_week: editTarget !== '' ? Number(editTarget) : undefined,
      });
      setClub(updated);
      setEditingPromise(false);
      hapticFeedback('success');
      await maybeSyncDescription(club.club_id, telegramReady);
    } catch (err) {
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to update promise.');
    } finally {
      setBusy(false);
    }
  };

  const handleEditSettings = () => {
    if (!club) return;
    setEditReminderTime(club.reminder_time || '21:00');
    setEditLanguage(club.language || 'en');
    setEditTimezone(club.timezone || '');
    setEditLeaderboardTime(club.leaderboard_time || '');
    setEditingSettings(true);
  };

  const handleSaveSettings = async () => {
    if (!club) return;
    setBusy(true);
    setActionError('');
    try {
      const updated = await apiClient.updateClub(club.club_id, {
        reminder_time: editReminderTime,
        language: editLanguage,
        timezone: editTimezone,
        leaderboard_time: editLeaderboardTime,
      });
      setClub(updated);
      setEditingSettings(false);
      hapticFeedback('success');
      await maybeSyncDescription(club.club_id, telegramReady);
    } catch (err) {
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to save settings.');
    } finally {
      setBusy(false);
    }
  };

  const handleEditContext = () => {
    if (!club) return;
    setEditDescription(club.description || '');
    setEditGoal(club.club_goal || '');
    // Legacy clubs stored free prose here, which never matched a real vibe.
    // Show those as unset rather than silently keeping a value the bot ignores.
    const storedVibe = (club.vibe || '').toLowerCase().trim();
    setEditVibe(VIBE_CHOICES.includes(storedVibe) ? storedVibe : '');
    setEditCheckinCounts(club.checkin_what_counts || '');
  };

  const handleSaveContext = async () => {
    if (!club) return;
    setBusy(true);
    setActionError('');
    try {
      const updated = await apiClient.updateClubContext(club.club_id, {
        description: editDescription.trim(),
        club_goal: editGoal.trim(),
        vibe: editVibe.trim(),
        checkin_what_counts: editCheckinCounts.trim(),
      });
      setClub(updated);
      hapticFeedback('success');
    } catch (err) {
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to save club context.');
    } finally {
      setBusy(false);
    }
  };

  const handleIngestContext = async () => {
    if (!club) return;
    if (!contextNote.trim() && contextFiles.length === 0) {
      setActionError('Add a note or image first.');
      return;
    }
    setBusy(true);
    setActionError('');
    setContextNotice('');
    setContextQuestions([]);
    try {
      const response = await apiClient.ingestClubContext(club.club_id, {
        notes: contextNote,
        files: contextFiles,
      });
      setClub(response.club);
      setContextNote('');
      setContextFiles([]);
      setContextFileKey((value) => value + 1);
      setContextQuestions(response.follow_up_questions || []);
      setContextNotice(response.image_error || (response.used_llm ? 'Xaana extracted the club context.' : 'Xaana saved a first pass.'));
      hapticFeedback('success');
    } catch (err) {
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to extract club context.');
    } finally {
      setBusy(false);
    }
  };

  const handleDeletePromise = async () => {
    if (!club?.promise_uuid) return;
    if (!window.confirm('Delete this club promise? This cannot be undone.')) return;
    setBusy(true);
    setActionError('');
    try {
      await apiClient.deleteClubPromise(club.club_id, club.promise_uuid);
      setClub({ ...club, promise_uuid: undefined, promise_text: undefined, target_count_per_week: undefined });
      hapticFeedback('success');
    } catch (err) {
      hapticFeedback('error');
      setActionError(err instanceof ApiError ? err.message : 'Failed to delete promise.');
    } finally {
      setBusy(false);
    }
  };

  const handleInvite = () => {
    if (!club || !botUsername) return;
    const botLink = `https://t.me/${botUsername}?start=invite_${club.club_id}`;
    const groupLink = club.telegram_invite_link;
    const mainUrl = groupLink || botLink;
    const textLines = [`Join me in "${club.name}" on Xaana!`];
    if (groupLink) textLines.push(`Open in app: ${botLink}`);
    const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(mainUrl)}&text=${encodeURIComponent(textLines.join('\n'))}`;
    window.Telegram?.WebApp?.openTelegramLink(shareUrl);
  };

  if (loading) {
    return (
      <div className="app">
        <div className="loading">
          <div className="loading-spinner" />
          <div className="loading-text">{t('clubDetail.loadingClub')}</div>
        </div>
      </div>
    );
  }

  if (error || !club) {
    return (
      <div className="app">
        <div className="error">
          <div className="error-icon">!</div>
          <h1 className="error-title">{t('clubDetail.clubNotFound')}</h1>
          <p className="error-message">{error || 'The club you are looking for does not exist.'}</p>
        </div>
      </div>
    );
  }

  const isAdmin = club.role === 'owner';
  const telegramReady = !!club.telegram_invite_link && ['ready', 'connected'].includes(club.telegram_status);
  const statusLabel = club.telegram_status.replace(/_/g, ' ');
  const promiseLine = club.promise_text
    ? `${formatPromiseText(club.promise_text)}${club.target_count_per_week ? ` · ${club.target_count_per_week}×/week` : ''}`
    : null;

  return (
    <div className="app">
      <div className="club-detail-container">
        <section className="club-detail-card">

          {actionError ? <p className="error-message" style={{ marginBottom: 12 }}>{actionError}</p> : null}

          {/* Header */}
          <div className="club-detail-header2">
            <div className="club-detail-title-row">
              <h2 className="club-detail-name">{club.name}</h2>
              <div className="club-detail-badges">
                <span className="club-badge club-badge--visibility">{club.visibility}</span>
                <span className={`club-badge club-badge--status club-badge--${club.telegram_status}`}>{statusLabel}</span>
              </div>
            </div>
            <p className="club-detail-role">{club.role}</p>
          </div>

          {/* Promise */}
          <div className="club-detail-section">
            <div className="club-detail-label-row">
              <span className="club-detail-label">{t('clubDetail.promise')}</span>
              {isAdmin && !editingPromise && (
                <span className="club-detail-admin-actions">
                  {club.promise_uuid && club.promise_text ? (
                    <>
                      <button type="button" className="club-detail-action-btn" onClick={handleEditPromise} disabled={busy}>{t('clubDetail.edit')}</button>
                      <button type="button" className="club-detail-action-btn club-detail-action-btn--danger" onClick={handleDeletePromise} disabled={busy}>{t('clubDetail.delete')}</button>
                    </>
                  ) : (
                    <button type="button" className="club-detail-action-btn" onClick={handleEditPromise} disabled={busy}>+ {t('common.add')}</button>
                  )}
                </span>
              )}
            </div>
            {editingPromise ? (
              <div className="club-detail-edit-form">
                <input className="club-detail-edit-input" value={editText} onChange={(e) => setEditText(e.target.value)} maxLength={160} placeholder={t('clubDetail.whatWillTheGroupDo')} />
                <input className="club-detail-edit-input" type="number" min={1} max={21} value={editTarget} onChange={(e) => setEditTarget(e.target.value === '' ? '' : Number(e.target.value))} placeholder={t('clubDetail.timesPerWeek')} />
                <div className="club-detail-edit-buttons">
                  <button type="button" className="modal-button modal-button-primary" onClick={handleSavePromise} disabled={busy || !editText.trim()}>{t(busy ? 'common.saving' : 'common.save')}</button>
                  <button type="button" className="modal-button modal-button-secondary" onClick={() => setEditingPromise(false)} disabled={busy}>{t('clubDetail.cancel')}</button>
                </div>
              </div>
            ) : promiseLine ? (
              <p className="club-detail-promise">{promiseLine}</p>
            ) : (
              <p className="club-detail-empty">{t('clubDetail.noPromiseSetYet')}</p>
            )}
          </div>

          {/* Members */}
          <div className="club-detail-section">
            <span className="club-detail-label">{t('clubDetail.members', { count: club.member_count })}</span>
            <div className="club-detail-members">
              {club.members.map((member) => (
                <span className="club-detail-member" key={member.user_id}>
                  {member.first_name || member.username || 'Member'}
                </span>
              ))}
              {club.member_count > club.members.length && (
                <span className="club-detail-member">+{club.member_count - club.members.length} more</span>
              )}
            </div>
          </div>

          {/* Reminder (admin only) */}
          {isAdmin && (
            <div className="club-detail-section">
              <div className="club-detail-label-row">
                <span className="club-detail-label">{t('clubDetail.dailyReminder')}</span>
                {!editingSettings && (
                  <button type="button" className="club-detail-action-btn" onClick={handleEditSettings} disabled={busy}>{t('clubDetail.edit')}</button>
                )}
              </div>
              {editingSettings ? (
                <div className="club-detail-edit-form">
                  <label className="club-detail-field-label">{t('clubDetail.reminderTime')}</label>
                  <input className="club-detail-edit-input" type="time" value={editReminderTime} onChange={(e) => setEditReminderTime(e.target.value)} />
                  <p className="club-detail-hint">{t('clubDetail.inYourLocalTimezoneUnlessAClubTimezoneIsSetB')}</p>
                  <label className="club-detail-field-label">{t('clubDetail.botLanguage')}</label>
                  <select className="club-detail-edit-input" value={editLanguage} onChange={(e) => setEditLanguage(e.target.value)}>
                    <option value="en">English</option>
                    <option value="fa">Persian (فارسی)</option>
                    <option value="fr">French</option>
                    <option value="de">German</option>
                    <option value="es">Spanish</option>
                    <option value="ar">Arabic</option>
                    <option value="tr">Turkish</option>
                  </select>
                  <p className="club-detail-hint">{t('clubDetail.theLanguageXaanaUsesInThisGroupSChat')}</p>
                  <label className="club-detail-field-label">{t('clubDetail.clubTimezone')}</label>
                  <select className="club-detail-edit-input" value={editTimezone} onChange={(e) => setEditTimezone(e.target.value)}>
                    {CLUB_TIMEZONE_OPTIONS.map((opt) => (
                      <option key={opt.value || 'default'} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                  <p className="club-detail-hint">Overrides when "today" flips for check-ins/streaks and message timing — set this if the club is tied to something with its own daily reset (e.g. an external game).</p>
                  <label className="club-detail-field-label">{t('clubDetail.leaderboardImageTime')}</label>
                  <input className="club-detail-edit-input" type="time" value={editLeaderboardTime} onChange={(e) => setEditLeaderboardTime(e.target.value)} />
                  <p className="club-detail-hint">Optional — sends a rendered 7-day leaderboard picture at this time (club timezone above). Leave blank to turn it off.</p>
                  <div className="club-detail-edit-buttons">
                    <button type="button" className="modal-button modal-button-primary" onClick={handleSaveSettings} disabled={busy || !editReminderTime}>{t(busy ? 'common.saving' : 'common.save')}</button>
                    <button type="button" className="modal-button modal-button-secondary" onClick={() => setEditingSettings(false)} disabled={busy}>{t('clubDetail.cancel')}</button>
                  </div>
                </div>
              ) : (
                <p className="club-detail-promise">
                  {club.reminder_time ?? '21:00'} daily · {LANG_LABELS[club.language ?? 'en'] ?? club.language ?? 'English'}
                  {club.timezone ? ` · ${club.timezone}` : ''}
                  {club.leaderboard_time ? ` · leaderboard ${club.leaderboard_time}` : ''}
                </p>
              )}
            </div>
          )}

          {/* Club context (admin only) */}
          {isAdmin && (
            <div className="club-detail-section">
              <span className="club-detail-label">{t('clubDetail.tellXaanaAboutThisClub')}</span>
              <div className="club-detail-edit-form">
                <textarea
                  className="club-detail-edit-input club-detail-edit-textarea club-detail-context-note"
                  value={contextNote}
                  onChange={(e) => setContextNote(e.target.value)}
                  maxLength={5000}
                  rows={5}
                  placeholder="Paste anything: rules, examples, audience, vibe, goals, what counts as done..."
                />
                <input
                  key={contextFileKey}
                  className="club-detail-file-input"
                  type="file"
                  accept="image/*"
                  multiple
                  onChange={(e) => setContextFiles(Array.from(e.target.files || []))}
                  disabled={busy}
                />
                {contextFiles.length > 0 ? (
                  <div className="club-detail-file-list">
                    {contextFiles.slice(0, 4).map((file) => (
                      <span key={`${file.name}-${file.size}`}>{file.name}</span>
                    ))}
                  </div>
                ) : null}
                <div className="club-detail-edit-buttons">
                  <button
                    type="button"
                    className="modal-button modal-button-primary"
                    onClick={handleIngestContext}
                    disabled={busy || (!contextNote.trim() && contextFiles.length === 0)}
                  >
                    {busy ? 'Reading...' : 'Let Xaana read it'}
                  </button>
                </div>
                {contextNotice ? <p className="club-detail-hint">{contextNotice}</p> : null}
                {contextQuestions.length > 0 ? (
                  <div className="club-detail-context-questions">
                    {contextQuestions.map((question) => (
                      <p key={question}>{question}</p>
                    ))}
                  </div>
                ) : null}
              </div>

              <div className="club-detail-context-list">
                {club.description ? <p><strong>{t('clubDetail.description')}</strong>{club.description}</p> : null}
                {club.club_goal ? <p><strong>{t('clubDetail.goal')}</strong>{club.club_goal}</p> : null}
                {club.vibe ? <p><strong>{t('clubDetail.vibe')}</strong>{club.vibe}</p> : null}
                {club.checkin_what_counts ? <p><strong>{t('clubDetail.checkIn')}</strong>{club.checkin_what_counts}</p> : null}
                {!club.description && !club.club_goal && !club.vibe && !club.checkin_what_counts ? (
                  <p className="club-detail-empty">{t('clubDetail.noXaanaContextYet')}</p>
                ) : null}
              </div>

              <details className="club-detail-advanced-context">
                <summary onClick={handleEditContext}>{t('clubDetail.advancedFields')}</summary>
                <div className="club-detail-edit-form">
                  <label className="club-detail-field-label">{t('clubDetail.description')}</label>
                  <textarea
                    className="club-detail-edit-input club-detail-edit-textarea"
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    maxLength={1000}
                    rows={3}
                  />
                  <label className="club-detail-field-label">{t('clubDetail.goal')}</label>
                  <textarea
                    className="club-detail-edit-input club-detail-edit-textarea"
                    value={editGoal}
                    onChange={(e) => setEditGoal(e.target.value)}
                    maxLength={1500}
                    rows={4}
                  />
                  <label className="club-detail-field-label">{t('clubDetail.vibe')}</label>
                  <select
                    className="club-detail-edit-input"
                    value={VIBE_CHOICES.includes(editVibe) ? editVibe : ''}
                    onChange={(e) => setEditVibe(e.target.value)}
                  >
                    <option value="">{t('clubDetail.vibeUnset')}</option>
                    <option value="quiet">{t('clubDetail.vibeQuiet')}</option>
                    <option value="coach">{t('clubDetail.vibeCoach')}</option>
                    <option value="supportive">{t('clubDetail.vibeSupportive')}</option>
                    <option value="playful">{t('clubDetail.vibePlayful')}</option>
                  </select>
                  <p className="club-detail-field-help">{t('clubDetail.vibeHelp')}</p>
                  <label className="club-detail-field-label">{t('clubDetail.whatCountsAsACheckIn')}</label>
                  <textarea
                    className="club-detail-edit-input club-detail-edit-textarea"
                    value={editCheckinCounts}
                    onChange={(e) => setEditCheckinCounts(e.target.value)}
                    maxLength={700}
                    rows={2}
                  />
                  <div className="club-detail-edit-buttons">
                    <button type="button" className="modal-button modal-button-primary" onClick={handleSaveContext} disabled={busy}>{t(busy ? 'common.saving' : 'common.save')}</button>
                  </div>
                </div>
              </details>
            </div>
          )}

          {error && <div className="modal-error">{error}</div>}

          {/* Actions */}
          <div className="club-detail-actions">
            {club.external_url && (
              <a className="modal-button modal-button-primary club-detail-action-link" href={club.external_url} target="_blank" rel="noreferrer">
                {club.external_url.includes('t.me') ? 'Open channel →' : 'Open link →'}
              </a>
            )}
            {telegramReady ? (
              <a className="modal-button modal-button-primary club-detail-action-link" href={club.telegram_invite_link} target="_blank" rel="noreferrer">{t('clubDetail.joinTelegram')}</a>
            ) : (
              <button type="button" className="modal-button modal-button-secondary" disabled>
                {club.telegram_status === 'not_connected' ? 'No Telegram group' : 'Telegram pending…'}
              </button>
            )}
            {botUsername && (
              <button type="button" className="modal-button modal-button-secondary" onClick={handleInvite}>{t('clubDetail.invite')}</button>
            )}
            <Button variant="danger" onClick={handleRemoveClub} disabled={busy}>
              {t(busy ? 'common.loading' : isAdmin ? 'clubDetail.removeClub' : 'clubDetail.leaveClub')}
            </Button>
          </div>

        </section>
      </div>
    </div>
  );
}
