import { useEffect, useState, type ReactNode } from 'react';
import { BookOpen, CalendarDays, ChevronDown, History, type LucideIcon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { apiClient, type MentorPlan } from '../api/client';
import type { PlanSession } from '../types';
import { formatDate, formatNumber } from '../i18n/format';
import './StudyAgenda.css';

type Session = MentorPlan['sessions'][number] & {
  promise_text?: string | null; promise_id?: string | null; content_id?: string | null;
};
type OnChange = (updated: PlanSession) => void;

function Steps({ item, onChange }: { item: Session; onChange?: OnChange }) {
  const { t } = useTranslation();
  const [pending, setPending] = useState<{ id: number; done: boolean }>();
  const [failed, setFailed] = useState(false);
  if (!item.checklist?.length) return null;
  async function toggle(id: number, done: boolean) {
    if (!onChange || pending) return;
    setPending({ id, done });
    setFailed(false);
    try {
      const updated = await apiClient.togglePlanChecklistItem(item.id, id, done);
      if (!updated.checklist.some(step => step.id === id && step.done === done)) throw new Error();
      onChange(updated);
    } catch {
      setFailed(true);
    } finally {
      setPending(undefined);
    }
  }
  return <div className="study-steps" aria-busy={!!pending}>
    {item.checklist.map(step => (
      <label key={step.id}>
        <input type="checkbox" checked={pending?.id === step.id ? pending.done : step.done} disabled={!!pending || !onChange}
          onChange={event => toggle(step.id, event.target.checked)} />
        <span dir="auto">{step.text}</span>
      </label>
    ))}
    {failed && <p role="alert">{t('sessionCompletion.saveFailed')}</p>}
  </div>;
}

function Fold({ icon: Icon, label, count, children }: {
  icon: LucideIcon; label: string; count: number; children: ReactNode;
}) {
  return (
    <details className="study-fold">
      <summary>
        <Icon size={18} aria-hidden />
        <strong>{label}</strong>
        <span>{formatNumber(count)}</span>
        <ChevronDown size={18} aria-hidden />
      </summary>
      {children}
    </details>
  );
}

export function StudyBooks({ count, children }: { count: number; children: ReactNode }) {
  const { t } = useTranslation();
  return <Fold icon={BookOpen} label={t('mentor.books')} count={count}>{children}</Fold>;
}

export function StudyAgenda({ sessions, timeZone, onChecklistChange }: {
  sessions: Session[]; timeZone?: string; onChecklistChange?: OnChange;
}) {
  const readOnly = !onChecklistChange;
  const { t, i18n } = useTranslation();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const refresh = () => setNow(new Date());
    const timer = window.setInterval(refresh, 60_000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);

  const key = new Intl.DateTimeFormat('sv-SE', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' });
  const today = key.format(now);
  const groups = new Map<string, Session[]>();
  const history: Session[] = [];
  const followUps: Session[] = [];
  const start = (item: Session) => item.planned_start ? Date.parse(item.planned_start) : Infinity;
  for (const item of [...sessions].sort((a, b) => start(a) - start(b))) {
    const date = item.planned_start && new Date(item.planned_start);
    const day = date && Number.isFinite(date.getTime()) ? key.format(date) : '';
    const standalone = item.standalone ?? (item.promise_id === null && !item.content_id && !item.planned_duration_min);
    if (standalone && item.checklist?.length && (!day || day <= today)
      && (item.status === 'planned' || (!readOnly && item.status === 'done'))) {
      followUps.push(item);
      continue;
    }
    if (item.status !== 'planned' || (day && day < today)) {
      if (readOnly) history.push(item);
      continue;
    }
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day)!.push(item);
  }
  const current = groups.get(today) ?? [];
  groups.delete(today);
  const laterCount = Array.from(groups.values()).reduce((sum, items) => sum + items.length, 0);
  const dateLabel = (value: string | Date) => (
    <span className="study-day">
      {formatDate(value, { timeZone, weekday: 'short', day: 'numeric', month: 'short' })}
      {i18n.resolvedLanguage === 'fa' && <bdi>{formatDate(value, { timeZone, day: 'numeric', month: 'short' }, 'en')}</bdi>}
    </span>
  );
  function row(item: Session, when: 'today' | 'later' | 'past' | 'followUp') {
    const minutes = item.planned_duration_min;
    const title = item.title || item.promise_text?.replace(/_/g, ' ') || t('sessionCompletion.session');
    const heading = (
      <span className="study-slot">
        <strong dir="auto">{title}</strong>
        {minutes ? <span>{minutes % 60 === 0
          ? t('studyAgenda.hours', { value: formatNumber(minutes / 60) })
          : t('mentor.minutes', { value: formatNumber(minutes) })}</span> : null}
      </span>
    );
    const time = item.planned_start && <time dateTime={item.planned_start}>
      {formatDate(item.planned_start, { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })}
    </time>;
    const notes = item.notes && <p dir="auto">{item.notes}</p>;
    const progress = !!item.checklist?.length && <bdi className="step-count" aria-live="polite">
      {formatNumber(item.checklist.filter(step => step.done).length)}/{formatNumber(item.checklist.length)}
    </bdi>;
    const steps = <Steps item={item} onChange={when === 'today' || when === 'followUp' ? onChecklistChange : undefined} />;
    if (when === 'followUp') {
      return <li key={item.id}>
        <div className="study-slot">{heading}{progress}</div>
        {notes}{steps}
      </li>;
    }
    if (when === 'today' && (!readOnly || notes || progress)) {
      return (
        <li key={item.id}>
          <details open={item === current[0]}>
            <summary>{heading}<span>{time}{progress}</span><ChevronDown size={16} aria-hidden /></summary>
            {notes}{steps}
            {!readOnly && <div className="study-actions">
              <Link to={`/plan-sessions/${item.id}/complete`} aria-label={`${t('studyAgenda.record')} · ${title}`}>
                {t('studyAgenda.record')}
              </Link>
            </div>}
          </details>
        </li>
      );
    }
    return (
      <li key={item.id}>
        {when === 'past' && item.planned_start && dateLabel(item.planned_start)}
        {heading}
        {notes}{steps}
        <div className="study-slot study-actions">
          {time}
          {when === 'past' && <span>{t(item.status === 'planned' ? 'studyAgenda.unconfirmed' : 'mentor.status.' + item.status)}</span>}
        </div>
      </li>
    );
  }
  if (!current.length && !groups.size && !history.length && !followUps.length) return null;
  return (
    <section className="study-agenda" aria-label={t('mentor.sessions')}>
      {current.length > 0 && <div className="study-today">
        <div className="study-slot"><h2>{t('studyAgenda.today')}</h2>{dateLabel(now)}</div>
        <ul>{current.map(item => row(item, 'today'))}</ul>
      </div>}
      {followUps.length > 0 && <ul className="study-followups">{followUps.map(item => row(item, 'followUp'))}</ul>}
      {groups.size > 0 &&
        <Fold icon={CalendarDays} label={t('studyAgenda.later')} count={laterCount}>
          {Array.from(groups, ([day, items]) => (
            <div key={day} className="study-date-group">
              {day ? dateLabel(items[0].planned_start!) : t('studyAgenda.undated')}
              <ul>{items.map(item => row(item, 'later'))}</ul>
            </div>
          ))}
        </Fold>}
      {history.length > 0 && <Fold icon={History} label={t('studyAgenda.history')} count={history.length}>
        <ul>{history.reverse().map(item => row(item, 'past'))}</ul>
      </Fold>}
    </section>
  );
}
