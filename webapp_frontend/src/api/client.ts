export interface MentorAccess {
  plans: { learner_id: string; title: string; name: string | null }[];
  shared_with: { mentor_id: string; title: string; name: string | null }[];
}

export interface StudyExamEvent {
  event_key: string;
  title: string;
  exam_date: string;
  status: 'scheduled' | 'attended' | 'absent' | 'tentative';
  countdown_at: string | null;
  time_zone: string | null;
}

export interface MentorPlan {
  title: string;
  name: string | null;
  timezone: string;
  exam_events: StudyExamEvent[];
  books: { id: string; title: string; hours: number; session_count: number; last_studied: string | null }[];
  sessions: { id: number; title: string | null; planned_start: string | null; planned_duration_min: number | null;
    status: 'planned' | 'done' | 'skipped'; notes: string | null;
    standalone?: boolean; checklist?: import('../types').PlanChecklistItem[] }[];
}

import type { 
  WeeklyReportData, 
  UserInfo, 
  PublicUsersResponse,
  PublicActivityResponse,
  ClubSummary,
  ClubLeaderboardResponse,
  ClubsResponse,
  ClubContextIngestResponse,
  CreateClubRequest,
  AdminClubSetupResponse,
  AdminClubSetupSummary,
  AdminReserveGroupResponse,
  AdminUsersResponse,
  AdminUser,
  AdminContentResponse,
  AdminContentClub,
  ContentVisibility,
  Broadcast,
  CreateBroadcastRequest,
  UpdateBroadcastRequest,
  PromiseTemplate,
  TemplateDetail,
  SubscribeTemplateRequest,
  SubscribeTemplateResponse,
  PromiseInstance,
  CheckinRequest,
  WeeklyNoteRequest,
  LogDistractionRequest,
  WeeklyDistractionsResponse,
  PromiseSuggestion,
  CreateSuggestionRequest,
  CreatePromiseRequest,
  BotToken,
  CreatePromiseForUserRequest,
  ConversationResponse,
  FocusSession,
  Content,
  MyContentsResponse,
  ClubSharedContent,
  HeatmapData,
  ConsumeEventRequest,
  PodcastOpenResponse,
  PdfOpenResponse,
  PdfHighlight,
  CreatePdfHighlightRequest,
  UpdatePdfHighlightRequest,
  FollowGraphData,
  ExploreCatalog
} from '../types';
import { getMockClubLeaderboard, getMockClubs, getMockCommunityUsers, getMockPublicActivity, shouldUseLocalMockData } from './mockData';

const API_BASE = '/api';

export interface AdminLLMUsageRow {
  provider: string;
  model_name: string;
  role: string | null;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  avg_latency_ms: number;
  errors: number;
  estimated_cost_usd: number | null;
}

export interface AdminLLMUsageResponse {
  window_hours: number;
  totals: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    errors: number;
    estimated_cost_usd: number;
  };
  per_model: AdminLLMUsageRow[];
  langfuse_url?: string | null;
}

export interface AdminLLMRateLimitState {
  limit_requests?: number | null;
  limit_tokens?: number | null;
  remaining_requests?: number | null;
  remaining_tokens?: number | null;
  reset_requests_at?: string | null;
  reset_tokens_at?: string | null;
  blocked_until?: string | null;
  last_seen_at?: string | null;
  last_error?: string | null;
}

export interface AdminLLMRateLimitInfo {
  status: 'blocked' | 'observed' | 'unknown';
  observed: AdminLLMRateLimitState;
  announced: Record<string, number | null>;
}

export interface AdminLLMBackendsResponse {
  prototype: boolean;
  read_only: boolean;
  active_provider?: string | null;
  requested_provider?: string | null;
  role_models: Record<'router' | 'planner' | 'responder', string | null>;
  available_providers: string[];
  credentials: Record<string, boolean>;
  provider_models: Record<string, Record<'router' | 'planner' | 'responder', string>>;
  model_catalog: Record<string, {
    router: string[];
    planner: string[];
    responder: string[];
    known: string[];
  }>;
  rate_limits: Record<string, Record<string, AdminLLMRateLimitInfo>>;
  fallback: {
    enabled: boolean;
    provider?: string | null;
    models: Record<string, string | null>;
  };
  config_error?: string | null;
}

export interface AdminLLMBackendTestResponse {
  status: 'ok' | 'error';
  attempt?: number;
  provider: string;
  model: string;
  role: 'router' | 'planner' | 'responder';
  parallel_count?: number;
  successes?: number;
  failures?: number;
  latency_ms?: number | null;
  response_preview: string;
  error?: string;
  attempts?: AdminLLMBackendTestResponse[];
  rate_limit?: AdminLLMRateLimitInfo;
}

/**
 * API client for the Zana Web App backend.
 * All requests include Telegram initData for authentication.
 */
class ApiClient {
  public initData: string = '';  // Made public for TestsTab to access
  private authToken: string | null = null;
  private mockClubs: ClubSummary[] | null = null;

  private getLocalMockClubs(): ClubSummary[] {
    if (!this.mockClubs) {
      this.mockClubs = getMockClubs();
    }
    return this.mockClubs;
  }

  private updateLocalMockClub(
    clubId: string,
    patch: Partial<Record<keyof ClubSummary, ClubSummary[keyof ClubSummary] | null>>,
  ): ClubSummary {
    const clubs = this.getLocalMockClubs();
    const index = clubs.findIndex((club) => club.club_id === clubId);
    if (index === -1) {
      throw new ApiError(404, 'Club not found');
    }

    const normalizedPatch = Object.fromEntries(
      Object.entries(patch).map(([key, value]) => [key, value === null ? undefined : value]),
    ) as Partial<ClubSummary>;
    const updated = { ...clubs[index], ...normalizedPatch };
    this.mockClubs = [
      ...clubs.slice(0, index),
      updated,
      ...clubs.slice(index + 1),
    ];
    return updated;
  }

  private buildAuthHeaders(existing: Record<string, string> = {}): Record<string, string> {
    const headers: Record<string, string> = { ...existing };
    const token = this.authToken || localStorage.getItem('telegram_auth_token');
    const isTelegramMiniApp = typeof window !== 'undefined' && !!window.Telegram?.WebApp;

    if (isTelegramMiniApp && this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    } else if (token) {
      headers['Authorization'] = `Bearer ${token}`;
      if (!this.authToken) {
        this.authToken = token;
      }
    } else if (this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    }
    return headers;
  }

  /**
   * Set the Telegram initData for authentication (Telegram Mini App).
   * Should be called once when the app initializes.
   */
  setInitData(initData: string): void {
    this.initData = initData;
  }

  /**
   * Set the authentication token (browser login).
   * Also stores it in localStorage for persistence.
   */
  setAuthToken(token: string): void {
    this.authToken = token;
    localStorage.setItem('telegram_auth_token', token);
  }

  /**
   * Load authentication token from localStorage.
   * Should be called on app initialization.
   */
  loadAuthToken(): void {
    const token = localStorage.getItem('telegram_auth_token');
    if (token) {
      this.authToken = token;
    }
  }

  /**
   * Clear authentication token (logout).
   */
  clearAuth(): void {
    this.authToken = null;
    this.initData = '';
    localStorage.removeItem('telegram_auth_token');
  }

  /**
   * Make an authenticated API request.
   * Supports both session token (browser) and initData (Telegram Mini App).
   */
  private async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const url = `${API_BASE}${endpoint}`;
    
    const headers: Record<string, string> = this.buildAuthHeaders({
      'Content-Type': 'application/json',
      ...(options.headers as Record<string, string> || {}),
    });

    const response = await fetch(url, {
      ...options,
      headers,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      // Handle structured error details (e.g., from FastAPI HTTPException with detail object)
      let errorMessage: string;
      if (errorData.detail) {
        if (typeof errorData.detail === 'string') {
          errorMessage = errorData.detail;
        } else if (typeof errorData.detail === 'object') {
          // For structured errors, include the full object as JSON in the message
          errorMessage = JSON.stringify(errorData.detail);
        } else {
          errorMessage = String(errorData.detail);
        }
      } else {
        errorMessage = `HTTP error ${response.status}`;
      }
      throw new ApiError(response.status, errorMessage);
    }

    // 204 No Content (e.g. DELETE) — return undefined without attempting JSON parse
    if (response.status === 204 || response.headers.get('content-length') === '0') {
      return undefined as unknown as T;
    }

    return response.json();
  }

  contentFileHeaders(url: string): Record<string, string> {
    return url.startsWith('/api/') ? this.buildAuthHeaders() : {};
  }

  async fetchPdfBlob(pdfUrl: string): Promise<Blob> {
    const headers = this.contentFileHeaders(pdfUrl);
    const response = await fetch(pdfUrl, { method: 'GET', headers });
    if (!response.ok) {
      let errorMessage = `HTTP error ${response.status}`;
      try {
        const errorData = await response.json();
        if (errorData?.detail) {
          errorMessage = typeof errorData.detail === 'string' ? errorData.detail : JSON.stringify(errorData.detail);
        }
      } catch {
        // keep default HTTP error message
      }
      throw new ApiError(response.status, errorMessage);
    }
    return response.blob();
  }

  async getCaptionRelays() {
    return this.request<{
      devices: Array<{ id: string; name: string; activated_at: string | null; revoked_at: string | null; last_seen_at: string | null; pairing_expires_at: string | null }>;
      queue: Array<{ fetch_stage: string; status: string; count: number }>;
    }>('/caption-relay/devices');
  }

  async createCaptionRelay(name: string) {
    return this.request<{ id: string; pairing_code: string; expires_in: number }>('/caption-relay/devices', {
      method: 'POST', body: JSON.stringify({ name }),
    });
  }

  async revokeCaptionRelay(id: string) {
    return this.request<void>('/caption-relay/devices/' + encodeURIComponent(id), { method: 'DELETE' });
  }

  /**
   * Get weekly report for the authenticated user.
   */
  async getWeeklyReport(refTime?: string, signal?: AbortSignal): Promise<WeeklyReportData> {
    const params = refTime ? `?ref_time=${encodeURIComponent(refTime)}` : '';
    return this.request<WeeklyReportData>(`/weekly${params}`, { signal });
  }

  /**
   * Get user info for the authenticated user.
   */
  async getUserInfo(): Promise<UserInfo> {
    return this.request<UserInfo>('/user');
  }

  /**
   * Update user timezone.
   * Automatically called by Mini App on load to detect and set timezone.
   * @param force - If true, update timezone even if already set
   */
  async updateTimezone(tz: string, offsetMin?: number, force?: boolean): Promise<{ status: string; message: string; timezone: string }> {
    return this.request<{ status: string; message: string; timezone: string }>('/user/timezone', {
      method: 'POST',
      body: JSON.stringify({ tz, offsetMin, force: force || false }),
    });
  }

  /**
   * Update user settings (partial). Only provided fields are updated.
   */
  async updateUserSettings(payload: {
    timezone?: string;
    language?: string;
    voice_mode?: string | null;
    first_name?: string | null;
  }): Promise<UserInfo> {
    return this.request<UserInfo>('/user/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  /**
   * Resolve content URL and upsert into catalog. Returns content row.
   */
  async resolveContent(url: string, savePodcast = false): Promise<Content & { content_id?: string; podcast_saved?: boolean }> {
    return this.request('/content/resolve', {
      method: 'POST',
      body: JSON.stringify({ url, ...(savePodcast && { save_podcast: true }) }),
    });
  }

  /**
   * Add content to user library.
   */
  async openClubReader(destination: { content_id: string; club_id: string; language: string }): Promise<{ path: string; session_token: string }> {
    return this.request('/auth/club-miniapp-open', { method: 'POST', body: JSON.stringify(destination) });
  }

  async addUserContent(contentId: string): Promise<{ user_content_id: string; status: string }> {
    return this.request<{ user_content_id: string; status: string }>('/user-content', {
      method: 'POST',
      body: JSON.stringify({ content_id: contentId }),
    });
  }

  /**
   * Get paginated list of user's content (my-contents).
   */
  async getMyContents(
    status?: string,
    cursor?: string,
    limit?: number,
    filters: { q?: string; content_type?: string; language?: string; sort?: string } = {},
  ): Promise<MyContentsResponse> {
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    if (cursor) params.set('cursor', cursor);
    if (limit != null) params.set('limit', String(limit));
    if (filters.q) params.set('q', filters.q);
    if (filters.content_type) params.set('content_type', filters.content_type);
    if (filters.language) params.set('language', filters.language);
    if (filters.sort) params.set('sort', filters.sort);
    const q = params.toString() ? `?${params.toString()}` : '';
    return this.request<MyContentsResponse>(`/my-contents${q}`);
  }

  /**
   * Record a consumption segment.
   */
  async postConsumeEvent(body: ConsumeEventRequest, options: RequestInit = {}): Promise<{ progress_ratio: number; status: string }> {
    return this.request<{ progress_ratio: number; status: string }>('/consume-event', {
      ...options,
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  /**
   * Get heatmap data for a content item.
   */
  async getContentHeatmap(contentId: string): Promise<HeatmapData> {
    return this.request<HeatmapData>(`/content/${encodeURIComponent(contentId)}/heatmap`);
  }

  async fetchContentThumbnailBlob(contentId: string): Promise<Blob> {
    return this.fetchPdfBlob(`/api/content/${encodeURIComponent(contentId)}/thumbnail`);
  }

  /**
   * Update user_content (status, notes, rating).
   */
  async updateUserContent(contentId: string, body: { status?: string; notes?: string; rating?: number }): Promise<{ content_id: string; updated: boolean }> {
    return this.request<{ content_id: string; updated: boolean }>(`/user-content/${encodeURIComponent(contentId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  }

  async shareLibraryContent(contentId: string, body: { destination: 'link' | 'explore'; language?: string; level?: string }): Promise<{ path: string; already_in_explore: boolean }> {
    return this.request(`/content/${encodeURIComponent(contentId)}/share`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  async shareContentToClub(contentId: string, clubId: string): Promise<{ already_shared: boolean; club_name: string }> {
    return this.request(`/content/${encodeURIComponent(contentId)}/share/club`, {
      method: 'POST', body: JSON.stringify({ club_id: clubId }),
    });
  }

  async getClubSharedContent(options: { clubId?: string; q?: string; offset?: number } = {}): Promise<{ items: ClubSharedContent[]; next_offset: number | null }> {
    const params = new URLSearchParams();
    if (options.clubId) params.set('club_id', options.clubId);
    if (options.q) params.set('q', options.q);
    if (options.offset) params.set('offset', String(options.offset));
    return this.request(`/club-shared-content?${params.toString()}`);
  }

  async removeClubContentShare(contentId: string, clubId: string): Promise<void> {
    await this.request(`/content/${encodeURIComponent(contentId)}/share/club/${encodeURIComponent(clubId)}`, { method: 'DELETE' });
  }

  async assignUserContent(contentId: string, promiseId: string): Promise<{ content_id: string; promise_id: string; assigned: boolean }> {
    return this.request(`/user-content/${encodeURIComponent(contentId)}/assign`, {
      method: 'POST',
      body: JSON.stringify({ promise_id: promiseId }),
    });
  }

  /**
   * Open PDF content (latest asset + signed URL + resume fields).
   */
  async getPdfOpen(contentId: string, clubId?: string): Promise<PdfOpenResponse> {
    const query = clubId ? `?club_id=${encodeURIComponent(clubId)}` : '';
    return this.request<PdfOpenResponse>(`/content/${encodeURIComponent(contentId)}/pdf${query}`);
  }

  async openPodcast(contentId: string, clubId?: string): Promise<PodcastOpenResponse> {
    const query = clubId ? `?club_id=${encodeURIComponent(clubId)}` : '';
    return this.request(`/content/${encodeURIComponent(contentId)}/podcast${query}`);
  }

  async getPodcastTranscript(contentId: string, clubId?: string): Promise<import('../types').PodcastTranscriptResponse> {
    const query = clubId ? `?club_id=${encodeURIComponent(clubId)}` : '';
    return this.request(`/content/${encodeURIComponent(contentId)}/podcast/transcript${query}`);
  }

  async savePodcastWord(contentId: string, payload: {
    word: string;
    context: string;
    translation: string;
    seconds: number;
    source_language?: string;
    target_language: string;
  }, clubId?: string): Promise<import('../types').FlashcardNote> {
    const query = clubId ? `?club_id=${encodeURIComponent(clubId)}` : '';
    return this.request(`/content/${encodeURIComponent(contentId)}/podcast/words${query}`, {
      method: 'POST', body: JSON.stringify(payload),
    });
  }

  async savePodcastPosition(contentId: string, seconds: number): Promise<{ saved: boolean }> {
    return this.request(`/content/${encodeURIComponent(contentId)}/podcast/position`, {
      method: 'PATCH',
      body: JSON.stringify({ seconds }),
      keepalive: true,
    });
  }

  /**
   * List highlights for a PDF content version.
   */
  async getPdfHighlights(
    contentId: string,
    assetId?: string,
    asUserId?: string,
    clubId?: string,
  ): Promise<{ asset_id: string; items: PdfHighlight[]; count: number }> {
    const query = new URLSearchParams();
    if (assetId) query.set('asset_id', assetId);
    if (asUserId) query.set('as_user_id', asUserId);
    if (clubId) query.set('club_id', clubId);
    const q = query.toString();
    return this.request<{ asset_id: string; items: PdfHighlight[]; count: number }>(
      `/content/${encodeURIComponent(contentId)}/highlights${q ? `?${q}` : ''}`
    );
  }

  /**
   * Roster for a shared (club) content item: each member's read progress,
   * time spent, and how many highlights they've made. A club share ID opens
   * the roster to active members; the legacy class view remains owner-only.
   */
  async getContentCoReaders(contentId: string, clubId?: string): Promise<{ items: import('../types').ContentCoReader[] }> {
    const query = clubId ? `?club_id=${encodeURIComponent(clubId)}` : '';
    return this.request(`/content/${encodeURIComponent(contentId)}/co-readers${query}`);
  }

  /**
   * Create one PDF highlight.
   */
  async createPdfHighlight(contentId: string, body: CreatePdfHighlightRequest): Promise<{ highlight_id: string; created: boolean }> {
    return this.request<{ highlight_id: string; created: boolean }>(`/content/${encodeURIComponent(contentId)}/highlights`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  /**
   * Update one PDF highlight.
   */
  async updatePdfHighlight(
    contentId: string,
    highlightId: string,
    body: UpdatePdfHighlightRequest,
  ): Promise<{ highlight_id: string; updated: boolean }> {
    return this.request<{ highlight_id: string; updated: boolean }>(
      `/content/${encodeURIComponent(contentId)}/highlights/${encodeURIComponent(highlightId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(body),
      }
    );
  }

  /**
   * Delete one PDF highlight.
   */
  async deletePdfHighlight(contentId: string, highlightId: string): Promise<{ highlight_id: string; deleted: boolean }> {
    return this.request<{ highlight_id: string; deleted: boolean }>(
      `/content/${encodeURIComponent(contentId)}/highlights/${encodeURIComponent(highlightId)}`,
      { method: 'DELETE' }
    );
  }

  /**
   * Health check endpoint (no auth required).
   */
  async healthCheck(): Promise<{ status: string; service: string }> {
    const response = await fetch(`${API_BASE}/health`);
    return response.json();
  }

  /**
   * Development-only login for local admin UI traversal.
   */
  async devAdminLogin(): Promise<{ session_token: string; user_id: number; expires_at: string; is_admin: boolean }> {
    return this.request<{ session_token: string; user_id: number; expires_at: string; is_admin: boolean }>('/auth/dev-admin-login', {
      method: 'POST',
    });
  }

  /**
   * Get public list of users (authentication required).
   */
  async getPublicUsers(limit: number = 20): Promise<PublicUsersResponse> {
    if (shouldUseLocalMockData()) {
      const users = getMockCommunityUsers().slice(0, limit);
      return { users, total: users.length };
    }
    return this.request<PublicUsersResponse>(`/public/users?limit=${limit}`);
  }

  /**
   * Get recent public community activity.
   */
  async getPublicActivity(limit: number = 20): Promise<PublicActivityResponse> {
    if (shouldUseLocalMockData()) {
      const items = getMockPublicActivity().slice(0, limit);
      return { items, total: items.length };
    }
    return this.request<PublicActivityResponse>(`/public/activity?limit=${limit}`);
  }

  /**
   * Get clubs where the authenticated user is a member.
   */
  async getMyClubs(): Promise<ClubsResponse> {
    if (shouldUseLocalMockData()) {
      const clubs = this.getLocalMockClubs();
      return { clubs, total: clubs.length };
    }
    return this.request<ClubsResponse>('/clubs');
  }

  async getClubLeaderboard(clubId: string): Promise<ClubLeaderboardResponse> {
    if (shouldUseLocalMockData()) {
      return getMockClubLeaderboard(clubId);
    }
    return this.request<ClubLeaderboardResponse>(`/clubs/${clubId}/leaderboard?window=rolling_7d&limit=10`);
  }

  /**
   * Create a minimal Xaana club with one shared promise.
   */
  async createClub(request: CreateClubRequest): Promise<ClubSummary> {
    if (shouldUseLocalMockData()) {
      const now = Date.now();
      const created: ClubSummary = {
        club_id: `club-local-${now}`,
        name: request.name,
        visibility: request.visibility,
        role: 'owner',
        member_count: 1,
        members: [{ user_id: 'local-dev-user', first_name: 'You', username: 'local_dev' }],
        telegram_status: 'pending_admin_setup',
        promise_id: `promise-local-${now}`,
        promise_uuid: `promise-local-${now}`,
        promise_text: request.promise_text,
        promise_count: 1,
        target_count_per_week: request.target_count_per_week,
        reminder_time: '21:00',
        language: 'en',
      };
      this.mockClubs = [created, ...this.getLocalMockClubs()];
      return created;
    }
    return this.request<ClubSummary>('/clubs', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * Follow a user.
   */
  async followUser(targetUserId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/users/${targetUserId}/follow`, {
      method: 'POST',
    });
  }

  /**
   * Unfollow a user.
   */
  async unfollowUser(targetUserId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/users/${targetUserId}/follow`, {
      method: 'DELETE',
    });
  }

  /**
   * Get follow status for a user.
   */
  async getFollowStatus(targetUserId: string): Promise<{ is_following: boolean }> {
    return this.request<{ is_following: boolean }>(`/users/${targetUserId}/follow-status`);
  }

  /**
   * Get list of users that follow the specified user.
   */
  async getFollowers(userId: string): Promise<PublicUsersResponse> {
    return this.request<PublicUsersResponse>(`/users/${userId}/followers`);
  }

  /**
   * Get list of users that the specified user follows.
   */
  async getFollowing(userId: string): Promise<PublicUsersResponse> {
    return this.request<PublicUsersResponse>(`/users/${userId}/following`);
  }

  /**
   * Get public user information by ID.
   */
  async getUser(userId: string): Promise<import('../types').PublicUser> {
    return this.request<import('../types').PublicUser>(`/users/${userId}`);
  }

  /**
   * Get public promises for a user with stats.
   */
  async getPublicPromises(userId: string): Promise<import('../types').PublicPromiseBadge[]> {
    return this.request<import('../types').PublicPromiseBadge[]>(`/users/${userId}/public-promises`);
  }

  /**
   * Update promise visibility.
   */
  async updatePromiseVisibility(promiseId: string, visibility: 'private' | 'public'): Promise<{ status: string; visibility: string }> {
    return this.request<{ status: string; visibility: string }>(`/promises/${promiseId}/visibility`, {
      method: 'PATCH',
      body: JSON.stringify({ visibility }),
    });
  }

  /**
   * Update promise recurring status.
   */
  async updatePromiseRecurring(promiseId: string, recurring: boolean): Promise<{ status: string; recurring: boolean }> {
    return this.request<{ status: string; recurring: boolean }>(`/promises/${promiseId}/recurring`, {
      method: 'PATCH',
      body: JSON.stringify({ recurring }),
    });
  }

  /**
   * Update promise fields (text, hours_per_week, end_date).
   */
  async updatePromise(
    promiseId: string,
    fields: { text?: string; hours_per_week?: number; target_value?: number; end_date?: string }
  ): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/promises/${promiseId}`, {
      method: 'PATCH',
      body: JSON.stringify(fields),
    });
  }

  /**
   * Create a custom promise for the current user.
   */
  async createPromise(request: CreatePromiseRequest): Promise<{ status: string; promise_id: string; message: string }> {
    return this.request<{ status: string; promise_id: string; message: string }>('/promises', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * Delete a promise.
   */
  async deletePromise(promiseId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/promises/${promiseId}`, {
      method: 'DELETE',
    });
  }

  /**
   * Log an action (time spent) for a promise.
   */
  async logAction(promiseId: string, timeSpent: number, actionDatetime?: string, notes?: string): Promise<{ status: string; message: string }> {
    const body: any = {
      promise_id: promiseId,
      time_spent: timeSpent,
    };
    if (actionDatetime) {
      body.action_datetime = actionDatetime;
    }
    if (notes) {
      body.notes = notes;
    }
    return this.request<{ status: string; message: string }>('/actions', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  /**
   * Snooze a promise until next week.
   */
  async snoozePromise(promiseId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/promises/${promiseId}/snooze`, {
      method: 'POST',
    });
  }

  async listSuspendedPromises(): Promise<Array<{ id: string; text: string; suspended_at_utc: string }>> {
    return this.request<Array<{ id: string; text: string; suspended_at_utc: string }>>('/promises/suspended');
  }

  async suspendPromise(promiseId: string): Promise<void> {
    await this.request(`/promises/${encodeURIComponent(promiseId)}/suspend`, { method: 'POST' });
  }

  async resumePromise(promiseId: string): Promise<void> {
    await this.request(`/promises/${encodeURIComponent(promiseId)}/resume`, { method: 'POST' });
  }

  /**
   * Focus Timer / Pomodoro methods
   */
  async startFocus(promiseId: string, durationMinutes: number): Promise<FocusSession> {
    return this.request<FocusSession>('/focus/start', {
      method: 'POST',
      body: JSON.stringify({
        promise_id: promiseId,
        duration_minutes: durationMinutes,
      }),
    });
  }

  async getCurrentFocus(): Promise<FocusSession | null> {
    try {
      return await this.request<FocusSession>('/focus/current', {
        method: 'GET',
      });
    } catch (err: any) {
      if (err.status === 404 || err.status === 400) {
        return null;
      }
      throw err;
    }
  }

  async pauseFocus(sessionId: string): Promise<FocusSession> {
    return this.request<FocusSession>('/focus/pause', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    });
  }

  async resumeFocus(sessionId: string): Promise<FocusSession> {
    return this.request<FocusSession>('/focus/resume', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    });
  }

  async stopFocus(sessionId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>('/focus/stop', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    });
  }

  /**
   * Get recent logs/actions for a promise.
   */
  async getPromiseLogs(
    promiseId: string,
    limit: number = 20,
    startDate?: string,
    endDate?: string,
  ): Promise<{ logs: Array<{ datetime: string; date: string; time_spent: number; time_str: string; action_type: string; notes: string | null }> }> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (startDate) params.set('start_date', startDate);
    if (endDate) params.set('end_date', endDate);
    return this.request<{ logs: Array<{ datetime: string; date: string; time_spent: number; time_str: string; action_type: string; notes: string | null }> }>(`/promises/${promiseId}/logs?${params.toString()}`);
  }

  // Admin API methods
  /**
   * Get all users (admin only).
   */
  async getAdminUsers(limit: number = 1000): Promise<AdminUsersResponse> {
    return this.request<AdminUsersResponse>(`/admin/users?limit=${limit}`);
  }

  async getAdminContent(filters: {
    include_user_content?: boolean;
    kind?: 'all' | 'content' | 'deck' | 'challenge';
    visibility?: 'all' | ContentVisibility;
    q?: string;
  } = {}): Promise<AdminContentResponse> {
    const params = new URLSearchParams();
    params.set('include_user_content', String(!!filters.include_user_content));
    if (filters.kind) params.set('kind', filters.kind);
    if (filters.visibility) params.set('visibility', filters.visibility);
    if (filters.q) params.set('q', filters.q);
    return this.request<AdminContentResponse>(`/admin/content?${params.toString()}`);
  }

  async getAdminContentClubs(): Promise<{ clubs: AdminContentClub[] }> {
    return this.request<{ clubs: AdminContentClub[] }>('/admin/content/clubs');
  }

  async createAdminContent(body: {
    kind: 'content' | 'deck' | 'challenge';
    owner_user_id?: string;
    url?: string;
    title?: string;
    description?: string;
    parent_id?: string;
    visibility: ContentVisibility;
    club_id?: string;
  }): Promise<{ id: string; kind: 'content' | 'deck' | 'challenge'; created: boolean }> {
    return this.request('/admin/content', { method: 'POST', body: JSON.stringify(body) });
  }

  async updateAdminContent(
    kind: 'content' | 'deck' | 'challenge',
    id: string,
    body: { title?: string; description?: string | null; visibility?: ContentVisibility; club_id?: string | null },
  ): Promise<{ id: string; kind: 'content' | 'deck' | 'challenge'; updated: boolean }> {
    return this.request(`/admin/content/${kind}/${encodeURIComponent(id)}`, {
      method: 'PATCH', body: JSON.stringify(body),
    });
  }

  async deleteAdminContent(kind: 'content' | 'deck' | 'challenge', id: string): Promise<void> {
    await this.request(`/admin/content/${kind}/${encodeURIComponent(id)}?force=true`, { method: 'DELETE' });
  }

  async updateAdminUser(
    userId: string,
    body: { non_latin_name?: string | null; latin_name?: string | null; is_hidden?: boolean },
  ): Promise<AdminUser> {
    return this.request<AdminUser>(`/admin/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  }

  async guessAdminUserNameVariants(userId: string): Promise<AdminUser> {
    return this.request<AdminUser>(`/admin/users/${encodeURIComponent(userId)}/guess-name-variants`, {
      method: 'POST',
    });
  }

  async getAdminClubTelegramSetup(status: 'pending' | 'ready' | 'all' = 'pending'): Promise<AdminClubSetupResponse> {
    return this.request<AdminClubSetupResponse>(`/admin/clubs/telegram-setup?status=${status}`);
  }

  async getAdminClubReserves(): Promise<AdminReserveGroupResponse> {
    return this.request<AdminReserveGroupResponse>('/admin/clubs/reserves');
  }

  async disableAdminClubReserve(label: string): Promise<{ status: string }> {
    return this.request<{ status: string }>(`/admin/clubs/reserves/${encodeURIComponent(label)}/disable`, {
      method: 'POST',
    });
  }

  async updateAdminClubTelegramLink(clubId: string, telegramInviteLink: string): Promise<AdminClubSetupSummary> {
    return this.request<AdminClubSetupSummary>(`/admin/clubs/${clubId}/telegram-link`, {
      method: 'POST',
      body: JSON.stringify({ telegram_invite_link: telegramInviteLink }),
    });
  }

  async updateAdminClubContext(
    clubId: string,
    body: {
      description?: string | null;
      club_goal?: string | null;
      vibe?: string | null;
      checkin_what_counts?: string | null;
    },
  ): Promise<AdminClubSetupSummary> {
    return this.request<AdminClubSetupSummary>(`/admin/clubs/${clubId}/context`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  }

  async removeMyClub(clubId: string): Promise<{ status: string; club_id: string; message: string }> {
    if (shouldUseLocalMockData()) {
      this.mockClubs = this.getLocalMockClubs().filter((club) => club.club_id !== clubId);
      return { status: 'removed', club_id: clubId, message: 'Club removed from local mock data.' };
    }
    return this.request<{ status: string; club_id: string; message: string }>(`/clubs/${clubId}`, {
      method: 'DELETE',
    });
  }

  async updateClub(
    clubId: string,
    body: { reminder_time?: string; language?: string; timezone?: string; leaderboard_time?: string },
  ): Promise<ClubSummary> {
    if (shouldUseLocalMockData()) {
      return this.updateLocalMockClub(clubId, body);
    }
    return this.request<ClubSummary>(`/clubs/${clubId}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  }

  async updateClubContext(
    clubId: string,
    body: {
      description?: string | null;
      club_goal?: string | null;
      vibe?: string | null;
      checkin_what_counts?: string | null;
    },
  ): Promise<ClubSummary> {
    if (shouldUseLocalMockData()) {
      return this.updateLocalMockClub(clubId, body);
    }
    return this.request<ClubSummary>(`/clubs/${clubId}/context`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  }

  async ingestClubContext(
    clubId: string,
    body: { notes: string; files?: File[] },
  ): Promise<ClubContextIngestResponse> {
    if (shouldUseLocalMockData()) {
      const club = await this.updateLocalMockClub(clubId, {
        description: body.notes || 'Synthetic club context captured from local notes.',
        club_goal: 'Turn shared intent into visible weekly progress.',
        vibe: 'Encouraging and direct.',
        checkin_what_counts: 'A check-in counts when the member reports concrete progress.',
      });
      return {
        club,
        extracted: {
          description: club.description,
          club_goal: club.club_goal,
          vibe: club.vibe,
          checkin_what_counts: club.checkin_what_counts,
        },
        follow_up_questions: ['Who should Xaana nudge first when the group gets quiet?'],
        used_llm: false,
        image_count: body.files?.length || 0,
      };
    }
    const form = new FormData();
    form.append('notes', body.notes || '');
    (body.files || []).forEach((file) => form.append('files', file));

    const response = await fetch(`${API_BASE}/clubs/${clubId}/context/ingest`, {
      method: 'POST',
      headers: this.buildAuthHeaders(),
      body: form,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const message = typeof errorData.detail === 'string'
        ? errorData.detail
        : errorData.detail
          ? JSON.stringify(errorData.detail)
          : `HTTP error ${response.status}`;
      throw new ApiError(response.status, message);
    }

    return response.json();
  }

  async updateClubPromise(
    clubId: string,
    promiseUuid: string,
    body: { promise_text?: string; target_count_per_week?: number },
  ): Promise<ClubSummary> {
    if (shouldUseLocalMockData()) {
      return this.updateLocalMockClub(clubId, {
        promise_text: body.promise_text,
        target_count_per_week: body.target_count_per_week,
      });
    }
    return this.request<ClubSummary>(`/clubs/${clubId}/promises/${promiseUuid}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  }

  async deleteClubPromise(
    clubId: string,
    promiseUuid: string,
  ): Promise<{ status: string; club_id: string; message: string }> {
    if (shouldUseLocalMockData()) {
      await this.updateLocalMockClub(clubId, {
        promise_id: undefined,
        promise_uuid: undefined,
        promise_text: undefined,
        target_count_per_week: undefined,
      });
      return { status: 'deleted', club_id: clubId, message: 'Club promise deleted from local mock data.' };
    }
    return this.request<{ status: string; club_id: string; message: string }>(
      `/clubs/${clubId}/promises/${promiseUuid}`,
      { method: 'DELETE' },
    );
  }

  async syncClubDescription(clubId: string): Promise<{ status: string; club_id: string; message: string }> {
    if (shouldUseLocalMockData()) {
      return { status: 'updated', club_id: clubId, message: 'Local mock Telegram description synced.' };
    }
    return this.request<{ status: string; club_id: string; message: string }>(
      `/clubs/${clubId}/sync-description`,
      { method: 'POST' },
    );
  }

  /**
   * Get conversation history for a user (admin only).
   */
  async getUserConversations(
    userId: string,
    limit?: number,
    messageType?: 'user' | 'bot'
  ): Promise<ConversationResponse> {
    const params = new URLSearchParams();
    if (limit !== undefined) params.append('limit', limit.toString());
    if (messageType) params.append('message_type', messageType);
    const query = params.toString();
    return this.request<ConversationResponse>(`/admin/users/${userId}/conversations${query ? `?${query}` : ''}`);
  }

  /**
   * Export conversation history for a user (admin only).
   * Returns a downloadable file as Blob (HTML or JSON).
   */
  async exportUserConversations(
    userId: string,
    options: {
      limit?: number;
      messageType?: 'user' | 'bot';
      format?: 'html' | 'json';
    } = {}
  ): Promise<Blob> {
    const params = new URLSearchParams();
    if (options.limit !== undefined) params.append('limit', options.limit.toString());
    if (options.messageType) params.append('message_type', options.messageType);
    params.append('format', options.format || 'html');
    const query = params.toString();

    const headers: Record<string, string> = {};
    const token = this.authToken || localStorage.getItem('telegram_auth_token');
    const isTelegramMiniApp = typeof window !== 'undefined' && !!window.Telegram?.WebApp;

    if (isTelegramMiniApp && this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    } else if (token) {
      headers['Authorization'] = `Bearer ${token}`;
      if (!this.authToken) {
        this.authToken = token;
      }
    } else if (this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    }

    const response = await fetch(`${API_BASE}/admin/users/${userId}/conversations/export?${query}`, {
      method: 'GET',
      headers,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      let errorMessage: string;
      if (errorData.detail) {
        if (typeof errorData.detail === 'string') {
          errorMessage = errorData.detail;
        } else if (typeof errorData.detail === 'object') {
          errorMessage = JSON.stringify(errorData.detail);
        } else {
          errorMessage = String(errorData.detail);
        }
      } else {
        errorMessage = `HTTP error ${response.status}`;
      }
      throw new ApiError(response.status, errorMessage);
    }

    return response.blob();
  }

  /**
   * Get available bot tokens (admin only).
   */
  async getBotTokens(isActive?: boolean): Promise<BotToken[]> {
    const params = new URLSearchParams();
    if (isActive !== undefined) params.append('is_active', isActive.toString());
    const query = params.toString();
    return this.request<BotToken[]>(`/admin/bot-tokens${query ? `?${query}` : ''}`);
  }

  /**
   * Create or schedule a broadcast (admin only).
   */
  async uploadBroadcastMedia(file: File): Promise<{ media_type: 'image'; media_url: string }> {
    const headers: Record<string, string> = {};
    const token = this.authToken || localStorage.getItem('telegram_auth_token');
    const isTelegramMiniApp = typeof window !== 'undefined' && !!window.Telegram?.WebApp;

    if (isTelegramMiniApp && this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    } else if (token) {
      headers['Authorization'] = `Bearer ${token}`;
      if (!this.authToken) {
        this.authToken = token;
      }
    } else if (this.initData) {
      headers['X-Telegram-Init-Data'] = this.initData;
    }

    const formData = new FormData();
    formData.append('media', file);

    const response = await fetch(`${API_BASE}/admin/broadcast-media`, {
      method: 'POST',
      headers,
      body: formData,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      let errorMessage: string;
      if (errorData.detail) {
        if (typeof errorData.detail === 'string') {
          errorMessage = errorData.detail;
        } else if (typeof errorData.detail === 'object') {
          errorMessage = JSON.stringify(errorData.detail);
        } else {
          errorMessage = String(errorData.detail);
        }
      } else {
        errorMessage = `HTTP error ${response.status}`;
      }
      throw new ApiError(response.status, errorMessage);
    }

    return response.json();
  }

  /**
   * Create or schedule a broadcast (admin only).
   */
  async createBroadcast(request: CreateBroadcastRequest): Promise<Broadcast> {
    return this.request<Broadcast>('/admin/broadcast', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * List scheduled broadcasts (admin only).
   */
  async getBroadcasts(status?: string, limit: number = 100): Promise<Broadcast[]> {
    const params = new URLSearchParams();
    if (status) params.append('status', status);
    params.append('limit', limit.toString());
    return this.request<Broadcast[]>(`/admin/broadcasts?${params.toString()}`);
  }

  /**
   * Get broadcast details (admin only).
   */
  async getBroadcast(broadcastId: string): Promise<Broadcast> {
    return this.request<Broadcast>(`/admin/broadcasts/${broadcastId}`);
  }

  /**
   * Update a scheduled broadcast (admin only).
   */
  async updateBroadcast(broadcastId: string, request: UpdateBroadcastRequest): Promise<Broadcast> {
    return this.request<Broadcast>(`/admin/broadcasts/${broadcastId}`, {
      method: 'PATCH',
      body: JSON.stringify(request),
    });
  }

  /**
   * Cancel a scheduled broadcast (admin only).
   */
  async cancelBroadcast(broadcastId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/admin/broadcasts/${broadcastId}`, {
      method: 'DELETE',
    });
  }

  // Admin API methods
  /**
   * Check if current user is an admin.
   */
  async checkAdminStatus(): Promise<{ is_admin: boolean }> {
    return this.request<{ is_admin: boolean }>('/admin/check');
  }

  /**
   * Get app statistics (admin only).
   */
  async getAdminStats(): Promise<{ total_users: number; active_users: number; total_promises: number }> {
    return this.request<{ total_users: number; active_users: number; total_promises: number }>('/admin/stats');
  }

  /**
   * Get LLM usage telemetry over the last N hours (admin only).
   */
  async getAdminLLMUsage(hours: number = 24): Promise<AdminLLMUsageResponse> {
    return this.request<AdminLLMUsageResponse>(`/admin/llm-usage?hours=${hours}`);
  }

  async getAdminLLMBackends(): Promise<AdminLLMBackendsResponse> {
    return this.request<AdminLLMBackendsResponse>('/admin/llm-backends');
  }

  async testAdminLLMBackend(request: {
    provider: string;
    model: string;
    role: 'router' | 'planner' | 'responder';
    parallel_count?: number;
  }): Promise<AdminLLMBackendTestResponse> {
    return this.request<AdminLLMBackendTestResponse>('/admin/llm-backends/test', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * List all templates (admin only, includes inactive).
   */
  async getAdminTemplates(): Promise<{ templates: PromiseTemplate[] }> {
    return this.request<{ templates: PromiseTemplate[] }>('/admin/templates');
  }

  /**
   * Generate a template draft from a prompt using AI (admin only).
   */
  async generateTemplateDraft(prompt: string): Promise<Partial<PromiseTemplate>> {
    return this.request<Partial<PromiseTemplate>>('/admin/templates/generate', {
      method: 'POST',
      body: JSON.stringify({ prompt }),
    });
  }

  /**
   * Create a new template (admin only).
   */
  async createTemplate(templateData: Partial<PromiseTemplate>): Promise<{ status: string; template_id: string }> {
    return this.request<{ status: string; template_id: string }>('/admin/templates', {
      method: 'POST',
      body: JSON.stringify(templateData),
    });
  }

  /**
   * Update an existing template (admin only).
   */
  async updateTemplate(templateId: string, templateData: Partial<PromiseTemplate>): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/admin/templates/${templateId}`, {
      method: 'PUT',
      body: JSON.stringify(templateData),
    });
  }

  /**
   * Delete a template (admin only).
   */
  async deleteTemplate(templateId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/admin/templates/${templateId}`, {
      method: 'DELETE',
    });
  }

  /**
   * Promote staging database to production (admin only).
   * This copies all staging data to production database.
   */
  async promoteStagingToProd(): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>('/admin/promote', {
      method: 'POST',
    });
  }

  // Template API methods
  /**
   * List templates with optional filters.
   */
  async getTemplates(category?: string, programKey?: string): Promise<{ templates: PromiseTemplate[] }> {
    const params = new URLSearchParams();
    if (category) params.append('category', category);
    if (programKey) params.append('program_key', programKey);
    const query = params.toString();
    return this.request<{ templates: PromiseTemplate[] }>(`/templates${query ? `?${query}` : ''}`);
  }

  async getExploreCatalog(): Promise<ExploreCatalog> {
    return this.request<ExploreCatalog>('/explore');
  }

  /**
   * Get template details with unlock status.
   */
  async getTemplate(templateId: string): Promise<TemplateDetail> {
    return this.request<TemplateDetail>(`/templates/${templateId}`);
  }

  /**
   * Get users using a template (for "used by" badges).
   */
  async getTemplateUsers(templateId: string, limit: number = 8): Promise<{ users: Array<{ user_id: string; first_name?: string; username?: string; avatar_path?: string; avatar_file_unique_id?: string }>; total: number }> {
    return this.request<{ users: Array<{ user_id: string; first_name?: string; username?: string; avatar_path?: string; avatar_file_unique_id?: string }>; total: number }>(`/templates/${templateId}/users?limit=${limit}`);
  }

  /**
   * Subscribe to a template (creates promise + instance).
   */
  async subscribeTemplate(templateId: string, request?: SubscribeTemplateRequest): Promise<SubscribeTemplateResponse> {
    return this.request<SubscribeTemplateResponse>(`/templates/${templateId}/subscribe`, {
      method: 'POST',
      body: JSON.stringify(request || {}),
    });
  }

  /**
   * List active template instances.
   */
  async getActiveInstances(): Promise<{ instances: PromiseInstance[] }> {
    return this.request<{ instances: PromiseInstance[] }>('/instances/active');
  }

  /**
   * Record a check-in for a promise (count-based templates).
   */
  async checkinPromise(promiseId: string, request?: CheckinRequest): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/promises/${promiseId}/checkin`, {
      method: 'POST',
      body: JSON.stringify(request || {}),
    });
  }

  /**
   * Update weekly note for a promise instance.
   */
  async updateWeeklyNote(promiseId: string, request: WeeklyNoteRequest): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/promises/${promiseId}/weekly-note`, {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * Log a distraction event (for budget templates).
   */
  async logDistraction(request: LogDistractionRequest): Promise<{ status: string; event_uuid: string; message: string }> {
    return this.request<{ status: string; event_uuid: string; message: string }>('/distractions', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * Get weekly distraction summary.
   */
  async getWeeklyDistractions(refTime?: string, category?: string): Promise<WeeklyDistractionsResponse> {
    const params = new URLSearchParams();
    if (refTime) params.append('ref_time', refTime);
    if (category) params.append('category', category);
    const query = params.toString();
    return this.request<WeeklyDistractionsResponse>(`/distractions/weekly${query ? `?${query}` : ''}`);
  }

  // Promise suggestions
  async createSuggestion(request: CreateSuggestionRequest): Promise<{ status: string; suggestion_id: string }> {
    return this.request<{ status: string; suggestion_id: string }>('/suggestions', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  async getSuggestionsInbox(): Promise<{ suggestions: PromiseSuggestion[] }> {
    return this.request<{ suggestions: PromiseSuggestion[] }>('/suggestions/inbox');
  }

  async getSuggestionsOutbox(): Promise<{ suggestions: PromiseSuggestion[] }> {
    return this.request<{ suggestions: PromiseSuggestion[] }>('/suggestions/outbox');
  }

  async acceptSuggestion(suggestionId: string): Promise<{ status: string; message: string; promise_id: string; instance_id: string }> {
    return this.request<{ status: string; message: string; promise_id: string; instance_id: string }>(`/suggestions/${suggestionId}/accept`, {
      method: 'POST',
    });
  }

  async declineSuggestion(suggestionId: string): Promise<{ status: string; message: string }> {
    return this.request<{ status: string; message: string }>(`/suggestions/${suggestionId}/decline`, {
      method: 'POST',
    });
  }

  /**
   * Create a promise for a user (admin only).
   */
  async createPromiseForUser(request: CreatePromiseForUserRequest): Promise<{ status: string; promise_id: string; message: string }> {
    return this.request<{ status: string; promise_id: string; message: string }>('/admin/promises', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  /**
   * Get reminders for a promise.
   */
  async getPromiseReminders(promiseId: string): Promise<{ reminders: any[] }> {
    return this.request<{ reminders: any[] }>(`/promises/${promiseId}/reminders`);
  }

  /**
   * Update reminders for a promise.
   */
  async updatePromiseReminders(promiseId: string, reminders: any[]): Promise<{ status: string; message: string; reminders_count: number }> {
    return this.request<{ status: string; message: string; reminders_count: number }>(`/promises/${promiseId}/reminders`, {
      method: 'PUT',
      body: JSON.stringify({ reminders }),
    });
  }

  /**
   * Start a test run (admin only).
   */
  async startTestRun(testSuite: 'pytest' | 'scenarios' | 'both'): Promise<{ run_id: string; status: string; test_suite: string }> {
    return this.request<{ run_id: string; status: string; test_suite: string }>('/admin/tests/run', {
      method: 'POST',
      body: JSON.stringify({ test_suite: testSuite }),
    });
  }

  /**
   * Get test run report (admin only).
   */
  async getFollowGraph(limit: number = 2000): Promise<FollowGraphData> {
    return this.request(`/admin/graph/follow?limit=${limit}`);
  }

  async getTestReport(runId: string): Promise<{
    run_id: string;
    status: string;
    test_suite: string;
    started_at: string;
    completed_at?: string;
    exit_code?: number;
    report_content?: string;
  }> {
    return this.request(`/admin/tests/report/${runId}`);
  }

  // ---------------------------------------------------------------------------
  // Plan Sessions
  // ---------------------------------------------------------------------------

  async getPlanSessions(promiseId: string): Promise<import('../types').PlanSession[]> {
    return this.request(`/promises/${promiseId}/plan-sessions`);
  }

  getMentorAccess(signal?: AbortSignal): Promise<MentorAccess> {
    return this.request('/mentor/access', { signal });
  }

  getStudyExamEvents(signal?: AbortSignal): Promise<StudyExamEvent[]> {
    return this.request('/study-exams', { signal });
  }

  getMentorPlan(learnerId: string, signal?: AbortSignal): Promise<MentorPlan> {
    return this.request(`/mentor/plans/${encodeURIComponent(learnerId)}`, { signal });
  }

  revokeMentorAccess(mentorId: string): Promise<void> {
    return this.request(`/mentor/access/${encodeURIComponent(mentorId)}`, { method: 'DELETE' });
  }

  async getUpcomingPlanSessions(): Promise<import('../types').UpcomingPlanSession[]> {
    return this.request('/plan-sessions/upcoming');
  }

  async getPlanSession(sessionId: number): Promise<import('../types').UpcomingPlanSession> {
    return this.request(`/plan-sessions/${sessionId}`);
  }

  async getGoogleCalendarAuthorizationUrl(sessionId: number): Promise<{ url: string }> {
    return this.request(`/google-calendar/sessions/${sessionId}/authorization-url`, {
      method: 'POST',
    });
  }

  async getGoogleCalendarAvailability(): Promise<{ enabled: boolean }> {
    return this.request('/google-calendar/availability');
  }

  /**
   * Plan a time without naming a promise first — "watch it tonight".
   * A promise can be attached later; it is a grouping, not a prerequisite.
   */
  async createStandalonePlanSession(
    body: import('../types').PlanSessionIn,
  ): Promise<import('../types').PlanSession> {
    return this.request('/plan-sessions', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  async createPlanSession(promiseId: string, data: import('../types').PlanSessionIn): Promise<import('../types').PlanSession> {
    return this.request(`/promises/${promiseId}/plan-sessions`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updatePlanSessionStatus(sessionId: number, status: string, activityAlreadyLogged = false, actualDurationMin?: number): Promise<import('../types').PlanSession> {
    return this.request(`/plan-sessions/${sessionId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status, activity_already_logged: activityAlreadyLogged, actual_duration_min: actualDurationMin }),
    });
  }

  async togglePlanChecklistItem(sessionId: number, itemId: number, done: boolean): Promise<import('../types').PlanSession> {
    return this.request(`/plan-sessions/${sessionId}/checklist/${itemId}`, {
      method: 'PATCH',
      body: JSON.stringify({ done }),
    });
  }

  async deletePlanSession(sessionId: number): Promise<void> {
    return this.request(`/plan-sessions/${sessionId}`, { method: 'DELETE' });
  }

  async updatePlanSession(sessionId: number, data: { title?: string; planned_start?: string; planned_duration_min?: number; notes?: string; reminder_enabled?: boolean; reminder_offset_min?: number }): Promise<import('../types').PlanSession> {
    return this.request(`/plan-sessions/${sessionId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  }

  // ---------------------------------------------------------------------------
  // Challenges (interactive challenge engine — see docs/CHALLENGES_DESIGN.md)
  // ---------------------------------------------------------------------------

  async listChallenges(): Promise<import('../types').ChallengeSummary[]> {
    return this.request('/challenges');
  }

  async getChallenge(challengeId: string): Promise<import('../types').ChallengeSummary> {
    return this.request(`/challenges/${challengeId}`);
  }

  async getChallengeBySource(sourceKey: string): Promise<import('../types').ChallengeSummary> {
    return this.request(`/challenges/by-source/${encodeURIComponent(sourceKey)}`);
  }

  async joinChallenge(challengeId: string, source?: string): Promise<import('../types').ChallengeSummary> {
    return this.request(`/challenges/${challengeId}/join`, {
      method: 'POST',
      body: JSON.stringify({ source: source ?? null }),
    });
  }

  /** The next due deck, or null when the user is caught up (backend returns 404). */
  async getDueDeck(challengeId: string): Promise<import('../types').ChallengeDeck | null> {
    try {
      return await this.request<import('../types').ChallengeDeck>(`/challenges/${challengeId}/deck`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }

  async completeChallengeDeck(
    challengeId: string,
    deckId: string,
    answers: import('../types').ChallengeAnswer[],
  ): Promise<import('../types').ChallengeCompleteResult> {
    return this.request(`/challenges/${challengeId}/decks/${deckId}/complete`, {
      method: 'POST',
      body: JSON.stringify({ answers }),
    });
  }

  async getChallengeLeaderboard(challengeId: string): Promise<import('../types').ChallengeLeaderboardEntry[]> {
    return this.request(`/challenges/${challengeId}/leaderboard`);
  }

  // --- Flashcards (spaced repetition) --------------------------------------

  async getFlashcardQueue(deckId?: string, limit = 50, selection?: import('../types').FlashcardDeckSelection): Promise<import('../types').FlashcardQueue> {
    if (selection) {
      return this.request('/flashcards/queue/selection', {
        method: 'POST',
        body: JSON.stringify({
          limit,
          deck_ids: selection.deckIds,
          exclude_deck_ids: selection.excludeDeckIds,
        }),
      });
    }
    const params = new URLSearchParams({ limit: String(limit) });
    if (deckId) params.set('deck_id', deckId);
    return this.request(`/flashcards/queue?${params.toString()}`);
  }

  /** rating: 1=Again 2=Hard 3=Good 4=Easy */
  async reviewFlashcard(
    cardId: string,
    rating: import('../types').FlashcardRating,
    durationMs?: number,
    selection?: import('../types').FlashcardDeckSelection,
  ): Promise<import('../types').FlashcardReviewResult> {
    return this.request('/flashcards/review', {
      method: 'POST',
      body: JSON.stringify({
        card_id: cardId, rating, duration_ms: durationMs,
        deck_ids: selection?.deckIds, exclude_deck_ids: selection?.excludeDeckIds,
      }),
    });
  }

  async getFlashcardDecks(): Promise<import('../types').FlashcardDeck[]> {
    return this.request('/flashcards/decks');
  }

  /** Every deck with its parent and subtree counts — Library picks the level. */
  async getDeckTree(): Promise<import('../types').LibraryDeck[]> {
    return this.request('/flashcards/decks/tree');
  }

  /** Top-level decks with due/new/total, for study entry points. */
  async getFlashcardSummary(): Promise<import('../types').FlashcardDeckSummary[]> {
    return this.request('/flashcards/summary');
  }

  async getFlashcardNotes(params: { deckId?: string; search?: string; limit?: number } = {}):
    Promise<import('../types').FlashcardNote[]> {
    const query = new URLSearchParams();
    if (params.deckId) query.set('deck_id', params.deckId);
    if (params.search) query.set('search', params.search);
    if (params.limit) query.set('limit', String(params.limit));
    const suffix = query.toString();
    return this.request(`/flashcards/notes${suffix ? `?${suffix}` : ''}`);
  }

  async draftFlashcards(payload: { note_ids?: string[]; new_fields?: import('../types').FlashcardFields }):
    Promise<{ suggestions: Array<{ id: string; fields: import('../types').FlashcardFields; warning: string }> }> {
    return this.request('/flashcards/drafts', {
      method: 'POST', body: JSON.stringify(payload),
    });
  }

  async applyFlashcardDrafts(items: Array<{
    note_id: string;
    expected_fields: Record<'front' | 'back' | 'example' | 'note_fa', string>;
    fields: Record<'front' | 'back' | 'example' | 'note_fa', string>;
  }>): Promise<{ updated: number }> {
    return this.request('/flashcards/drafts/apply', {
      method: 'POST', body: JSON.stringify({ items }),
    });
  }

  async createFlashcardNote(
    payload: import('../types').CreateFlashcardNoteRequest
  ): Promise<import('../types').FlashcardNote> {
    return this.request('/flashcards/notes', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  /** Build a card (headword, grammar, meaning, sentence + translation) for preview. */
  async enrichFlashcard(payload: {
    word: string;
    context?: string;
    source_language?: string;
    target_language?: string;
  }): Promise<{
    available: boolean;
    headword?: string;
    grammar?: string;
    translation?: string;
    sentence?: string;
    sentence_translation?: string;
    usage_note?: string;
  }> {
    return this.request('/flashcards/enrich', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  /** Words the user saved to decks from one document, in page order. */
  async getContentWords(contentId: string): Promise<{ items: import('../types').ContentWord[] }> {
    return this.request(`/flashcards/content-notes?content_id=${encodeURIComponent(contentId)}`);
  }

  /**
   * Translate a word or phrase for the "add to deck" sheet. Same endpoint the
   * video player's word tools use — kept generic so the PDF reader can reuse it.
   */
  async lookupFlashcardWord(payload: {
    word: string;
    context?: string;
    source_language?: string;
    target_language?: string;
  }): Promise<{ available: boolean; translation?: string }> {
    return this.request('/flashcards/lookup', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async updateFlashcardNote(
    noteId: string,
    payload: import('../types').UpdateFlashcardNoteRequest
  ): Promise<import('../types').FlashcardNote> {
    return this.request(`/flashcards/notes/${noteId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  async deleteFlashcardNote(noteId: string): Promise<{ ok: boolean }> {
    return this.request(`/flashcards/notes/${noteId}`, { method: 'DELETE' });
  }

  // ---------------------------------------------------------------------------
  // Public club profile — the only endpoint that answers without a session.
  // Auth headers are still sent when we have them, so a logged-in visitor gets
  // the member-only extras (group invite link) on the same page.
  // ---------------------------------------------------------------------------

  async getPublicClub(clubRef: string): Promise<import('../types').PublicClubProfile> {
    return this.request(`/public/clubs/${encodeURIComponent(clubRef)}`);
  }
}

/**
 * Custom error class for API errors.
 */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

// Export singleton instance
export const apiClient = new ApiClient();

// Load auth token from localStorage on initialization
apiClient.loadAuthToken();
