import { useTranslation } from 'react-i18next';
import { formatDate, formatNumber } from '../../i18n/format';
import { useEffect, useMemo, useState } from 'react';
import { apiClient } from '../../api/client';
import type { PlanSession, UpcomingPlanSession } from '../../types';
import { BottomSheet } from '../ui/BottomSheet';
import { Button } from '../ui/Button';

interface ScheduleSheetProps {
  open: boolean;
  promiseId: string;
  promiseText: string;
  weekDays: string[];
  onClose: () => void;
  onSuccess: (message: string) => void;
  /** When set, the sheet edits this session instead of creating a new one. */
  editSession?: PlanSession | null;
}

const TIME_SLOTS = ['07:00', '09:00', '12:00', '15:00', '18:00', '21:00'];
const DURATION_PRESETS = [15, 30, 45, 60, 90];
const DEFAULT_DURATION = 30;
const REMINDER_OPTIONS = [0, 5, 10, 30, 60];

function todayKey() {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-');
}

function formatDayLabel(dateKey: string, language: string) {
  const date = new Date(`${dateKey}T12:00:00`);
  return {
    dow: formatDate(date, { weekday: 'short' }, language),
    num: formatDate(date, { day: 'numeric' }, language),
  };
}

/** Split an ISO datetime into local {date: 'YYYY-MM-DD', time: 'HH:MM'} parts. */
function splitLocalDateTime(iso: string): { date: string; time: string } | null {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  const date = [
    dt.getFullYear(),
    String(dt.getMonth() + 1).padStart(2, '0'),
    String(dt.getDate()).padStart(2, '0'),
  ].join('-');
  const time = `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
  return { date, time };
}

export function ScheduleSheet({ open, promiseId, promiseText, weekDays, onClose, onSuccess, editSession }: ScheduleSheetProps) {
  const { t, i18n } = useTranslation();
  const [title, setTitle] = useState('');
  const [selectedDate, setSelectedDate] = useState(todayKey());
  const [selectedTime, setSelectedTime] = useState('09:00');
  const [duration, setDuration] = useState<number>(DEFAULT_DURATION);
  const [reminderEnabled, setReminderEnabled] = useState(true);
  const [reminderOffset, setReminderOffset] = useState('10');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [otherSessions, setOtherSessions] = useState<UpcomingPlanSession[]>([]);

  const selectableWeekDays = useMemo(() => weekDays.filter(day => day >= todayKey()), [weekDays]);
  const labels = useMemo(
    () => selectableWeekDays.map(day => formatDayLabel(day, i18n.language)),
    [selectableWeekDays, i18n.language],
  );

  const isEdit = !!editSession;

  useEffect(() => {
    if (!open) return;
    let active = true;
    apiClient.getUpcomingPlanSessions().then(sessions => {
      if (active) setOtherSessions(sessions);
    }).catch(() => {
      if (active) setOtherSessions([]);
    });
    if (editSession) {
      setTitle(editSession.title && editSession.title !== 'Planned session' ? editSession.title : '');
      const parts = editSession.planned_start ? splitLocalDateTime(editSession.planned_start) : null;
      setSelectedDate(parts?.date ?? todayKey());
      setSelectedTime(parts?.time ?? '09:00');
      setDuration(editSession.planned_duration_min && editSession.planned_duration_min > 0
        ? editSession.planned_duration_min
        : DEFAULT_DURATION);
      setReminderEnabled(editSession.reminder_enabled ?? true);
      setReminderOffset(String(editSession.reminder_offset_min ?? 10));
    } else {
      setTitle('');
      setSelectedDate(todayKey());
      setSelectedTime('09:00');
      setDuration(DEFAULT_DURATION);
      setReminderEnabled(true);
      setReminderOffset('10');
    }
    setError('');
    return () => { active = false; };
  }, [open, editSession]);

  const overlappingSession = useMemo(() => {
    const start = new Date(`${selectedDate}T${selectedTime}:00`).getTime();
    if (!Number.isFinite(start) || !Number.isFinite(duration) || duration <= 0) return null;
    const end = start + duration * 60_000;
    return otherSessions.find(session => {
      if (session.id === editSession?.id || !session.planned_start) return false;
      const otherStart = new Date(session.planned_start).getTime();
      const otherEnd = otherStart + (session.planned_duration_min || DEFAULT_DURATION) * 60_000;
      return Number.isFinite(otherStart) && start < otherEnd && otherStart < end;
    }) || null;
  }, [selectedDate, selectedTime, duration, otherSessions, editSession?.id]);

  const handleSubmit = async () => {
    if (!selectedDate || !selectedTime) return;
    if (!Number.isFinite(duration) || duration <= 0) {
      setError(t('schedule.durationMustBeGreaterThan0Minutes'));
      return;
    }
    setIsSubmitting(true);
    setError('');
    try {
      const plannedStart = new Date(`${selectedDate}T${selectedTime}:00`).toISOString();
      const payload = {
        title: title.trim() || 'Planned session',
        planned_start: plannedStart,
        planned_duration_min: duration,
        reminder_enabled: reminderEnabled,
        reminder_offset_min: Number(reminderOffset),
      };
      if (editSession) {
        await apiClient.updatePlanSession(editSession.id, payload);
        onSuccess(t('schedule.sessionUpdated'));
      } else {
        await apiClient.createPlanSession(promiseId, payload);
        onSuccess(t('schedule.sessionScheduled'));
      }
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('schedule.saveFailed'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <BottomSheet open={open} onClose={onClose} title={t(isEdit ? 'schedule.editSession' : 'schedule.createSession')} subtitle={promiseText}>
      <p className="ds-caption">{t('planSessions.titleOptional')}</p>
      <input
        type="text"
        className="sched-title-input"
        placeholder={t('schedule.plannedSession')}
        value={title}
        onChange={(event) => setTitle(event.target.value)}
        maxLength={120}
      />

      <p className="ds-caption" style={{ marginTop: 12 }}>{t('schedule.date')}</p>
      <input
        type="date"
        className="sched-single-input"
        value={selectedDate}
        min={todayKey()}
        onChange={(event) => setSelectedDate(event.target.value)}
      />
      {labels.length > 0 ? (
        <div className="sched-grid" style={{ marginTop: 8 }}>
          {labels.map((label, index) => (
            <button
              key={selectableWeekDays[index]}
              type="button"
              className={`sched-day${selectedDate === selectableWeekDays[index] ? ' is-active' : ''}`}
              onClick={() => setSelectedDate(selectableWeekDays[index])}
            >
              <span>{label.dow}</span>
              <span className="num">{label.num}</span>
            </button>
          ))}
        </div>
      ) : null}

      <p className="ds-caption" style={{ marginTop: 12 }}>{t('schedule.time')}</p>
      <input
        type="time"
        className="sched-single-input"
        value={selectedTime}
        onChange={(event) => setSelectedTime(event.target.value)}
      />
      <div className="sched-chip-row" style={{ marginTop: 8 }}>
        {TIME_SLOTS.map((slot) => (
          <button
            key={slot}
            type="button"
            className={`sched-chip${selectedTime === slot ? ' is-active' : ''}`}
            onClick={() => setSelectedTime(slot)}
          >
            <bdi>{slot.split(':').map(part => formatNumber(Number(part), { minimumIntegerDigits: 2 })).join(':')}</bdi>
          </button>
        ))}
      </div>

      <p className="ds-caption" style={{ marginTop: 12 }}>{t('schedule.duration')}</p>
      <div className="sched-chip-row">
        {DURATION_PRESETS.map((preset) => (
          <button
            key={preset}
            type="button"
            className={`sched-chip${duration === preset ? ' is-active' : ''}`}
            onClick={() => setDuration(preset)}
          >
            {t('schedule.presetMinutes', { count: preset })}
          </button>
        ))}
        <input
          type="number"
          className="sched-chip-input"
          min={1}
          step={5}
          placeholder={t('schedule.custom')}
          value={DURATION_PRESETS.includes(duration) ? '' : String(duration)}
          onChange={(event) => {
            const next = Number(event.target.value);
            if (Number.isFinite(next) && next > 0) setDuration(next);
            else if (event.target.value === '') setDuration(DEFAULT_DURATION);
          }}
          aria-label={t('schedule.customDurationInMinutes')}
        />
      </div>

      {overlappingSession && <p className="ds-caption" role="status" style={{ color: 'var(--warning, #fbbf24)', marginTop: 8 }}>
        {t('schedule.overlapWarning', { title: overlappingSession.title || overlappingSession.promise_text || t('schedule.plannedSession') })}
      </p>}

      <div className="sched-reminder-row" style={{ marginTop: 12 }}>
        <label>
          <input
            type="checkbox"
            checked={reminderEnabled}
            onChange={(event) => setReminderEnabled(event.target.checked)}
          />{t('schedule.reminder')}</label>
        <select
          value={reminderOffset}
          disabled={!reminderEnabled}
          onChange={(event) => setReminderOffset(event.target.value)}
        >
          {REMINDER_OPTIONS.map(minutes => (
            <option key={minutes} value={minutes}>
              {minutes > 0 ? t('schedule.reminderBefore', { count: minutes }) : t('schedule.reminderAtStart')}
            </option>
          ))}
        </select>
      </div>
      {error ? <p className="ds-caption" style={{ color: 'var(--bad-500)', marginTop: 8 }}>{error}</p> : null}
      <Button variant="primary" fullWidth onClick={handleSubmit} disabled={isSubmitting} style={{ marginTop: 16 }}>
        {t(isSubmitting ? 'common.saving' : isEdit ? 'common.saveChanges' : 'schedule.createSession')}
      </Button>
    </BottomSheet>
  );
}
