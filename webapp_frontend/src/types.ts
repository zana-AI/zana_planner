/**
 * Type definitions for the Zana Web App
 */

// Telegram Web App types
export interface TelegramWebApp {
  initData: string;
  initDataUnsafe: {
    query_id?: string;
    user?: TelegramUser;
    auth_date?: number;
    hash?: string;
    start_param?: string;
  };
  version: string;
  platform: string;
  colorScheme: 'light' | 'dark';
  themeParams: {
    bg_color?: string;
    text_color?: string;
    hint_color?: string;
    link_color?: string;
    button_color?: string;
    button_text_color?: string;
    secondary_bg_color?: string;
  };
  isExpanded: boolean;
  viewportHeight: number;
  viewportStableHeight: number;
  headerColor: string;
  backgroundColor: string;
  isClosingConfirmationEnabled: boolean;
  ready: () => void;
  expand: () => void;
  requestFullscreen?: () => void;
  exitFullscreen?: () => void;
  close: () => void;
  openTelegramLink: (url: string) => void;
  openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
  MainButton: {
    text: string;
    color: string;
    textColor: string;
    isVisible: boolean;
    isActive: boolean;
    isProgressVisible: boolean;
    setText: (text: string) => void;
    onClick: (callback: () => void) => void;
    offClick: (callback: () => void) => void;
    show: () => void;
    hide: () => void;
    enable: () => void;
    disable: () => void;
    showProgress: (leaveActive?: boolean) => void;
    hideProgress: () => void;
  };
  BackButton: {
    isVisible: boolean;
    onClick: (callback: () => void) => void;
    offClick: (callback: () => void) => void;
    show: () => void;
    hide: () => void;
  };
  HapticFeedback: {
    impactOccurred: (style: 'light' | 'medium' | 'heavy' | 'rigid' | 'soft') => void;
    notificationOccurred: (type: 'error' | 'success' | 'warning') => void;
    selectionChanged: () => void;
  };
  setHeaderColor: (color: string) => void;
  setBackgroundColor: (color: string) => void;
}

export interface TelegramUser {
  id: number;
  is_bot?: boolean;
  first_name: string;
  last_name?: string;
  username?: string;
  language_code?: string;
  is_premium?: boolean;
  photo_url?: string;
}

// Session and navigation UI contracts
export type SessionMode = 'telegram_mini_app' | 'browser_token' | 'unauthenticated';
export type AppNavKey = 'today' | 'community' | 'explore' | 'library';

export interface AppNavItem {
  key: AppNavKey;
  label: string;
  to: string;
}

// Challenges (interactive challenge engine — see docs/CHALLENGES_DESIGN.md)
export type ChallengeActivityType = 'flashcard' | 'multiple_choice';

export interface ChallengeSummary {
  challenge_id: string;
  host_user_id: string;
  host_name: string;
  title: string;
  description?: string | null;
  activity_type: ChallengeActivityType;
  cadence: string;
  visibility: string;
  status: string;
  participant_count: number;
  joined: boolean;
}

export interface ChallengeItemPublic {
  item_id: string;
  position: number;
  front: string;
  example?: string | null;
  back?: string | null;       // flashcards only
  options?: string[] | null;  // multiple_choice only
}

export interface ChallengeDeck {
  deck_id: string;
  title: string;
  activity_type: ChallengeActivityType;
  items: ChallengeItemPublic[];
}

export interface ChallengeAnswer {
  item_id: string;
  response: string;           // MCQ: chosen option · flashcard: 'knew' | 'didnt'
  time_ms?: number;
}

export interface ChallengeCompleteResult {
  deck_id: string;
  total: number;
  correct: number;
  score_pct: number;
  streak: number;
}

export interface ChallengeLeaderboardEntry {
  rank: number;
  user_id: string;
  name: string;
  /** Credit-minutes earned in the window. The board is ranked by this. */
  credits?: number;
  /** Average accuracy — the tie-break, not the ranking. */
  score_percent: number;
  streak: number;
  active_days: number;
}

// API Response types
export interface SessionData {
  date: string;
  hours: number;
  count?: number;
  notes?: string[];  // Optional array of notes for actions on this date
}

export interface PromiseData {
  text: string;
  hours_promised: number;
  hours_spent: number;
  sessions: SessionData[];
  visibility?: string; // "private" | "public"
  recurring?: boolean;
  metric_type?: 'hours' | 'count';
  target_value?: number;
  target_direction?: 'at_least' | 'at_most';
  template_kind?: 'commitment' | 'budget';
  achieved_value?: number;
  start_date?: string; // ISO date string (YYYY-MM-DD)
  end_date?: string; // ISO date string (YYYY-MM-DD)
  planned_sessions_count?: number;
  next_session_start?: string | null;
  /** The due one if any, else the first — kept singular for older consumers. */
  daily_activity?: PromiseDailyActivity | null;
  /** Every challenge backing this promise. A promise can own several. */
  quizzes?: PromiseDailyActivity[];
  decks?: PromiseDeck[];
  /** Credit-minutes earned this week from quizzes and reviews. */
  credits_minutes?: number;
}

// A vocabulary deck owned by this promise. Counts cover the deck's whole
// subtree, so a parent deck reports what its children hold.
export interface PromiseDeck {
  deck_id: string;
  name: string;
  due: number;
  new: number;
  total: number;
}

// Challenge quiz attached to a promise, surfaced on the My Week badge.
export interface PromiseDailyActivity {
  type: 'quiz';
  challenge_id: string;
  /** The challenge's own name — needed once a promise carries more than one. */
  title?: string;
  deck_id?: string | null;
  status: 'due' | 'done';
  score?: number | null;
}

export interface WeeklyReportData {
  week_start: string;
  week_end: string;
  total_promised: number;
  total_spent: number;
  promises: Record<string, PromiseData>;
}

export interface UserInfo {
  user_id: number;
  timezone: string;
  language: string;
  first_name?: string;
  voice_mode?: string | null;
}

export interface PublicPromiseBadge {
  promise_id: string;
  text: string;
  hours_promised: number;
  hours_spent: number;
  weekly_hours: number;
  streak: number;
  progress_percentage: number;
  metric_type: string;
  target_value: number;
  achieved_value: number;
}

export interface PublicUser {
  user_id: string;
  first_name?: string;
  last_name?: string;
  display_name?: string;
  username?: string;
  avatar_path?: string;
  avatar_file_unique_id?: string;
  activity_count: number;
  weekly_activity_count?: number;
  last_activity_at_utc?: string;
  promise_count: number;
  last_seen_utc?: string;
  public_promises?: PublicPromiseBadge[];
}

export interface PublicUsersResponse {
  users: PublicUser[];
  total: number;
}

export interface PublicActivityActor {
  user_id: string;
  first_name?: string;
  last_name?: string;
  display_name?: string;
  username?: string;
  avatar_path?: string;
  avatar_file_unique_id?: string;
  weekly_activity_count?: number;
  last_activity_at_utc?: string;
}

export interface PublicActivityItem {
  activity_id: string;
  action_type: string;
  action_label: string;
  duration_minutes?: number;
  timestamp_utc: string;
  promise_id?: string;
  promise_text?: string;
  actor: PublicActivityActor;
}

export interface PublicActivityResponse {
  items: PublicActivityItem[];
  total: number;
}

export interface ClubSummary {
  club_id: string;
  name: string;
  visibility: 'private' | 'public';
  role: string;
  member_count: number;
  members: {
    user_id: string;
    first_name?: string;
    username?: string;
    avatar_path?: string;
  }[];
  telegram_status: 'not_connected' | 'pending_admin_setup' | 'ready' | 'connected';
  telegram_invite_link?: string;
  external_url?: string;
  promise_id?: string;
  promise_uuid?: string;
  promise_text?: string;
  promise_count?: number;
  target_count_per_week?: number;
  reminder_time?: string;
  language?: string;
  timezone?: string;
  leaderboard_time?: string;
  description?: string;
  club_goal?: string;
  vibe?: string;
  checkin_what_counts?: string;
}

export interface ClubSharedContent {
  content_id: string;
  title: string;
  provider: string;
  content_type: string;
  language?: string | null;
  duration_seconds?: number | null;
  thumbnail_url?: string | null;
  club_id: string;
  club_name: string;
  shared_by: string;
  created_at: string;
  saved_status?: string | null;
  can_remove: boolean;
  path: string;
}

export interface ClubLeaderboardPromiseSummary {
  promise_uuid: string;
  promise_text: string;
  metric_type: string;
  target_value: number;
}

export interface ClubLeaderboardBreakdown {
  promise_uuid: string;
  promise_text: string;
  metric_type: string;
  target_value: number;
  achieved_value: number;
  active_days: number;
  duration_hours: number;
  checkin_count: number;
  progress_percent: number;
}

export interface ClubLeaderboardDailyActivity {
  date: string;
  active: boolean;
  checkins: number;
  duration_hours: number;
  score_percent: number;
}

export interface ClubLeaderboardMember {
  rank: number;
  user_id: string;
  first_name?: string;
  username?: string;
  avatar_path?: string;
  score_percent: number;
  active_days: number;
  duration_hours: number;
  checkin_count: number;
  freeze_streak: number;
  last_activity_at_utc?: string;
  daily_activity: ClubLeaderboardDailyActivity[];
  breakdown: ClubLeaderboardBreakdown[];
}

export interface ClubLeaderboardResponse {
  club_id: string;
  window: string;
  window_start: string;
  window_end: string;
  member_count: number;
  promise_count: number;
  average_score_percent: number;
  promises: ClubLeaderboardPromiseSummary[];
  members: ClubLeaderboardMember[];
}

export interface ClubsResponse {
  clubs: ClubSummary[];
  total: number;
}

export interface ClubContextIngestResponse {
  club: ClubSummary;
  extracted: {
    description?: string | null;
    club_goal?: string | null;
    vibe?: string | null;
    checkin_what_counts?: string | null;
  };
  follow_up_questions: string[];
  used_llm: boolean;
  image_count: number;
  image_error?: string | null;
}

export interface AdminClubSetupSummary extends ClubSummary {
  owner_user_id: string;
  owner_name?: string;
  created_at_utc?: string;
  telegram_requested_at_utc?: string;
  telegram_ready_at_utc?: string;
  description?: string;
  club_goal?: string;
  vibe?: string;
  checkin_what_counts?: string;
  club_status?: string;
}

export interface AdminClubSetupResponse {
  clubs: AdminClubSetupSummary[];
  total: number;
}

export interface AdminReserveGroup {
  label: string;
  chat_id: number;
  original_title: string;
  status: 'available' | 'assigning' | 'allocated' | 'needs_review' | 'disabled';
  club_id?: string | null;
  member_count_at_check: number;
  verified_at_utc?: string | null;
  cleanliness_attested_at_utc?: string | null;
  cleanliness_attested_by_user_id?: number | null;
  allocated_at_utc?: string | null;
  last_error?: string | null;
}

export interface AdminReserveGroupResponse {
  reserves: AdminReserveGroup[];
  total: number;
}

export interface CreateClubRequest {
  name: string;
  visibility: 'private' | 'public';
  promise_text: string;
  target_count_per_week: number;
}

// Admin types
export interface AdminUser {
  user_id: string;
  first_name?: string;
  last_name?: string;
  username?: string;
  non_latin_name?: string;
  latin_name?: string;
  last_seen_utc?: string;
  timezone?: string;
  language?: string;
  promise_count?: number;
  activity_count?: number;
  is_hidden?: boolean;
}

export interface AdminUsersResponse {
  users: AdminUser[];
  total: number;
}

export type ContentVisibility = 'private' | 'club' | 'public';

export interface AdminContentItem {
  id: string;
  kind: 'content' | 'deck' | 'challenge';
  title: string;
  description?: string;
  content_type?: string;
  provider?: string;
  url?: string;
  owner_user_id?: string;
  owner_name?: string;
  visibility: ContentVisibility;
  club_id?: string;
  club_name?: string;
  parent_id?: string;
  path?: string;
  item_count: number;
  user_count: number;
  updated_at?: string;
}

export interface AdminContentResponse {
  items: AdminContentItem[];
  total: number;
  admin_user_id: string;
}

export interface AdminContentClub {
  club_id: string;
  name: string;
}

export interface ConversationMessage {
  id: number;
  user_id: string;
  chat_id?: string;
  message_id?: number;
  message_type: 'user' | 'bot';
  content: string;
  created_at_utc: string;
}

export interface ConversationResponse {
  messages: ConversationMessage[];
}

export interface Broadcast {
  broadcast_id: string;
  admin_id: string;
  message: string;
  target_user_ids: number[];
  scheduled_time_utc: string;
  status: 'pending' | 'completed' | 'cancelled';
  bot_token_id?: string;
  media_type?: 'image' | 'video';
  media_url?: string;
  created_at: string;
  updated_at: string;
}

export interface CreateBroadcastRequest {
  message: string;
  target_user_ids: number[];
  scheduled_time_utc?: string;
  bot_token_id?: string;
  translate_to_user_language?: boolean;
  source_language?: string;
  media_type?: 'image' | 'video';
  media_url?: string;
}

export interface BotToken {
  bot_token_id: string;
  bot_username?: string;
  is_active: boolean;
  description?: string;
  created_at_utc: string;
  updated_at_utc: string;
}

export interface UpdateBroadcastRequest {
  message?: string;
  target_user_ids?: number[];
  scheduled_time_utc?: string;
  media_type?: 'image' | 'video';
  media_url?: string;
}

// Template types (simplified schema)
export interface PromiseTemplate {
  template_id: string;
  title: string;
  description?: string;
  category: string;
  target_value: number;
  metric_type: 'hours' | 'count';
  emoji?: string;
  created_by_user_id?: string;
  is_active: number;
  created_at_utc: string;
  updated_at_utc: string;
  unlocked?: boolean;
  lock_reason?: string;
}

// TemplateDetail is now just an alias for PromiseTemplate (simplified schema)
export type TemplateDetail = PromiseTemplate;

export interface ExploreItem { tags?: string[]; is_saved?: boolean; id: string; title: string; type: string; order: number; published: boolean; url?: string | null; native_ref?: string | null; image?: string | null; description?: string | null; creator?: string | null; content_id?: string | null; language?: string | null; level?: string | null; class_offer?: string | null; starter?: boolean; subtitles_available?: boolean; subtitle_language?: string | null; duration_seconds?: number | null; estimated_read_seconds?: number | null; }
export interface ExploreTopic { id: string; title: string; order: number; published: boolean; items: ExploreItem[]; }
export interface ExploreCategory { id: string; title: string; icon?: string | null; accent?: string | null; language?: string | null; order: number; published: boolean; topics: ExploreTopic[]; }
export interface ExploreClub { club_id: string; name: string; description?: string | null; joined: boolean; }
export interface ExploreCatalog { version: number; categories: ExploreCategory[]; clubs?: ExploreClub[]; metadata_available?: boolean; clubs_available?: boolean; }

export interface SubscribeTemplateRequest {
  start_date?: string;
  target_date?: string;
  target_value?: number;
  visibility?: 'public' | 'private';
}

export interface SubscribeTemplateResponse {
  status: string;
  instance_id: string;
  promise_id: string;
  promise_uuid: string;
  start_date: string;
  end_date?: string;
}

export interface PromiseInstance {
  instance_id: string;
  user_id: string;
  template_id: string;
  promise_uuid: string;
  status: 'active' | 'completed' | 'abandoned';
  metric_type: 'hours' | 'count';
  target_value: number;
  estimated_hours_per_unit: number;
  start_date: string;
  end_date?: string;
  created_at_utc: string;
  updated_at_utc: string;
  title: string;
  category: string;
  template_kind: 'commitment' | 'budget';
  target_direction: 'at_least' | 'at_most';
}

export interface CheckinRequest {
  action_datetime?: string;
}

export interface WeeklyNoteRequest {
  week_start: string;
  note?: string;
}

export interface LogDistractionRequest {
  category: string;
  minutes: number;
  at_utc?: string;
}

export interface WeeklyDistractionsResponse {
  total_minutes: number;
  total_hours: number;
  event_count: number;
}

// Promise suggestion types
export interface PromiseSuggestion {
  suggestion_id: string;
  from_user_id: string;
  from_user_name?: string;
  to_user_id: string;
  to_user_name?: string;
  status: 'pending' | 'accepted' | 'declined' | 'cancelled';
  template_id?: string;
  draft_json?: string;
  message?: string;
  created_at_utc: string;
  responded_at_utc?: string;
}

export interface CreateSuggestionRequest {
  to_user_id: string;
  template_id?: string;
  freeform_text?: string;
  message?: string;
}

export interface CreatePromiseRequest {
  text: string;
  hours_per_week: number;
  recurring?: boolean;
  start_date?: string;
  end_date?: string;
  visibility?: 'private' | 'public';
}

// Admin create promise types
export interface DayReminder {
  weekday: number; // 0-6 (Monday-Sunday)
  time: string; // HH:MM format
  enabled: boolean;
}

export interface CreatePromiseForUserRequest {
  target_user_id: number;
  text: string;
  hours_per_week: number;
  recurring?: boolean;
  start_date?: string; // ISO date string (YYYY-MM-DD)
  end_date?: string; // ISO date string (YYYY-MM-DD)
  visibility?: 'private' | 'followers' | 'clubs' | 'public';
  description?: string;
  reminders?: DayReminder[];
}

// Extended PromiseData to include metric fields
export interface PromiseData {
  text: string;
  hours_promised: number;
  hours_spent: number;
  sessions: SessionData[];
  visibility?: string;
  recurring?: boolean;
  metric_type?: 'hours' | 'count';
  target_value?: number;
  target_direction?: 'at_least' | 'at_most';
  template_kind?: 'commitment' | 'budget';
  achieved_value?: number;
  start_date?: string; // ISO date string (YYYY-MM-DD)
  end_date?: string; // ISO date string (YYYY-MM-DD)
}

// Content consumption manager
export interface Content {
  id: string;
  canonical_url: string;
  original_url: string;
  provider: string;
  content_type: 'video' | 'audio' | 'text' | 'other';
  title?: string;
  description?: string;
  author_channel?: string;
  language?: string;
  published_at?: string;
  duration_seconds?: number;
  estimated_read_seconds?: number;
  thumbnail_url?: string;
  metadata_json?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface UserContent {
  id: string;
  user_id: string;
  content_id: string;
  status: 'saved' | 'in_progress' | 'completed' | 'archived';
  added_at: string;
  last_interaction_at?: string;
  completed_at?: string;
  last_position?: number;
  position_unit?: 'seconds' | 'ratio';
  progress_ratio?: number;
  total_consumed_seconds?: number;
  notes?: string;
  rating?: number;
}

export interface UserContentWithDetails extends Content, UserContent {
  user_content_id?: string;
  /** Active clubs sharing this item; one Library card is shown per content ID. */
  club_ids?: string[] | null;
  club_names?: string[] | null;
  thumbnail_asset_id?: string;
  /** A cached YouTube transcript with at least one subtitle cue is available. */
  has_subtitles?: boolean;
  bucket_count?: number;
  buckets?: number[];
}

export interface HeatmapData {
  bucket_count: number;
  buckets: number[];
}

export interface MyContentsFacets {
  status?: Record<string, number>;
  content_type?: Record<string, number>;
  language?: Record<string, number>;
}

export interface ConsumeEventRequest {
  content_id: string;
  start_position: number;
  end_position: number;
  position_unit: 'seconds' | 'ratio';
  started_at?: string;
  ended_at?: string;
  client?: string;
}

export interface MyContentsResponse {
  items: UserContentWithDetails[];
  count: number;
  next_cursor?: string | null;
  facets?: MyContentsFacets;
}

export interface PodcastOpenResponse {
  title?: string;
  show?: string;
  artwork_url?: string;
  audio_url: string;
  embed_url?: string;
  source_url: string;
  share_url?: string;
  has_transcript: boolean;
  last_position?: number;
}

export interface TranscriptCue {
  start: number;
  end: number;
  text: string;
}

export interface PodcastTranscriptResponse {
  cues: TranscriptCue[];
  language?: string | null;
  publisher_url?: string;
}

export interface PdfOpenResponse extends HeatmapData {
  content_id: string;
  asset_id: string;
  pdf_url: string;
  expires_at: string;
  last_position?: number;
  progress_ratio: number;
  title?: string;
  language?: string;
  /** Set when this content is shared to a club — the reader uses it to poll for co-readers' highlights. */
  club_id?: string | null;
  /** True when the caller owns the club this content is shared to (i.e. is the teacher). */
  is_teacher?: boolean;
}

/** A word saved to a deck from one document; `page` is 0-based. */
export interface ContentWord {
  note_id: string;
  front: string;
  back: string;
  page: number | null;
  deck_id: string;
  deck_name: string;
}

/** One club member's engagement with a shared content item, for the teacher's roster view. */
export interface ContentCoReader {
  user_id: string;
  name: string;
  progress_ratio: number;
  total_consumed_seconds: number;
  highlight_count: number;
  annotation_count?: number;
  last_interaction_at?: string | null;
}

export interface PdfHighlightRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface PdfHighlight {
  id: string;
  user_id: string;
  content_id: string;
  asset_id: string;
  page_index: number;
  rects_json: PdfHighlightRect[];
  selected_text?: string;
  note?: string;
  club_visible?: boolean;
  color?: string;
  created_at: string;
  updated_at: string;
  copied_from_highlight_id?: string;
  migration_status?: string;
  /** Present on shared (club) content: who made it and whether it's the viewer's own. */
  author_name?: string;
  is_mine?: boolean;
  is_teacher_author?: boolean;
}

export interface CreatePdfHighlightRequest {
  asset_id: string;
  page_index: number;
  rects: PdfHighlightRect[];
  selected_text?: string;
  note?: string;
  color?: string;
}

export interface UpdatePdfHighlightRequest {
  rects?: PdfHighlightRect[];
  selected_text?: string;
  note?: string;
  color?: string;
  club_visible?: boolean;
}

// Focus Timer / Pomodoro types
export interface FocusSession {
  session_id: string;
  promise_id: string;
  promise_text?: string;
  status: 'running' | 'paused' | 'finished' | 'aborted';
  started_at: string; // ISO datetime
  expected_end_utc: string; // ISO datetime
  planned_duration_minutes: number;
  timer_kind: 'focus' | 'break';
  elapsed_seconds?: number; // Current elapsed time if running/paused
}

// -- Follow Graph (admin) -------------------------------------
export interface FollowGraphNode {
  id: string;
  username: string | null;
  first_name: string | null;
  follower_count: number;
  following_count: number;
}

export interface FollowGraphEdge {
  source: string;
  target: string;
}

export interface FollowGraphData {
  nodes: FollowGraphNode[];
  edges: FollowGraphEdge[];
  total_edges: number;
  total_nodes: number;
}

// ---------------------------------------------------------------------------
// Plan Sessions
// ---------------------------------------------------------------------------

export interface PlanChecklistItem {
  id: number;
  text: string;
  done: boolean;
  position: number;
}

export interface PlanSession {
  id: number;
  /** Null for a session that is not filed under a promise — see migration 037. */
  promise_uuid: string | null;
  /** The content this session is for, when it is for one. */
  content_id?: string | null;
  title: string | null;
  status: 'planned' | 'done' | 'skipped';
  planned_start: string | null;       // ISO datetime
  planned_duration_min: number | null;
  actual_duration_min?: number | null;
  completed_at_utc?: string | null;
  notes: string | null;
  created_at: string;
  reminder_enabled: boolean;
  reminder_offset_min: number;
  checklist: PlanChecklistItem[];
}

/** A planned session enriched with its promise, as returned by /plan-sessions/upcoming. */
export interface UpcomingPlanSession extends PlanSession {
  promise_id: string | null;
  promise_text: string | null;
}

export interface PlanSessionIn {
  title?: string;
  content_id?: string;
  planned_start?: string;
  planned_duration_min?: number;
  notes?: string;
  reminder_enabled?: boolean;
  reminder_offset_min?: number;
  checklist?: Array<{ text: string; done?: boolean; position?: number }>;
}

// Extend Window interface for Telegram
declare global {
  interface Window {
    Telegram?: {
      WebApp: TelegramWebApp;
    };
  }
}

// --- Flashcards (spaced repetition) ---------------------------------------
// Separate from Challenge* on purpose: challenges are cohort-scheduled and
// graded, flashcards are scheduled per learner by FSRS from a 1-4 self-rating.

export interface FlashcardReference {
  reference_id: string;
  kind: 'content' | 'segment' | 'highlight' | 'asset' | 'url';
  content_id?: string | null;
  asset_id?: string | null;
  segment_id?: string | null;
  highlight_id?: string | null;
  locator: Record<string, unknown>;
  label?: string | null;
}

export interface FlashcardFields {
  front: string;
  back?: string;
  note_fa?: string;
  example?: string;
  source_page?: string;
  // Cards mined from video (Language Reactor) carry where they came from.
  // `source_start` is seconds into the video, so the card can link to the
  // exact moment the word is spoken.
  source_url?: string;
  source_title?: string;
  source_sentence?: string;
  source_start?: number;
  // Built by one model call when a word is saved from a video: the form to
  // memorise (the whole idiom when the word belongs to one), a grammar label,
  // and the sentence in the learner's language.
  headword?: string;
  grammar?: string;
  sentence_translation?: string;
  usage_note?: string;
  [key: string]: unknown;
}

export interface FlashcardCounts {
  due: number;
  new: number;
  /** Cards reviewed at least once — persisted review history. */
  studied: number;
  total: number;
}

export interface FlashcardQueueCard {
  card_id: string;
  note_id: string;
  note_type: string;
  deck: string;
  fields: FlashcardFields;
  state: number;
  reps: number;
  due: string;
  references: FlashcardReference[];
}

export interface FlashcardQueue {
  cards: FlashcardQueueCard[];
  counts: FlashcardCounts;
}

/** Exact deck IDs chosen in Library. Only one side is set. */
export type FlashcardDeckSelection =
  | { deckIds: string[]; excludeDeckIds?: never }
  | { deckIds?: never; excludeDeckIds: string[] };

/** 1=Again 2=Hard 3=Good 4=Easy — the learner's own assessment. */
export type FlashcardRating = 1 | 2 | 3 | 4;

export interface FlashcardReviewResult {
  card_id: string;
  state: number;
  reps: number;
  lapses: number;
  due: string;
  stability: number | null;
  difficulty: number | null;
  counts: FlashcardCounts;
}

export interface FlashcardCardStats {
  card_id: string;
  reps: number;
  lapses: number;
  due: string;
  stability: number | null;
  difficulty: number | null;
  suspended: boolean;
}

export interface FlashcardNote {
  note_id: string;
  deck_id: string;
  note_type: string;
  fields: FlashcardFields;
  source?: string | null;
  references: FlashcardReference[];
  card: FlashcardCardStats | null;
}

export interface FlashcardDeck {
  deck_id: string;
  name: string;
  parent_deck_id?: string | null;
}

/** A top-level deck with counts summed over its whole subtree. */
export interface FlashcardDeckSummary {
  deck_id: string;
  name: string;
  due: number;
  new: number;
  total: number;
}

/** A deck as Library shows it: one row of the tree, plus its parent's name. */
export interface LibraryDeck {
  deck_id: string;
  name: string;
  parent_deck_id: string | null;
  parentName?: string | null;
  due: number;
  new: number;
  total: number;
}

export interface CreateFlashcardNoteRequest {
  deck_path?: string;
  note_type?: string;
  fields: FlashcardFields;
  references?: Array<Omit<FlashcardReference, 'reference_id'>>;
}

export interface UpdateFlashcardNoteRequest {
  fields: FlashcardFields;
  note_type?: string;
  deck_path?: string;
}

// ---------------------------------------------------------------------------
// Public club profile (xaana.club/<club>) — served without auth
// ---------------------------------------------------------------------------

export interface PublicClubLink {
  kind: 'telegram' | 'web';
  label: string;
  url: string;
  members_only: boolean;
}

export interface PublicClubRound {
  kind: 'quiz' | 'checkin';
  title: string;
  subtitle?: string | null;
  item_count: number;
  challenge_id?: string | null;
  activity_type?: string | null;
  cadence?: string | null;
}

export interface PublicClubLeaderboardRow {
  rank: number;
  name: string;
  initials: string;
  user_id?: string | null;
  score_percent: number;
  streak: number;
  /** Seven daily score percents, oldest first. */
  daily_activity: number[];
}

export interface PublicClubViewer {
  authenticated: boolean;
  is_member: boolean;
}

export interface PublicClubProfile {
  club_id: string;
  name: string;
  tagline?: string | null;
  description?: string | null;
  host_name?: string | null;
  member_count: number;
  participant_count?: number | null;
  visibility: string;
  links: PublicClubLink[];
  today?: PublicClubRound | null;
  leaderboard: PublicClubLeaderboardRow[];
  window_start?: string | null;
  window_end?: string | null;
  viewer: PublicClubViewer;
}
