import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { apiClient, type MentorAccess, type MentorPlan } from '../api/client';
import { formatDate, formatNumber } from '../i18n/format';
import { StudyExamCalendar } from '../components/StudyExamCalendar';
import './mentor.css';

export function MentorPage() {
  const { learnerId } = useParams();
  const { t } = useTranslation();
  const [access, setAccess] = useState<MentorAccess>();
  const [plan, setPlan] = useState<{ learnerId: string; data: MentorPlan }>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const request = new AbortController();
    setError(false);
    if (learnerId) {
      apiClient.getMentorPlan(learnerId, request.signal).then(data => {
        if (!request.signal.aborted) setPlan({ learnerId, data });
      }).catch(() => { if (!request.signal.aborted) setError(true); });
    } else {
      apiClient.getMentorAccess(request.signal).then(setAccess)
        .catch(() => { if (!request.signal.aborted) setError(true); });
    }
    return () => request.abort();
  }, [learnerId]);

  const currentPlan = plan?.learnerId === learnerId ? plan?.data : undefined;

  async function revoke(mentorId: string) {
    if (!window.confirm(t('mentor.confirmRevoke'))) return;
    setBusy(true);
    try {
      await apiClient.revokeMentorAccess(mentorId);
      setAccess(await apiClient.getMentorAccess());
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dashboard app">
      <main className="app-shell-main-v2 dashboard-main mentor-page">
        {error ? <p role="alert">{t('mentor.unavailable')}</p> : learnerId ? (
          currentPlan ? <MentorPlanView plan={currentPlan} /> : <p role="status">{t('common.loading')}</p>
        ) : access ? (
          <>
            <section aria-label={t('mentor.plans')}>
              <div className="section-head"><h2>{t('mentor.plans')}</h2></div>
              {access.plans.length ? <ul className="plan-sessions-list">
                {access.plans.map(row => (
                  <li key={row.learner_id}>
                    <Link className="plan-session-row" to={`/mentor/${encodeURIComponent(row.learner_id)}`}>
                      <span>{row.title}</span><span className="plan-session-time">{row.name}</span>
                    </Link>
                  </li>
                ))}
              </ul> : <p>{t('mentor.empty')}</p>}
            </section>
            {access.shared_with.length ? (
              <section aria-label={t('mentor.sharedWith')}>
                <div className="section-head"><h2>{t('mentor.sharedWith')}</h2></div>
                <ul className="plan-sessions-list">
                  {access.shared_with.map(row => (
                    <li key={row.mentor_id} className="plan-session-row">
                      <span className="plan-session-info"><strong>{row.name || t('mentor.role')}</strong><span>{row.title}</span></span>
                      <button className="plan-session-btn" type="button" disabled={busy} onClick={() => void revoke(row.mentor_id)}>
                        {t('mentor.revoke')}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </>
        ) : <p role="status">{t('common.loading')}</p>}
      </main>
    </div>
  );
}

function MentorPlanView({ plan }: { plan: MentorPlan }) {
  const { t, i18n } = useTranslation();
  const hours = plan.books.reduce((total, book) => total + book.hours, 0);
  const count = plan.books.reduce((total, book) => total + book.session_count, 0);
  const time = (value: string) => formatDate(value, {
    timeZone: plan.timezone, weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  });
  const gregorian = (value: string) => formatDate(value, {
    timeZone: plan.timezone, day: 'numeric', month: 'short',
  }, 'en');
  const date = (value: string) => formatDate(`${value}T12:00:00Z`, { day: 'numeric', month: 'short', timeZone: 'UTC' });
  const number = (value: number) => formatNumber(value, { maximumFractionDigits: 2 });
  return (
    <>
      <Link to="/mentor">{t('mentor.plans')}</Link>
      <header className="overall mentor-summary">
        <div className="row"><h2 dir="auto">{plan.title}</h2><span className="label">{t('mentor.readOnly')}</span></div>
        <div className="row"><span>{plan.name}</span><strong>{t('mentor.total', { hours: number(hours), count: number(count) })}</strong></div>
      </header>
      {plan.exam_events?.length > 0 && <StudyExamCalendar events={plan.exam_events} />}
      <section>
        <div className="section-head"><h2>{t('mentor.sessions')}</h2><span className="meta">{plan.timezone}</span></div>
        {plan.sessions.length ? <ul className="plan-sessions-list">
          {plan.sessions.map(session => (
            <li className="plan-session-row" key={session.id}>
              <div className="plan-session-info">
                <strong dir="auto">{session.title}</strong>
                <span className="plan-session-time">
                  {[
                    session.planned_start && time(session.planned_start),
                    session.planned_duration_min && t('mentor.minutes', { value: number(session.planned_duration_min) }),
                    t(`mentor.status.${session.status}`),
                  ].filter(Boolean).join(' · ')}
                  {session.planned_start && i18n.resolvedLanguage === 'fa' &&
                    <> · <bdi>{gregorian(session.planned_start)}</bdi></>}
                </span>
                {session.notes && <span className="mentor-notes" dir="auto">{session.notes}</span>}
              </div>
            </li>
          ))}
        </ul> : <p>{t('mentor.noSessions')}</p>}
      </section>
      <section>
        <div className="section-head"><h2>{t('mentor.books')}</h2></div>
        <table className="mentor-books">
          <thead><tr><th scope="col">{t('mentor.book')}</th><th scope="col">{t('mentor.time')}</th><th scope="col">{t('mentor.lastStudy')}</th></tr></thead>
          <tbody>{plan.books.map(book => (
            <tr key={book.id}>
              <th scope="row" dir="auto">{book.title}</th>
              <td>{number(book.hours)}</td>
              <td>{book.last_studied ? date(book.last_studied) : '—'}</td>
            </tr>
          ))}</tbody>
        </table>
      </section>
    </>
  );
}
