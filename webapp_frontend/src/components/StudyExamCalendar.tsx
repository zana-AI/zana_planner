import { useEffect, useState } from 'react';
import { CalendarDays, ChevronDown, Flag } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { StudyExamEvent } from '../api/client';
import { formatDate, formatNumber } from '../i18n/format';
import './StudyExamCalendar.css';

const HOUR_MS = 60 * 60 * 1000;

function dateKey(date: Date, timeZone?: string) {
  return new Intl.DateTimeFormat('sv-SE', {
    year: 'numeric', month: '2-digit', day: '2-digit', timeZone,
  }).format(date);
}

function ExamDate({ value }: { value: string }) {
  const { i18n } = useTranslation();
  const options = { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' } as const;
  const date = `${value}T12:00:00Z`;
  return (
    <time className="study-exam-date" dateTime={value}>
      <span>{formatDate(date, options)}</span>
      {i18n.resolvedLanguage === 'fa' && <bdi>{formatDate(date, options, 'en')}</bdi>}
    </time>
  );
}

function Countdown({ event, now }: { event: StudyExamEvent; now: Date }) {
  const { t } = useTranslation();
  if (!event.countdown_at) return null;
  const hoursLeft = Math.max(0, Math.floor((Date.parse(event.countdown_at) - now.getTime()) / HOUR_MS));
  const days = formatNumber(Math.floor(hoursLeft / 24));
  const hours = formatNumber(hoursLeft % 24);
  return (
    <article className="study-exam-countdown">
      <div className="study-exam-countdown-meta">
        <h3><Flag size={17} aria-hidden="true" /><span dir="auto">{event.title}</span></h3>
        <ExamDate value={event.exam_date} />
      </div>
      <div className="study-exam-countdown-meta study-exam-countdown-timer">
        <strong role="timer">{t('studyExams.remaining', { days, hours })}</strong>
        <span>
          {t(`studyExams.status.${event.status}`)} · {formatDate(event.countdown_at, {
            hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
            timeZone: event.time_zone ?? undefined, timeZoneName: 'short',
          })}
        </span>
      </div>
    </article>
  );
}

export function StudyExamCalendar({ events }: { events: StudyExamEvent[] }) {
  const { t } = useTranslation();
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const refresh = () => setNow(new Date());
    const timer = window.setInterval(refresh, 30_000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);

  const activeCountdowns = events.filter(event => event.countdown_at && Date.parse(event.countdown_at) > now.getTime());
  const today = dateKey(now, events.find(event => event.time_zone)?.time_zone ?? undefined);
  const isUpcoming = (event: StudyExamEvent) =>
    event.exam_date >= today && event.status !== 'attended' && event.status !== 'absent';
  const upcoming = events.filter(isUpcoming);
  const past = events.filter(event => !isUpcoming(event)).reverse();
  const nextExam = upcoming.find(event => !event.countdown_at);
  return (
    <section className="study-exams" aria-label={t('studyExams.heading')}>
      {activeCountdowns.map(event => <Countdown key={event.event_key} event={event} now={now} />)}
      <details className="study-exam-list">
        <summary>
          <CalendarDays size={18} aria-hidden="true" />
          <span>
            <strong>{t('studyExams.heading')}</strong>
            {nextExam && <span className="study-exam-next">
              <span dir="auto">{nextExam.title}</span><ExamDate value={nextExam.exam_date} />
            </span>}
          </span>
          <ChevronDown className="study-exam-chevron" size={18} aria-hidden="true" />
        </summary>
        <table>
          <thead><tr>
            <th scope="col">{t('studyExams.heading')}</th>
            <th scope="col">{t('studyExams.date')}</th>
            <th scope="col">{t('studyExams.state')}</th>
          </tr></thead>
          <tbody>{[...upcoming, ...past].map(event => (
            <tr key={event.event_key}>
              <th scope="row" dir="auto">{event.title}</th>
              <td><ExamDate value={event.exam_date} /></td>
              <td>{t(`studyExams.status.${event.status}`)}</td>
            </tr>
          ))}</tbody>
        </table>
      </details>
    </section>
  );
}
