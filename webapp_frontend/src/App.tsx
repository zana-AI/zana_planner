import { useTranslation } from 'react-i18next';
import { BrowserRouter, Routes, Route, Navigate, useLocation, useSearchParams } from 'react-router-dom';
import { lazy, Suspense, useState, useEffect } from 'react';
import { useTelegramWebApp, getDevInitData } from './hooks/useTelegramWebApp';
import { useTimezoneDetection } from './hooks/useTimezoneDetection';
import { useServerLanguageSync } from './i18n/useServerLanguageSync';
import { DashboardPage } from './pages/DashboardPage';
import { MentorPage } from './pages/MentorPage';
import { ExplorePage } from './pages/ExplorePage';
import { SubjectPage } from './pages/SubjectPage';
import { TemplateDetailPage } from './pages/TemplateDetailPage';
import { TimezoneSelectorPage } from './pages/TimezoneSelectorPage';
import { SettingsPage } from './pages/SettingsPage';
import { ClubDetailPage } from './pages/ClubDetailPage';
import { ClubProfilePage } from './pages/ClubProfilePage';
import { FocusPage } from './pages/FocusPage';
import { MyContentsPage } from './pages/MyContentsPage';
import { ChallengesPage } from './pages/ChallengesPage';
import { FlashcardsPage } from './pages/FlashcardsPage';
import { DecksPage } from './pages/DecksPage';
import { ChallengeDetailPage } from './pages/ChallengeDetailPage';
import { ChallengePlayPage } from './pages/ChallengePlayPage';
import { useChallengeDeepLink } from './hooks/useChallengeDeepLink';
import { DevAdminLoginPage } from './pages/DevAdminLoginPage';
import { UsersPage } from './components/UsersPage';
import { HomePage } from './components/HomePage';
import { HomeScreenshotPage } from './components/home/HomeScreenshotPage';
import { AdminPanel } from './components/AdminPanel';
import { Navigation } from './components/Navigation';
import { apiClient } from './api/client';
import { shouldUseLocalMockData } from './api/mockData';
import { BrowserLoginPage } from './pages/BrowserLoginPage';
import { CalendarResultPage } from './pages/CalendarResultPage';
import { SessionCompletionPage } from './pages/SessionCompletionPage';
import { PrivacyPage } from './pages/PrivacyPage';
import { TermsPage } from './pages/TermsPage';
import { UserDetailPage } from './pages/UserDetailPage';
import { ClubReaderLaunch } from './components/ClubReaderLaunch';
import { MINIAPP_START_PARAM } from './utils/miniAppStart';

const PdfReaderPage = lazy(() => import('./pages/PdfReaderPage').then(
  (module) => ({ default: module.PdfReaderPage }),
));
const PodcastPage = lazy(() => import('./pages/PodcastPage').then(
  (module) => ({ default: module.PodcastPage }),
));

function MediaLoginRedirect() {
  const location = useLocation();
  useEffect(() => {
    window.location.replace(`/login?return_to=${encodeURIComponent(location.pathname + location.search)}`);
  }, [location.pathname, location.search]);
  return null;
}

function PodcastRoute() {
  const [params] = useSearchParams();
  const { t } = useTranslation();
  const contentId = params.get('content_id') || '';
  const clubId = params.get('club_id') || undefined;
  return (
    <Suspense fallback={<div className="loading" role="status">{t('common.loading')}</div>}>
      <PodcastPage key={`${contentId}:${clubId || ''}`} contentId={contentId} clubId={clubId} />
    </Suspense>
  );
}

// Handles channel-post deep links (?startapp=<source_key>) — must live inside the Router.
function ChallengeDeepLinkRouter({ enabled }: { enabled: boolean }) {
  useChallengeDeepLink(enabled);
  return null;
}

function MainApp() {
  const { t } = useTranslation();
  const { initData, isReady } = useTelegramWebApp();
  const [hasSessionToken, setHasSessionToken] = useState(() => {
    // Inline keyboard Web Apps on Telegram Desktop can have an empty initData.
    // The bot puts a short-lived session in the fragment, which never reaches
    // the web server, and it must be installed before child pages fetch data.
    const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    const inlineSessionToken = params.get('session_token');
    if (inlineSessionToken) {
      apiClient.setAuthToken(inlineSessionToken);
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
      return true;
    }
    const existingToken = localStorage.getItem('telegram_auth_token');
    if (existingToken) apiClient.setAuthToken(existingToken);
    return !!existingToken;
  });
  
  // Automatically detect and set timezone when Mini App loads (only if authenticated)
  const allowLocalMockData = shouldUseLocalMockData();
  const isAuthenticated = !!initData || !!getDevInitData() || hasSessionToken || allowLocalMockData;
  useTimezoneDetection(isAuthenticated && isReady);

  // Adopt the language stored on the account (set here or via the Telegram bot).
  useServerLanguageSync(isAuthenticated && isReady);
  
  // Check for session token on mount and listen for changes
  useEffect(() => {
    const checkToken = () => {
      const token = localStorage.getItem('telegram_auth_token');
      setHasSessionToken(!!token);
    };
    
    checkToken();
    
    // Listen for storage changes (e.g., logout)
    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === 'telegram_auth_token') {
        // Changing accounts in another browser tab must also discard this
        // tab's API token and account-specific React state. Mini Apps instead
        // use the identity supplied by their Telegram client.
        if (!window.Telegram?.WebApp?.initData && e.oldValue !== e.newValue) {
          window.location.reload();
        }
      }
    };
    
    window.addEventListener('storage', handleStorageChange);
    
    // Listen for custom login event (browser login)
    const handleLogin = () => {
      checkToken();
    };
    
    // Also listen for custom logout event
    const handleLogout = () => {
      checkToken();
    };
    
    window.addEventListener('login', handleLogin);
    window.addEventListener('logout', handleLogout);
    
    return () => {
      window.removeEventListener('storage', handleStorageChange);
      window.removeEventListener('login', handleLogin);
      window.removeEventListener('logout', handleLogout);
    };
  }, []);

  // Check for Telegram Mini App initData or session token
  const authData = initData || getDevInitData();
  // Note: isAuthenticated is now defined above for useTimezoneDetection
  
  // Update API client with initData if available
  useEffect(() => {
    if (authData) {
      apiClient.setInitData(authData);
    }
  }, [authData]);

  // Wait for Telegram WebApp to be ready
  if (!isReady) {
    return (
      <div className="app">
        <div className="loading">
          <div className="loading-spinner" />
          <div className="loading-text">{t('common.loading')}</div>
        </div>
      </div>
    );
  }

  if (MINIAPP_START_PARAM.startsWith('clubread_')) {
    return <ClubReaderLaunch startParam={MINIAPP_START_PARAM} initData={initData} />;
  }

  return (
    <BrowserRouter>
      <div className="app-shell-v2">
        <ChallengeDeepLinkRouter enabled={isAuthenticated} />
        <Navigation />
        <Routes>
        {/* Local development helper - backend must explicitly enable dev auth */}
        <Route path="/dev-admin" element={<DevAdminLoginPage />} />
        <Route path="/calendar-result" element={<CalendarResultPage />} />
        <Route path="/plan-sessions/:sessionId/complete" element={<SessionCompletionPage isAuthenticated={isAuthenticated} />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />

        {/* Screenshot-only route for generated home-page mockup assets. */}
        {import.meta.env.DEV && (
          <Route path="/__home-screenshots/:screen" element={<HomeScreenshotPage />} />
        )}

        {/* Admin Panel - accessible via /admin */}
        <Route path="/admin" element={<AdminPanel />} />
        
        {/* Community/Users Page - authenticated only */}
        <Route
          path="/community"
          element={
            isAuthenticated ? (
              <UsersPage clubsOnly />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        
        <Route path="/clubs" element={isAuthenticated ? <UsersPage clubsOnly /> : <Navigate to="/" replace />} />

        {/* Direct member profiles remain available from club activity; the people directory stays closed. */}
        <Route
          path="/users/:userId"
          element={
            isAuthenticated ? (
              <UserDetailPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />

        {/* Public club profile — deliberately NOT behind `isAuthenticated`.
            This is the landing page for someone arriving cold from a creator's
            Telegram channel; gating it would spend the whole click budget before
            they see anything. Sign-in happens on the CTA. See docs/CLUBS_MODEL.md §5. */}
        <Route path="/c/:clubRef" element={<ClubProfilePage />} />

        {/* Club Detail Page - authenticated only */}
        <Route
          path="/clubs/:clubId"
          element={
            isAuthenticated ? (
              <ClubDetailPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        
        {/* Challenges (interactive challenge engine) */}
        <Route
          path="/challenges"
          element={
            isAuthenticated ? (
              <ChallengesPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        <Route
          path="/challenges/:challengeId"
          element={
            isAuthenticated ? (
              <ChallengeDetailPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        <Route
          path="/challenges/:challengeId/play"
          element={
            isAuthenticated ? (
              <ChallengePlayPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />

        {/* Flashcards - authenticated only */}
        <Route
          path="/flashcards"
          element={
            isAuthenticated ? (
              <FlashcardsPage />
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        <Route path="/decks" element={isAuthenticated ? <DecksPage /> : <Navigate to="/" replace />} />

        {/* Explore — the catalog. The page used to live at `/templates`, which
            is still sitting in Telegram buttons that were already sent, so that
            path redirects instead of 404ing. `/templates/:templateId` keeps its
            name: it really is a promise template's detail page. */}
        <Route path="/explore" element={<ExplorePage />} />
        <Route path="/explore/:subjectId" element={<SubjectPage />} />
        <Route path="/templates" element={<Navigate to="/explore" replace />} />
        <Route path="/templates/:templateId" element={<TemplateDetailPage />} />
        
        {/* Timezone Selector Page */}
        <Route 
          path="/timezone" 
          element={
            isAuthenticated ? (
              <TimezoneSelectorPage />
            ) : (
              <Navigate to="/" replace />
            )
          } 
        />

        {/* Settings Page */}
        <Route 
          path="/settings" 
          element={
            isAuthenticated ? (
              <SettingsPage />
            ) : (
              <Navigate to="/" replace />
            )
          } 
        />
        
        <Route path="/mentor/:learnerId?" element={isAuthenticated ? <MentorPage /> : <Navigate to="/" replace />} />

        {/* Focus Page - authenticated only */}
        <Route 
          path="/focus" 
          element={
            isAuthenticated ? (
              <FocusPage />
            ) : (
              <Navigate to="/" replace />
            )
          } 
        />

        {/* My Contents - authenticated only */}
        <Route 
          path="/my-contents" 
          element={
            isAuthenticated ? (
              <MyContentsPage />
            ) : (
              <Navigate to="/" replace />
            )
          } 
        />

        <Route
          path="/pdf-reader"
          element={
            isAuthenticated ? (
              <Suspense fallback={<div className="pdf-reader-empty" role="status">{t('pdfReader.loadingPdf')}</div>}>
                <PdfReaderPage />
              </Suspense>
            ) : (
              <MediaLoginRedirect />
            )
          }
        />
        
        <Route path="/podcast" element={isAuthenticated ? <PodcastRoute /> : <MediaLoginRedirect />} />

        {/* Home Page - shown when not authenticated */}
        <Route 
          path="/" 
          element={
            isAuthenticated ? (
              <Navigate to="/dashboard" replace />
            ) : (
              <HomePage />
            )
          } 
        />
        
        {/* Dashboard - default for authenticated users */}
        <Route 
          path="/dashboard" 
          element={
            isAuthenticated ? (
              <DashboardPage />
            ) : (
              <Navigate to="/" replace />
            )
          } 
        />
        
        {/* Legacy routes - redirect to dashboard */}
        <Route 
          path="/weekly" 
          element={<Navigate to="/dashboard" replace />}
        />
        
        <Route 
          path="/tasks" 
          element={<Navigate to="/dashboard" replace />}
        />
        
        {/* Catch-all: redirect to home */}
        <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
    </BrowserRouter>
  );
}

export default function App() {
  // No authenticated hooks/pages run behind the sign-in confirmation screen.
  return window.location.pathname === '/login' ? <BrowserLoginPage /> : <MainApp />;
}
