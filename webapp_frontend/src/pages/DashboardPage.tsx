import { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import { ChevronLeft, ChevronRight, Play, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { formatDateRange, formatNumber } from '../i18n/format';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useTelegramWebApp, getDevInitData } from '../hooks/useTelegramWebApp';
import { apiClient, ApiError, type StudyExamEvent } from '../api/client';
import { StudyExamCalendar } from '../components/StudyExamCalendar';
import { StudyAgenda, StudyBooks } from '../components/StudyAgenda';
import { WeeklyReport } from '../components/WeeklyReport';
import { LearningStart } from '../components/LearningStart';
import type { RoutineDraft } from '../utils/learningActions';
import { FocusBar } from '../components/FocusBar';
import { CreatePromiseModal } from '../components/CreatePromiseModal';
import { CheckinSheet } from '../components/sheets/CheckinSheet';
import { EditPromiseSheet } from '../components/sheets/EditPromiseSheet';
import { FocusSheet } from '../components/sheets/FocusSheet';
import { LogTimeSheet } from '../components/sheets/LogTimeSheet';
import { PlaySheet } from '../components/sheets/PlaySheet';
import { PromiseDetailSheet } from '../components/sheets/PromiseDetailSheet';
import { ScheduleSheet } from '../components/sheets/ScheduleSheet';
import { Toast } from '../components/ui/Toast';
import { ConfirmActionSheet } from '../components/ui/ConfirmActionSheet';
import { Badge } from '../components/ui/Badge';
import { useToast } from '../hooks/useToast';
import { formatPromiseText } from '../utils/activityFormat';
import { getMockWeeklyReport, shouldUseLocalMockData } from '../api/mockData';
import type { PromiseData, WeeklyReportData, UpcomingPlanSession } from '../types';
import './explore.css';

type ActivePromise = { id: string; data: PromiseData };
type PromiseConfirmation =
  | { kind: 'suspend'; promise: ActivePromise }
  | { kind: 'resume'; id: string; text: string };

function normalizeDateKey(date?: string): string {
  return (date || '').split(/[T\s]/)[0];
}

function toLocalDateKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function getWeekDays(weekStart: string): string[] {
  const [year, month, day] = weekStart.split('-').map(Number);
  const start = new Date(year, month - 1, day);
  const days: string[] = [];
  for (let i = 0; i < 7; i += 1) {
    const date = new Date(start);
    date.setDate(start.getDate() + i);
    days.push(`${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`);
  }
  return days;
}

export function DashboardPage() {
  const { t, i18n } = useTranslation();
  // Re-derive locale-formatted strings when the language changes.
  const i18nLanguage = i18n.language;
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { initData, isReady, hapticFeedback } = useTelegramWebApp();
  const [reportData, setReportData] = useState<WeeklyReportData | null>(null);
  const [suspendedPromises, setSuspendedPromises] = useState<Array<{ id: string; text: string; suspended_at_utc: string }>>([]);
  const [promiseConfirmation, setPromiseConfirmation] = useState<PromiseConfirmation | null>(null);
  const [promiseActionBusy, setPromiseActionBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>('');
  // Single source of truth: derive ref_time from URL
  const currentRefTime = searchParams.get('ref_time') || undefined;
  const [showCreatePromiseModal, setShowCreatePromiseModal] = useState(false);
  const [routineDraft, setRoutineDraft] = useState<RoutineDraft>();
  const [detailPromise, setDetailPromise] = useState<ActivePromise | null>(null);
  const [editPromise, setEditPromise] = useState<ActivePromise | null>(null);
  const [logPromise, setLogPromise] = useState<ActivePromise | null>(null);
  const [checkinPromise, setCheckinPromise] = useState<ActivePromise | null>(null);
  const [schedulePromise, setSchedulePromise] = useState<ActivePromise | null>(null);
  const [playOpen, setPlayOpen] = useState(false);
  const [focusPromise, setFocusPromise] = useState<ActivePromise | null>(null);
  const [showOlderPromises, setShowOlderPromises] = useState(false);
  // Today's planned sessions grouped by promise id, rendered inside each promise card.
  const [sessionsByPromise, setSessionsByPromise] = useState<Record<string, UpcomingPlanSession[]>>({});
  // Sessions filed under no promise — planning a video no longer requires one
  // (migration 037), and these would otherwise be dropped on the floor here.
  const [unfiledSessions, setUnfiledSessions] = useState<UpcomingPlanSession[]>([]);
  const [examEvents, setExamEvents] = useState<StudyExamEvent[]>([]);
  const { message: toastMessage, showToast } = useToast();
  const abortRef = useRef<AbortController | null>(null);
  const allowLocalMockData = shouldUseLocalMockData();
  const isLocalMockSession = allowLocalMockData && !(initData || getDevInitData() || localStorage.getItem('telegram_auth_token'));

  // Get current week's Monday for comparison
  const getCurrentWeekMonday = useCallback(() => {
    const today = new Date();
    const day = today.getDay();
    const diff = today.getDate() - day + (day === 0 ? -6 : 1); // Adjust when day is Sunday
    const monday = new Date(today.setDate(diff));
    monday.setHours(0, 0, 0, 0);
    return monday.toISOString().split('T')[0] + 'T00:00:00';
  }, []);

  // Check if current week is the selected week
  const isCurrentWeek = useMemo(() => {
    if (!currentRefTime) return true;
    const currentWeekMonday = getCurrentWeekMonday();
    // Compare just the date part (YYYY-MM-DD)
    return currentRefTime.split('T')[0] === currentWeekMonday.split('T')[0];
  }, [currentRefTime, getCurrentWeekMonday]);

  // Format week range for display
  const weekRangeDisplay = useMemo(() => {
    if (!reportData) return '';
    const start = new Date(reportData.week_start);
    const end = new Date(reportData.week_end);
    // Locale-aware: Jalali + Persian digits under `fa`, Gregorian under `en`.
    return formatDateRange(start, end, { year: 'numeric', month: 'short', day: 'numeric' });
  }, [reportData, i18nLanguage]);

  const fetchReport = useCallback(async (
    authData: string,
    refTime?: string,
    signal?: AbortSignal
  ) => {
    setLoading(true);
    setError('');

    try {
      if (authData) {
        apiClient.setInitData(authData);
      }
      if (!authData && !localStorage.getItem('telegram_auth_token') && allowLocalMockData) {
        setReportData(getMockWeeklyReport(refTime));
        return;
      }
      const data = await apiClient.getWeeklyReport(refTime, signal);
      if (signal?.aborted) return;
      setReportData(data);
      try {
        const suspended = await apiClient.listSuspendedPromises();
        if (!signal?.aborted) setSuspendedPromises(suspended);
      } catch (suspendedError) {
        console.error('Failed to load suspended promises:', suspendedError);
      }
      hapticFeedback('success');
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return;
      console.error('Failed to fetch report:', err);

      if (err instanceof ApiError) {
        if (err.status === 401) {
          apiClient.clearAuth();
          window.dispatchEvent(new Event('logout'));
          if (allowLocalMockData) {
            setReportData(getMockWeeklyReport(refTime));
          } else {
            setError(t('dashboard.authFailed'));
            navigate('/', { replace: true });
          }
        } else {
          if (allowLocalMockData) {
            setReportData(getMockWeeklyReport(refTime));
          } else {
            setError(err.message);
          }
        }
      } else {
        if (allowLocalMockData) {
          setReportData(getMockWeeklyReport(refTime));
        } else {
          setError(t('dashboard.loadFailed'));
        }
      }
      hapticFeedback('error');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [allowLocalMockData, hapticFeedback, navigate]);

  useEffect(() => {
    if (!isReady) return;

    const authData = initData || getDevInitData();
    const token = localStorage.getItem('telegram_auth_token');

    if (!authData && !token && !allowLocalMockData) {
      navigate('/', { replace: true });
      return;
    }

    if (authData) {
      apiClient.setInitData(authData);
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    fetchReport(authData || '', currentRefTime, controller.signal);

    return () => {
      controller.abort();
    };
  }, [allowLocalMockData, isReady, initData, navigate, fetchReport, currentRefTime]);

  useEffect(() => {
    if (!isReady || isLocalMockSession) return;
    if (!initData && !getDevInitData() && !localStorage.getItem('telegram_auth_token')) return;
    const controller = new AbortController();
    apiClient.getStudyExamEvents(controller.signal).then(events => {
      if (!controller.signal.aborted) setExamEvents(events);
    }).catch(err => {
      if (!controller.signal.aborted) console.error('Failed to load study exams:', err);
    });
    return () => controller.abort();
  }, [isReady, isLocalMockSession, initData]);

  useEffect(() => {
    setShowOlderPromises(false);
  }, [reportData?.week_start]);

  // Filter data into promises (recurring, non-budget), tasks (one-time, non-budget), and distractions (budget templates)
  // IMPORTANT: This hook must be called before any conditional returns
  const { promisesData, olderPromisesData, tasksData, distractionsPromisesData, currentReportData } = useMemo(() => {
    if (!reportData) {
      return { promisesData: null, olderPromisesData: null, tasksData: null, distractionsPromisesData: null, currentReportData: null };
    }

    const promises: Record<string, typeof reportData.promises[string]> = {};
    const olderPromises: Record<string, typeof reportData.promises[string]> = {};
    const tasks: Record<string, typeof reportData.promises[string]> = {};
    const distractions: Record<string, typeof reportData.promises[string]> = {};
    const currentPromises: Record<string, typeof reportData.promises[string]> = {};
    let promisesTotalPromised = 0;
    let promisesTotalSpent = 0;
    let olderPromisesTotalPromised = 0;
    let olderPromisesTotalSpent = 0;
    let tasksTotalPromised = 0;
    let tasksTotalSpent = 0;
    let distractionsTotalPromised = 0;
    let distractionsTotalSpent = 0;
    let currentTotalPromised = 0;
    let currentTotalSpent = 0;

    const todayKey = toLocalDateKey(new Date());
    const olderCutoff = isCurrentWeek ? todayKey : reportData.week_start;

    const addToCurrentReport = (id: string, promiseData: typeof reportData.promises[string]) => {
      currentPromises[id] = promiseData;
      currentTotalPromised += promiseData.hours_promised || 0;
      currentTotalSpent += promiseData.hours_spent || 0;
    };

    for (const [id, promiseData] of Object.entries(reportData.promises)) {
      const endDate = normalizeDateKey(promiseData.end_date);
      const isOlderPromise = !!endDate && endDate < olderCutoff;

      if (isOlderPromise && promiseData.template_kind !== 'budget') {
        olderPromises[id] = promiseData;
        olderPromisesTotalPromised += promiseData.hours_promised || 0;
        olderPromisesTotalSpent += promiseData.hours_spent || 0;
        continue;
      }

      // Budget templates (distractions) - separate from regular promises
      if (promiseData.template_kind === 'budget') {
        distractions[id] = promiseData;
        distractionsTotalPromised += promiseData.hours_promised || 0;
        distractionsTotalSpent += promiseData.hours_spent || 0;
        addToCurrentReport(id, promiseData);
      } else if (promiseData.recurring === true) {
        // Recurring promises (recurring === true, non-budget)
        promises[id] = promiseData;
        promisesTotalPromised += promiseData.hours_promised || 0;
        promisesTotalSpent += promiseData.hours_spent || 0;
        addToCurrentReport(id, promiseData);
      } else {
        // One-time tasks (recurring === false or undefined, non-budget)
        tasks[id] = promiseData;
        tasksTotalPromised += promiseData.hours_promised || 0;
        tasksTotalSpent += promiseData.hours_spent || 0;
        addToCurrentReport(id, promiseData);
      }
    }

    return {
      promisesData: promisesTotalPromised > 0 || Object.keys(promises).length > 0 ? {
        ...reportData,
        promises,
        total_promised: promisesTotalPromised,
        total_spent: promisesTotalSpent,
      } : null,
      olderPromisesData: olderPromisesTotalPromised > 0 || Object.keys(olderPromises).length > 0 ? {
        ...reportData,
        promises: olderPromises,
        total_promised: olderPromisesTotalPromised,
        total_spent: olderPromisesTotalSpent,
      } : null,
      tasksData: tasksTotalPromised > 0 || Object.keys(tasks).length > 0 ? {
        ...reportData,
        promises: tasks,
        total_promised: tasksTotalPromised,
        total_spent: tasksTotalSpent,
      } : null,
      distractionsPromisesData: distractionsTotalPromised > 0 || Object.keys(distractions).length > 0 ? {
        ...reportData,
        promises: distractions,
        total_promised: distractionsTotalPromised,
        total_spent: distractionsTotalSpent,
      } : null,
      currentReportData: currentTotalPromised > 0 || Object.keys(currentPromises).length > 0 ? {
        ...reportData,
        promises: currentPromises,
        total_promised: currentTotalPromised,
        total_spent: currentTotalSpent,
      } : null,
    };
  }, [isCurrentWeek, reportData]);

  const handleRefresh = useCallback(() => {
    const authData = initData || getDevInitData();
    fetchReport(authData || '', currentRefTime);
  }, [initData, fetchReport, currentRefTime]);

  const overallProgress = useMemo(() => {
    if (!currentReportData) {
      return { cappedTotal: 0, cappedPct: 0, spentPct: 0 };
    }

    const cappedTotal = Object.values(currentReportData.promises).reduce((sum, promiseData) => {
      const achieved = promiseData.achieved_value ?? promiseData.hours_spent;
      const target = promiseData.target_value ?? promiseData.hours_promised;
      return sum + Math.min(Math.max(achieved, 0), Math.max(target, 0));
    }, 0);

    const totalPromised = currentReportData.total_promised;
    return {
      cappedTotal,
      cappedPct: totalPromised > 0 ? Math.min((cappedTotal / totalPromised) * 100, 100) : 0,
      spentPct: totalPromised > 0 ? Math.min((currentReportData.total_spent / totalPromised) * 100, 100) : 0,
    };
  }, [currentReportData]);

  const handlePreviousWeek = useCallback(() => {
    if (!reportData) return;
    const currentStart = new Date(reportData.week_start);
    const previousMonday = new Date(currentStart);
    previousMonday.setDate(previousMonday.getDate() - 7);
    const newParams = new URLSearchParams(searchParams);
    newParams.set('ref_time', previousMonday.toISOString());
    setSearchParams(newParams, { replace: true });
  }, [reportData, searchParams, setSearchParams]);

  const handleNextWeek = useCallback(() => {
    if (!reportData || isCurrentWeek) return;
    const currentStart = new Date(reportData.week_start);
    const nextMonday = new Date(currentStart);
    nextMonday.setDate(nextMonday.getDate() + 7);
    const currentWeekMonday = new Date(getCurrentWeekMonday());
    const newParams = new URLSearchParams(searchParams);
    if (nextMonday >= currentWeekMonday) {
      newParams.delete('ref_time');
    } else {
      newParams.set('ref_time', nextMonday.toISOString());
    }
    setSearchParams(newParams, { replace: true });
  }, [reportData, isCurrentWeek, searchParams, setSearchParams, getCurrentWeekMonday]);

  const weekDays = useMemo(() => (reportData ? getWeekDays(reportData.week_start) : []), [reportData]);

  const promiseCount = promisesData ? Object.keys(promisesData.promises).length : 0;
  const olderPromiseCount = olderPromisesData ? Object.keys(olderPromisesData.promises).length : 0;
  const taskCount = tasksData ? Object.keys(tasksData.promises).length : 0;
  const distractionCount = distractionsPromisesData
    ? Object.keys(distractionsPromisesData.promises).length
    : 0;

  // Play reads the same report My Week renders, so the launcher can never show
  // a promise the page below it disagrees about. It decides which of those are
  // actionable itself — see PlaySheet.
  const playPromises = useMemo(() => {
    if (!currentReportData) return [] as ActivePromise[];
    return Object.entries(currentReportData.promises).map(([id, data]) => ({ id, data }));
  }, [currentReportData]);

  const handleOpenDetail = useCallback((id: string, data: PromiseData) => {
    setDetailPromise({ id, data });
  }, []);

  // Fetch today's planned sessions once and group them by promise id, so each
  // promise card can render its own tasks nested underneath. Refetches whenever
  // the report refreshes (e.g. after logging a session).
  useEffect(() => {
    if (!isCurrentWeek || isLocalMockSession) {
      setSessionsByPromise({});
      setUnfiledSessions([]);
      return;
    }
    let cancelled = false;
    apiClient.getUpcomingPlanSessions()
      .then(sessions => {
        if (cancelled) return;
        const grouped: Record<string, UpcomingPlanSession[]> = {};
        const unfiled: UpcomingPlanSession[] = [];
        for (const s of sessions) {
          if (s.promise_id) (grouped[s.promise_id] ??= []).push(s);
          else if (s.planned_start || (!s.content_id && !s.planned_duration_min && s.checklist?.length)) unfiled.push(s);
        }
        setSessionsByPromise(grouped);
        setUnfiledSessions(unfiled);
      })
      .catch(() => {
        if (cancelled) return;
        setSessionsByPromise({});
        setUnfiledSessions([]);
      });
    return () => { cancelled = true; };
  }, [reportData, isCurrentWeek, isLocalMockSession]);

  // Deep link from Telegram DM: /dashboard?promise=<id> opens the promise detail sheet.
  const openPromiseId = searchParams.get('promise');
  useEffect(() => {
    if (!openPromiseId || !reportData) return;
    const promiseData =
      reportData.promises[openPromiseId]
      ?? olderPromisesData?.promises[openPromiseId];
    if (!promiseData) return;
    setDetailPromise({ id: openPromiseId, data: promiseData });
    const next = new URLSearchParams(searchParams);
    next.delete('promise');
    setSearchParams(next, { replace: true });
  }, [openPromiseId, reportData, olderPromisesData, searchParams, setSearchParams]);

  // Keep the open detail sheet in sync with refreshed report data, so logging
  // a session updates its badge/grids live instead of showing a stale snapshot.
  useEffect(() => {
    setDetailPromise((current) => {
      if (!current || !reportData) return current;
      const fresh = reportData.promises[current.id];
      if (!fresh || fresh === current.data) return current;
      return { id: current.id, data: fresh };
    });
  }, [reportData]);

  const handleSheetSuccess = useCallback((message: string) => {
    showToast(message);
    handleRefresh();
  }, [handleRefresh, showToast]);

  const handleEditSuccess = useCallback((result: { updates?: Partial<PromiseData>; deleted?: boolean; message: string }) => {
    showToast(result.message);

    if (!isLocalMockSession) {
      handleRefresh();
      return;
    }

    setReportData((current) => {
      if (!current || !editPromise) return current;
      const promises = { ...current.promises };
      if (result.deleted) {
        delete promises[editPromise.id];
      } else if (result.updates) {
        promises[editPromise.id] = {
          ...promises[editPromise.id],
          ...result.updates,
        };
      }

      const totals = Object.values(promises).reduce(
        (acc, promiseData) => ({
          total_promised: acc.total_promised + (promiseData.target_value ?? promiseData.hours_promised ?? 0),
          total_spent: acc.total_spent + (promiseData.achieved_value ?? promiseData.hours_spent ?? 0),
        }),
        { total_promised: 0, total_spent: 0 },
      );

      return {
        ...current,
        ...totals,
        promises,
      };
    });
  }, [editPromise, handleRefresh, isLocalMockSession, showToast]);

  // Loading state - must come after all hooks
  if (!isReady || loading) {
    return (
      <div className="app">
        <div className="loading">
          <div className="loading-spinner" />
          <div className="loading-text">{t('dashboard.loadingWorkspace')}</div>
        </div>
      </div>
    );
  }

  // Error state
  if (error && !loading) {
    return (
      <div className="app">
        <div className="error">
          <div className="error-icon">!</div>
          <h1 className="error-title">{t('common.somethingWentWrong')}</h1>
          <p className="error-message">{error}</p>
          <button className="retry-button" onClick={handleRefresh}>
            {t('common.tryAgain')}
          </button>
        </div>
      </div>
    );
  }

  
  // Determine if user is authenticated
  const isAuthenticated = !!(initData || getDevInitData() || localStorage.getItem('telegram_auth_token') || allowLocalMockData);
  const studyMode = examEvents.length > 0;
  const datedSessions = unfiledSessions.filter(session => session.planned_start);
  const showLearningStart = !studyMode && isCurrentWeek && promiseCount + taskCount + distractionCount === 0 && datedSessions.length === 0;
  const shouldShowOlderPromises = !!olderPromisesData && (showOlderPromises || promiseCount === 0);

  const promiseReport = promisesData && (
    <WeeklyReport
      data={promisesData}
      onRefresh={handleRefresh}
      hideHeader
      hideProgress
      useV2Cards
      sessionsByPromise={sessionsByPromise}
      onOpenDetail={handleOpenDetail}
    />
  );

  return (
    <div className="dashboard app">
      <main className="app-shell-main-v2 dashboard-main">
        {studyMode && isCurrentWeek && <StudyAgenda
          sessions={[...Object.values(sessionsByPromise).flat(), ...unfiledSessions]}
          timeZone={examEvents.find(event => event.time_zone)?.time_zone ?? undefined}
          onChecklistChange={updated => {
            const sync = (session: UpcomingPlanSession) => session.id === updated.id
              ? { ...session, checklist: updated.checklist, status: updated.status } : session;
            setUnfiledSessions(previous => previous.map(sync));
            setSessionsByPromise(previous => Object.fromEntries(
              Object.entries(previous).map(([id, sessions]) => [id, sessions.map(sync)]),
            ));
          }}
        />}
        {studyMode && <StudyExamCalendar events={examEvents} />}
        <div className="week-strip">
          <button
            type="button"
            onClick={handlePreviousWeek}
            disabled={loading}
            aria-label={t('dashboard.previousWeek')}
          >
            <ChevronLeft size={16} aria-hidden className="icon-directional" />
          </button>
          <div className="range">{weekRangeDisplay || t('common.loading')}</div>
          <button
            type="button"
            onClick={handleNextWeek}
            disabled={loading || isCurrentWeek}
            aria-label={t('dashboard.nextWeek')}
          >
            <ChevronRight size={16} aria-hidden className="icon-directional" />
          </button>
        </div>

        {showLearningStart && <LearningStart onCreateRoutine={draft => { setRoutineDraft(draft); setShowCreatePromiseModal(true); }} />}

        {currentReportData && currentReportData.total_promised > 0 && (
          <div className="overall">
            <div className="row">
              <span className="label">{t('dashboard.overallProgress')}</span>
              <span className="sub">
                {t('dashboard.hoursOfHours', { spent: formatNumber(overallProgress.cappedTotal, { minimumFractionDigits: 1, maximumFractionDigits: 1 }), promised: formatNumber(currentReportData.total_promised, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) })}
              </span>
            </div>
            <div className="row overall-actions">
              <span className="value">{formatNumber(Math.round(overallProgress.cappedPct))}%</span>
              {/* One launcher for everything. Focus used to have its own button
                  here; it is now one of the actions Play offers, so there is a
                  single answer to "what do I do now?". */}
              {playPromises.length > 0 ? (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => setPlayOpen(true)}
                >
                  <Play size={14} aria-hidden />
                  {t('dashboard.play')}
                </button>
              ) : null}
            </div>
            <div className="track" aria-hidden="true">
              <div className="fill" style={{ width: `${overallProgress.cappedPct}%` }} />
            </div>
          </div>
        )}

        {!studyMode && datedSessions.length > 0 && (
          <section className="next-up">
            <div className="section-head">
              <h2>{t('dashboard.nextUp')}</h2>
              <span className="meta">{t('dashboard.nextUpHint')}</span>
            </div>
            <div className="next-up-list">
              {datedSessions.map((session) => (
                <button
                  key={session.id}
                  type="button"
                  className="next-up-item"
                  onClick={() => navigate('/my-contents')}
                >
                  <span className="next-up-when">
                    {new Date(session.planned_start!).toLocaleString(i18n.language, {
                      weekday: 'short',
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                  </span>
                  <span className="next-up-title" dir="auto">
                    {session.title || t('content.untitled')}
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}

        {promisesData && (
          <>
            {studyMode ? <StudyBooks count={promiseCount}>{promiseReport}</StudyBooks> : (
              <>
                <div className="section-head">
                  <h2>{t('dashboard.promises')}</h2>
                  <span className="meta">
                    {promiseCount > 0 ? t('dashboard.activeCount', { count: promiseCount }) : t('common.noneYet')}
                  </span>
                </div>
                {promiseReport}
              </>
            )}
            {olderPromiseCount > 0 ? (
              <button
                type="button"
                className={`older-promises-toggle${showOlderPromises ? ' is-open' : ''}`}
                onClick={() => setShowOlderPromises((value) => !value)}
              >
                <span>{showOlderPromises ? t('dashboard.hideOlderPromises') : t('dashboard.showOlderPromises', { count: olderPromiseCount })}</span>
              </button>
            ) : null}
          </>
        )}

        {shouldShowOlderPromises && olderPromisesData ? (
          <>
            <div className="section-head section-head--older">
              <h2>{t('dashboard.olderPromises')}</h2>
              <span className="meta">{olderPromiseCount} ended</span>
            </div>
            <WeeklyReport
              data={olderPromisesData}
              onRefresh={handleRefresh}
              hideHeader
              hideProgress
              useV2Cards
              sessionsByPromise={sessionsByPromise}
              onOpenDetail={handleOpenDetail}
            />
          </>
        ) : null}

        {isCurrentWeek && suspendedPromises.length > 0 && (
          <section className="suspended-promises" aria-label={t('dashboard.suspendedPromises')}>
            <div className="weekly-report">
              <div className="list">
                {suspendedPromises.map((promise) => (
                  <article className="pcard pcard-suspended" key={promise.id}>
                    <div className="top">
                      <div className="title">
                        <span dir="auto">{formatPromiseText(promise.text)}</span>
                        <span className="pid" dir="ltr">#{promise.id}</span>
                      </div>
                      <Badge variant="neutral" showDot>{t('promise.suspendedStatus')}</Badge>
                    </div>
                    <div className="pcard-suspended-actions">
                      <button
                        type="button"
                        disabled={promiseActionBusy}
                        aria-label={`${t('promise.resume')} ${formatPromiseText(promise.text)}`}
                        onClick={() => setPromiseConfirmation({ kind: 'resume', id: promise.id, text: promise.text })}
                      >{t('promise.resume')}</button>
                    </div>
                  </article>
                ))}
              </div>
            </div>
          </section>
        )}

        {tasksData && (
          <>
            <div className="section-head">
              <h2>{t('dashboard.oneTimeTasks')}</h2>
              <span className="meta">{t('dashboard.tasksThisWeek', { count: taskCount })}</span>
            </div>
            <WeeklyReport
              data={tasksData}
              onRefresh={handleRefresh}
              hideHeader
              hideProgress
              useV2Cards
              sessionsByPromise={sessionsByPromise}
              onOpenDetail={handleOpenDetail}
            />
          </>
        )}

        {distractionsPromisesData && (
          <>
            <div className="section-head">
              <h2>{t('dashboard.distractions')}</h2>
              <span className="meta">{t('dashboard.stayUnderBudget')}</span>
            </div>
            <WeeklyReport
              data={distractionsPromisesData}
              onRefresh={handleRefresh}
              hideHeader
              hideProgress
              useV2Cards
              sessionsByPromise={sessionsByPromise}
              onOpenDetail={handleOpenDetail}
            />
          </>
        )}

        {!loading && !isCurrentWeek && !promisesData && !olderPromisesData && !tasksData && !distractionsPromisesData && (
          <div className="empty-state">
            <h2 className="empty-title">{t('dashboard.emptyTitle')}</h2>
            <p className="empty-subtitle">
              {t('dashboard.emptySubtitle')}
            </p>
            <button type="button" className="btn btn-primary" onClick={() => navigate('/explore')}>
              {t('dashboard.explorePromiseLibrary')}
            </button>
          </div>
        )}
      </main>

      {showCreatePromiseModal && (
        <CreatePromiseModal
          initialValues={routineDraft}
          onClose={() => setShowCreatePromiseModal(false)}
          onSuccess={() => {
            hapticFeedback('success');
            handleRefresh();
          }}
        />
      )}

      {isCurrentWeek && !showLearningStart ? (
        <button type="button" className="fab" aria-label={t('dashboard.createPromise')} onClick={() => { setRoutineDraft(undefined); setShowCreatePromiseModal(true); }}>
          <Plus size={22} />
        </button>
      ) : null}

      {detailPromise ? (
        <PromiseDetailSheet
          open
          promiseId={detailPromise.id}
          data={detailPromise.data}
          weekDays={weekDays}
          onClose={() => setDetailPromise(null)}
          onLogTime={() => {
            setLogPromise(detailPromise);
            setDetailPromise(null);
          }}
          onCheckin={() => {
            setCheckinPromise(detailPromise);
            setDetailPromise(null);
          }}
          onSchedule={() => {
            setSchedulePromise(detailPromise);
            setDetailPromise(null);
          }}
          onFocus={() => {
            setFocusPromise(detailPromise);
            setDetailPromise(null);
          }}
          onEdit={() => {
            setEditPromise(detailPromise);
            setDetailPromise(null);
          }}
          onSuspend={isLocalMockSession ? undefined : () => {
            setPromiseConfirmation({ kind: 'suspend', promise: detailPromise });
            setDetailPromise(null);
          }}
          onLogged={handleRefresh}
        />
      ) : null}

      <ConfirmActionSheet
        open={promiseConfirmation !== null}
        title={promiseConfirmation?.kind === 'suspend' ? t('promise.confirmSuspendTitle') : t('promise.confirmResumeTitle')}
        subtitle={promiseConfirmation ? formatPromiseText(promiseConfirmation.kind === 'suspend' ? promiseConfirmation.promise.data.text : promiseConfirmation.text) : undefined}
        message={promiseConfirmation?.kind === 'suspend' ? t('promise.confirmSuspendMessage') : t('promise.confirmResumeMessage')}
        confirmLabel={promiseConfirmation?.kind === 'suspend' ? t('promise.suspend') : t('promise.resume')}
        busy={promiseActionBusy}
        onClose={() => {
          if (promiseConfirmation?.kind === 'suspend') setDetailPromise(promiseConfirmation.promise);
          setPromiseConfirmation(null);
        }}
        onConfirm={async () => {
          if (!promiseConfirmation || promiseActionBusy) return;
          setPromiseActionBusy(true);
          try {
            if (promiseConfirmation.kind === 'suspend') {
              await apiClient.suspendPromise(promiseConfirmation.promise.id);
              showToast(t('promise.suspended'));
            } else {
              await apiClient.resumePromise(promiseConfirmation.id);
              setSuspendedPromises((items) => items.filter((item) => item.id !== promiseConfirmation.id));
              showToast(t('promise.resumed'));
            }
            setPromiseConfirmation(null);
            handleRefresh();
          } catch (actionError) {
            showToast(actionError instanceof Error ? actionError.message : t(promiseConfirmation.kind === 'suspend' ? 'promise.suspendFailed' : 'promise.resumeFailed'));
          } finally {
            setPromiseActionBusy(false);
          }
        }}
      />

      {editPromise ? (
        <EditPromiseSheet
          open
          promiseId={editPromise.id}
          data={editPromise.data}
          mockMode={isLocalMockSession}
          onClose={() => setEditPromise(null)}
          onSaved={handleEditSuccess}
        />
      ) : null}

      <LogTimeSheet
        open={!!logPromise}
        promiseId={logPromise?.id ?? ''}
        promiseText={logPromise?.data.text ?? ''}
        onClose={() => setLogPromise(null)}
        onSuccess={handleSheetSuccess}
      />

      <CheckinSheet
        open={!!checkinPromise}
        promiseId={checkinPromise?.id ?? ''}
        promiseText={checkinPromise?.data.text ?? ''}
        onClose={() => setCheckinPromise(null)}
        onSuccess={handleSheetSuccess}
      />

      <ScheduleSheet
        open={!!schedulePromise}
        promiseId={schedulePromise?.id ?? ''}
        promiseText={schedulePromise?.data.text ?? ''}
        weekDays={weekDays}
        onClose={() => setSchedulePromise(null)}
        onSuccess={handleSheetSuccess}
      />

      <PlaySheet
        open={playOpen}
        promises={playPromises}
        onClose={() => setPlayOpen(false)}
        onStartFocus={(id, text) => {
          setPlayOpen(false);
          setFocusPromise({ id, data: { text } as PromiseData });
        }}
        onCheckIn={(id, data) => {
          setPlayOpen(false);
          setCheckinPromise({ id, data });
        }}
      />

      <FocusSheet
        open={!!focusPromise}
        promiseId={focusPromise?.id ?? ''}
        promiseText={focusPromise?.data.text ?? ''}
        onClose={() => setFocusPromise(null)}
        onComplete={handleSheetSuccess}
      />

      <Toast message={toastMessage} />

      {/* Focus Bar - Global Pomodoro Timer */}
      {isAuthenticated && (
        <FocusBar
          promisesData={promisesData}
          onSessionComplete={() => {
            // Refresh data when session completes, but don't force immediate refresh
            // The backend sweeper will send Telegram notification
            // Only refresh if user is still on the page after a delay
            setTimeout(() => {
              handleRefresh();
            }, 500);
          }}
        />
      )}
    </div>
  );
}
