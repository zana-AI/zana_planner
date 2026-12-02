"""
Pydantic models for API request/response schemas.
"""

from typing import Optional, Dict, Any, List, Literal
from pydantic import BaseModel, Field


# Weekly Report
class WeeklyReportResponse(BaseModel):
    """Response model for weekly report endpoint."""
    week_start: str
    week_end: str
    total_promised: float
    total_spent: float
    promises: Dict[str, Any]


# User Info
class UserInfoResponse(BaseModel):
    """Response model for user info endpoint."""
    user_id: int
    timezone: str
    language: str
    first_name: Optional[str] = None
    voice_mode: Optional[str] = None


class UserSettingsUpdateRequest(BaseModel):
    """Request model for partial user settings update (all fields optional)."""
    timezone: Optional[str] = None
    language: Optional[str] = None
    voice_mode: Optional[str] = None
    first_name: Optional[str] = None


class TimezoneUpdateRequest(BaseModel):
    """Request model for timezone update."""
    tz: str  # IANA timezone name (e.g., "America/New_York")
    offset_min: Optional[int] = None  # UTC offset in minutes (optional, for fallback)
    force: Optional[bool] = False  # If True, update timezone even if already set


# Public Users
class PublicUser(BaseModel):
    """Public user information for community page."""
    user_id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    display_name: Optional[str] = None
    username: Optional[str] = None
    avatar_path: Optional[str] = None
    avatar_file_unique_id: Optional[str] = None
    activity_count: int = 0
    weekly_activity_count: int = 0
    last_activity_at_utc: Optional[str] = None
    promise_count: int = 0
    last_seen_utc: Optional[str] = None


class PublicUsersResponse(BaseModel):
    """Response model for public users endpoint."""
    users: List[PublicUser]
    total: int


class PublicActivityActor(BaseModel):
    """Public actor info used by community activity stream."""
    user_id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    display_name: Optional[str] = None
    username: Optional[str] = None
    avatar_path: Optional[str] = None
    avatar_file_unique_id: Optional[str] = None
    weekly_activity_count: int = 0
    last_activity_at_utc: Optional[str] = None


class PublicActivityItem(BaseModel):
    """Single activity item for the community timeline."""
    activity_id: str
    action_type: str
    action_label: str
    duration_minutes: Optional[int] = None
    timestamp_utc: str
    promise_id: Optional[str] = None
    promise_text: Optional[str] = None
    actor: PublicActivityActor


class PublicActivityResponse(BaseModel):
    """Response model for public activity endpoint."""
    items: List[PublicActivityItem]
    total: int


class PublicPromiseBadge(BaseModel):
    """Public promise badge with stats."""
    promise_id: str
    text: str
    hours_promised: float
    hours_spent: float
    weekly_hours: float
    streak: int
    progress_percentage: float
    metric_type: str = "hours"  # Default to hours for now
    target_value: float = 0.0
    achieved_value: float = 0.0


# Clubs
class AddClubPromiseRequest(BaseModel):
    """Request to add a club-level promise; only club admins may call this."""
    promise_text: str = Field(..., min_length=2, max_length=160)
    target_count_per_week: float = Field(default=2.0, gt=0, le=21)


class UpdateClubPromiseRequest(BaseModel):
    """Request to edit a club-level promise; only club admins may call this."""
    promise_text: Optional[str] = Field(default=None, min_length=2, max_length=160)
    target_count_per_week: Optional[float] = Field(default=None, gt=0, le=21)


class UpdateClubSettingsRequest(BaseModel):
    """Request to update club-level settings; only club admins may call this."""
    reminder_time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    language: Optional[str] = Field(default=None, min_length=2, max_length=10)
    timezone: Optional[str] = Field(default=None, max_length=64)
    # Empty string clears it (disables the leaderboard image); omit the field to leave unchanged.
    leaderboard_time: Optional[str] = Field(default=None, pattern=r"^(\d{2}:\d{2})?$")


class UpdateClubContextRequest(BaseModel):
    """Request to update bot-facing club context."""
    description: Optional[str] = Field(default=None, max_length=1000)
    club_goal: Optional[str] = Field(default=None, max_length=1500)
    vibe: Optional[str] = Field(default=None, max_length=500)
    checkin_what_counts: Optional[str] = Field(default=None, max_length=700)


class CreateClubRequest(BaseModel):
    """Minimal request model for creating a club with one shared promise."""
    name: str = Field(..., min_length=2, max_length=80)
    visibility: Literal["private", "public"] = "private"
    promise_text: str = Field(..., min_length=2, max_length=160)
    target_count_per_week: float = Field(default=2.0, gt=0, le=21)


class ClubMemberSummary(BaseModel):
    """Lightweight club member identity for avatar previews."""
    user_id: str
    first_name: Optional[str] = None
    username: Optional[str] = None
    avatar_path: Optional[str] = None


class ClubLeaderboardPromiseSummary(BaseModel):
    """A promise included in the club leaderboard."""
    promise_uuid: str
    promise_text: str
    metric_type: str = "hours"
    target_value: float


class ClubLeaderboardBreakdown(BaseModel):
    """Per-promise contribution for one member's club leaderboard row."""
    promise_uuid: str
    promise_text: str
    metric_type: str = "hours"
    target_value: float
    achieved_value: float
    active_days: int = 0
    duration_hours: float = 0.0
    checkin_count: int = 0
    progress_percent: float


class ClubLeaderboardDailyActivity(BaseModel):
    """One day cell in a member's rolling club activity strip."""
    date: str
    active: bool = False
    checkins: int = 0
    duration_hours: float = 0.0
    score_percent: float = 0.0


class ClubLeaderboardMember(BaseModel):
    """Ranked member row for a mixed club leaderboard."""
    rank: int
    user_id: str
    first_name: Optional[str] = None
    username: Optional[str] = None
    avatar_path: Optional[str] = None
    score_percent: float
    active_days: int = 0
    duration_hours: float = 0.0
    checkin_count: int = 0
    freeze_streak: int = 0
    last_activity_at_utc: Optional[str] = None
    daily_activity: List[ClubLeaderboardDailyActivity] = Field(default_factory=list)
    breakdown: List[ClubLeaderboardBreakdown] = Field(default_factory=list)


class ClubLeaderboardResponse(BaseModel):
    """Leaderboard for one club across all active shared promises."""
    club_id: str
    window: str
    window_start: str
    window_end: str
    member_count: int = 0
    promise_count: int = 0
    average_score_percent: float = 0.0
    promises: List[ClubLeaderboardPromiseSummary] = Field(default_factory=list)
    members: List[ClubLeaderboardMember] = Field(default_factory=list)


class ClubSummary(BaseModel):
    """Club summary for the Community page."""
    club_id: str
    name: str
    visibility: str
    role: str = "member"
    member_count: int = 0
    members: List[ClubMemberSummary] = Field(default_factory=list)
    telegram_status: str = "not_connected"
    telegram_invite_link: Optional[str] = None
    external_url: Optional[str] = None
    promise_id: Optional[str] = None
    promise_uuid: Optional[str] = None
    promise_text: Optional[str] = None
    promise_count: Optional[int] = None
    target_count_per_week: Optional[float] = None
    reminder_time: Optional[str] = None
    language: Optional[str] = None
    timezone: Optional[str] = None
    leaderboard_time: Optional[str] = None
    description: Optional[str] = None
    club_goal: Optional[str] = None
    vibe: Optional[str] = None
    checkin_what_counts: Optional[str] = None


class ClubsResponse(BaseModel):
    """Response model for the current user's clubs."""
    clubs: List[ClubSummary]
    total: int


class ClubActionResponse(BaseModel):
    """Response model for reversible club actions."""
    status: str
    club_id: str
    message: str


class ClubContextIngestResponse(BaseModel):
    """Response after Xaana extracts structured club context from freeform input."""
    club: ClubSummary
    extracted: UpdateClubContextRequest
    follow_up_questions: List[str] = Field(default_factory=list)
    used_llm: bool = False
    image_count: int = 0
    image_error: Optional[str] = None


class AdminClubSetupSummary(ClubSummary):
    """Admin view of a club waiting for Telegram setup."""
    owner_user_id: str
    owner_name: Optional[str] = None
    created_at_utc: Optional[str] = None
    telegram_requested_at_utc: Optional[str] = None
    telegram_ready_at_utc: Optional[str] = None
    description: Optional[str] = None
    club_goal: Optional[str] = None
    vibe: Optional[str] = None
    checkin_what_counts: Optional[str] = None
    club_status: str = "active"


class AdminClubSetupResponse(BaseModel):
    """Response model for admin club setup queue."""
    clubs: List[AdminClubSetupSummary]
    total: int


class UpdateClubTelegramRequest(BaseModel):
    """Admin request to attach a Telegram invite link to a club."""
    telegram_invite_link: str = Field(..., min_length=8, max_length=512)


class AdminLLMBackendTestRequest(BaseModel):
    """Request to smoke-test a configured LLM backend/model."""
    provider: Literal["gemini", "openai", "deepseek", "groq", "xai"]
    model: str = Field(..., min_length=2, max_length=160)
    role: Literal["router", "planner", "responder"] = "responder"
    parallel_count: int = Field(default=1, ge=1, le=50)


# Auth
class TelegramLoginRequest(BaseModel):
    """Request model for Telegram Login Widget authentication."""
    auth_data: Dict[str, Any]


class TelegramLoginResponse(BaseModel):
    """Response model for Telegram login."""
    session_token: str
    user_id: int
    expires_at: str


# Suggestions
class CreateSuggestionRequest(BaseModel):
    to_user_id: str
    template_id: Optional[str] = None
    freeform_text: Optional[str] = None
    message: Optional[str] = None


# Promises
class CreatePromiseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=240)
    hours_per_week: float = Field(..., gt=0)
    recurring: bool = True
    start_date: Optional[str] = None  # ISO date string (YYYY-MM-DD)
    end_date: Optional[str] = None  # ISO date string (YYYY-MM-DD)
    visibility: str = "private"  # "private" or "public"


class UpdateVisibilityRequest(BaseModel):
    visibility: str  # "private" or "public"


class UpdateRecurringRequest(BaseModel):
    recurring: bool


class UpdatePromiseRequest(BaseModel):
    text: Optional[str] = None
    hours_per_week: Optional[float] = None
    target_value: Optional[float] = None  # for count-based promises (times per week)
    end_date: Optional[str] = None  # ISO date string (YYYY-MM-DD)


class LogActionRequest(BaseModel):
    promise_id: str
    time_spent: float
    action_datetime: Optional[str] = None  # ISO format datetime string
    notes: Optional[str] = None  # Optional notes for this action


class ScheduleSlotRequest(BaseModel):
    weekday: int  # 0-6
    start_local_time: str  # HH:MM:SS or HH:MM
    end_local_time: Optional[str] = None
    tz: Optional[str] = None
    start_date: Optional[str] = None  # ISO date
    end_date: Optional[str] = None  # ISO date


class UpdateScheduleRequest(BaseModel):
    slots: List[ScheduleSlotRequest]


class ReminderRequest(BaseModel):
    kind: str  # "slot_offset" or "fixed_time"
    slot_id: Optional[str] = None  # Required for slot_offset
    offset_minutes: Optional[int] = None  # For slot_offset
    weekday: Optional[int] = None  # For fixed_time (0-6)
    time_local: Optional[str] = None  # For fixed_time (HH:MM:SS or HH:MM)
    tz: Optional[str] = None
    enabled: Optional[bool] = True


class UpdateRemindersRequest(BaseModel):
    reminders: List[ReminderRequest]


class CheckinRequest(BaseModel):
    action_datetime: Optional[str] = None  # ISO datetime string


class WeeklyNoteRequest(BaseModel):
    week_start: str  # ISO date string
    note: Optional[str] = None


# Templates
class SubscribeTemplateRequest(BaseModel):
    start_date: Optional[str] = None  # ISO date string
    target_date: Optional[str] = None  # ISO date string
    target_value: Optional[float] = None  # Override template's target_value
    visibility: Optional[str] = "public"  # "public" (default) | "private"


# Distractions
class LogDistractionRequest(BaseModel):
    category: str
    minutes: float
    at_utc: Optional[str] = None  # ISO datetime string


# Admin
class AdminUser(BaseModel):
    """Admin user information."""
    user_id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    username: Optional[str] = None
    non_latin_name: Optional[str] = None
    latin_name: Optional[str] = None
    last_seen_utc: Optional[str] = None
    timezone: Optional[str] = None
    language: Optional[str] = None
    promise_count: Optional[int] = None
    activity_count: Optional[int] = None
    is_hidden: bool = False


class AdminUsersResponse(BaseModel):
    """Response model for admin users endpoint."""
    users: List[AdminUser]
    total: int


class AdminContentItem(BaseModel):
    id: str
    kind: Literal["content", "deck", "challenge"]
    title: str
    description: Optional[str] = None
    content_type: Optional[str] = None
    provider: Optional[str] = None
    url: Optional[str] = None
    owner_user_id: Optional[str] = None
    owner_name: Optional[str] = None
    visibility: Literal["private", "club", "public"] = "private"
    club_id: Optional[str] = None
    club_name: Optional[str] = None
    parent_id: Optional[str] = None
    path: Optional[str] = None
    item_count: int = 0
    user_count: int = 0
    updated_at: Optional[str] = None


class AdminContentResponse(BaseModel):
    items: List[AdminContentItem]
    total: int
    admin_user_id: str


class AdminContentCreateRequest(BaseModel):
    kind: Literal["content", "deck", "challenge"]
    owner_user_id: Optional[str] = None
    url: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    parent_id: Optional[str] = None
    visibility: Literal["private", "club", "public"] = "private"
    club_id: Optional[str] = None


class AdminContentUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    visibility: Optional[Literal["private", "club", "public"]] = None
    club_id: Optional[str] = None
    cascade_access: bool = True


class AdminUserUpdateRequest(BaseModel):
    """Request model for updating curated name fields on a user (admin only)."""
    non_latin_name: Optional[str] = None
    latin_name: Optional[str] = None
    is_hidden: Optional[bool] = None


class CreateBroadcastRequest(BaseModel):
    """Request model for creating a broadcast."""
    message: str
    target_user_ids: List[int]
    scheduled_time_utc: Optional[str] = None  # ISO format datetime string, None for immediate
    bot_token_id: Optional[str] = None  # Optional bot token ID to use for this broadcast
    translate_to_user_language: bool = False
    source_language: str = "en"
    media_type: Optional[str] = None  # currently supports "image"
    media_url: Optional[str] = None  # public URL or data URL


class UpdateBroadcastRequest(BaseModel):
    """Request model for updating a broadcast."""
    message: Optional[str] = None
    target_user_ids: Optional[List[int]] = None
    scheduled_time_utc: Optional[str] = None  # ISO format datetime string
    media_type: Optional[str] = None
    media_url: Optional[str] = None


class BroadcastResponse(BaseModel):
    """Response model for broadcast."""
    broadcast_id: str
    admin_id: str
    message: str
    target_user_ids: List[int]
    scheduled_time_utc: str
    status: str
    bot_token_id: Optional[str] = None
    media_type: Optional[str] = None
    media_url: Optional[str] = None
    created_at: str
    updated_at: str


class BotTokenResponse(BaseModel):
    """Response model for bot token."""
    bot_token_id: str
    bot_username: Optional[str] = None
    is_active: bool
    description: Optional[str] = None
    created_at_utc: str
    updated_at_utc: str


class ConversationMessage(BaseModel):
    """Response model for a conversation message."""
    id: int
    user_id: str
    chat_id: Optional[str] = None
    message_id: Optional[int] = None
    message_type: str  # 'user' or 'bot'
    content: str
    created_at_utc: str
    conversation_session_id: Optional[str] = None
    conversation_session_time_tag_utc: Optional[str] = None


class ConversationResponse(BaseModel):
    """Response model for conversation history."""
    messages: List[ConversationMessage]


class GenerateTemplateRequest(BaseModel):
    prompt: str


class DayReminder(BaseModel):
    weekday: int  # 0-6 (Monday-Sunday)
    time: str  # HH:MM format
    enabled: bool = True


class CreatePromiseForUserRequest(BaseModel):
    target_user_id: int
    text: str
    hours_per_week: float
    recurring: bool = True
    start_date: Optional[str] = None  # ISO date string (YYYY-MM-DD)
    end_date: Optional[str] = None  # ISO date string (YYYY-MM-DD)
    visibility: str = "private"  # 'private' | 'followers' | 'clubs' | 'public'
    description: Optional[str] = None
    reminders: Optional[List[DayReminder]] = None


# Test Run Schemas
class RunTestsRequest(BaseModel):
    """Request model for running tests."""
    test_suite: str  # 'pytest', 'scenarios', or 'both'
    timeout_seconds: Optional[int] = 600  # Default 10 minutes


class TestRunResponse(BaseModel):
    """Response model for test run initiation."""
    run_id: str
    status: str  # 'running', 'completed', 'failed'
    test_suite: str
    started_at: str


class TestReportResponse(BaseModel):
    """Response model for test report."""
    run_id: str
    status: str
    test_suite: str
    started_at: str
    completed_at: Optional[str] = None
    exit_code: Optional[int] = None
    report_url: Optional[str] = None  # URL to download report
    report_content: Optional[str] = None  # Report content (for HTML/text)


# Focus Timer / Pomodoro
class StartFocusRequest(BaseModel):
    """Request model for starting a focus session."""
    promise_id: str
    duration_minutes: int  # Default 25, but allow custom


class FocusSessionResponse(BaseModel):
    """Response model for focus session."""
    session_id: str
    promise_id: str
    promise_text: Optional[str] = None
    status: str  # "running" | "paused" | "finished" | "aborted"
    started_at: str  # ISO datetime
    expected_end_utc: str  # ISO datetime
    planned_duration_minutes: int
    timer_kind: str = "focus"  # "focus" | "break"
    elapsed_seconds: Optional[int] = None  # Current elapsed time if running/paused


class PauseFocusRequest(BaseModel):
    """Request model for pausing a focus session."""
    session_id: str


class ResumeFocusRequest(BaseModel):
    """Request model for resuming a focus session."""
    session_id: str


class StopFocusRequest(BaseModel):
    """Request model for stopping/aborting a focus session."""
    session_id: str


# Content consumption manager
class ResolveContentRequest(BaseModel):
    """Request model for resolving a content URL."""
    url: str
    save_podcast: bool = False


class AddUserContentRequest(BaseModel):
    """Request model for adding content to user library."""
    content_id: str


class AssignUserContentRequest(BaseModel):
    """Assign an item in the caller's library to one of their tasks."""
    promise_id: str


class ConsumeEventRequest(BaseModel):
    """Request model for recording a consumption segment."""
    content_id: str
    start_position: float
    end_position: float
    position_unit: str  # 'seconds' | 'ratio'
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    client: Optional[str] = None


class UpdateUserContentRequest(BaseModel):
    """Request model for updating user_content meta."""
    status: Optional[str] = None
    notes: Optional[str] = None
    rating: Optional[int] = None


class HighlightRect(BaseModel):
    """Normalized rectangle on a PDF page."""
    x: float
    y: float
    width: float
    height: float


class CreateHighlightRequest(BaseModel):
    """Create PDF highlight request."""
    asset_id: str
    page_index: int = Field(..., ge=0)
    rects: List[HighlightRect] = Field(default_factory=list, max_length=200)
    selected_text: Optional[str] = Field(default=None, max_length=8000)
    note: Optional[str] = Field(default=None, max_length=8000)
    color: Optional[str] = Field(default=None, max_length=32)


class UpdateHighlightRequest(BaseModel):
    """Update PDF highlight request."""
    rects: Optional[List[HighlightRect]] = Field(default=None, max_length=200)
    selected_text: Optional[str] = Field(default=None, max_length=8000)
    note: Optional[str] = Field(default=None, max_length=8000)
    color: Optional[str] = Field(default=None, max_length=32)
    club_visible: Optional[bool] = None


class AnalyzeContentRequest(BaseModel):
    """Request model for enqueueing content analysis."""
    force_rebuild: Optional[bool] = False


class AskContentRequest(BaseModel):
    """Request model for grounded Q&A."""
    question: str = Field(..., min_length=1, max_length=4000)


class CreateQuizRequest(BaseModel):
    """Request model for quiz generation."""
    difficulty: Optional[Literal["easy", "medium", "hard"]] = "medium"
    question_count: Optional[int] = Field(default=8, ge=1, le=20)


class QuizAnswerInput(BaseModel):
    """Single quiz answer payload."""
    question_id: str = Field(..., min_length=1)
    answer: Any


class SubmitQuizRequest(BaseModel):
    """Submit quiz answers payload."""
    answers: List[QuizAnswerInput] = Field(..., min_length=1, max_length=100)


# ---------------------------------------------------------------------------
# Plan Sessions / Checklist
# ---------------------------------------------------------------------------

class PlanChecklistItemIn(BaseModel):
    text: str
    done: bool = False
    position: int = 0


class PlanChecklistItemOut(BaseModel):
    id: int
    text: str
    done: bool
    position: int


class PlanSessionIn(BaseModel):
    title: Optional[str] = None
    planned_start: Optional[str] = None
    planned_duration_min: Optional[int] = Field(default=None, gt=0)
    notes: Optional[str] = None
    reminder_enabled: bool = True
    reminder_offset_min: int = Field(default=10, ge=0, le=1440)
    checklist: List[PlanChecklistItemIn] = []
    # The content this session is for, when it is for one — a video to watch, a
    # PDF to read. Sessions created against a promise usually have none.
    content_id: Optional[str] = None


class PlanSessionOut(BaseModel):
    id: int
    # Null for a session that is only about content or only about a time; see
    # migration 037. A promise is a grouping, not a prerequisite.
    promise_uuid: Optional[str] = None
    content_id: Optional[str] = None
    title: Optional[str]
    status: str
    planned_start: Optional[str]
    planned_duration_min: Optional[int]
    actual_duration_min: Optional[int] = None
    completed_at_utc: Optional[str] = None
    notes: Optional[str]
    created_at: str
    reminder_enabled: bool = True
    reminder_offset_min: int = 10
    checklist: List[PlanChecklistItemOut]


class UpcomingPlanSessionOut(PlanSessionOut):
    """A planned session enriched with its promise, for cross-promise agenda views."""
    promise_id: Optional[str] = None
    promise_text: Optional[str] = None


class PlanSessionStatusUpdate(BaseModel):
    status: str   # planned | done | skipped
    activity_already_logged: bool = False
    actual_duration_min: Optional[int] = Field(default=None, gt=0, le=1440)


class PlanSessionUpdate(BaseModel):
    title: Optional[str] = None
    planned_start: Optional[str] = None
    planned_duration_min: Optional[int] = Field(default=None, gt=0)
    notes: Optional[str] = None
    reminder_enabled: Optional[bool] = None
    reminder_offset_min: Optional[int] = Field(default=None, ge=0, le=1440)


class ChecklistItemToggle(BaseModel):
    done: bool


# ---------------------------------------------------------------------------
# Challenges (interactive challenge engine — see docs/CHALLENGES_DESIGN.md)
# ---------------------------------------------------------------------------

class ChallengeSummary(BaseModel):
    challenge_id: str
    host_user_id: str
    host_name: str
    title: str
    description: Optional[str] = None
    activity_type: Literal["flashcard", "multiple_choice"]
    cadence: str
    visibility: str
    status: str
    participant_count: int
    joined: bool


class ChallengeJoinRequest(BaseModel):
    source: Optional[str] = None  # startapp deep-link token / attribution


class ChallengeItemPublic(BaseModel):
    item_id: str
    position: int
    front: str
    example: Optional[str] = None
    back: Optional[str] = None            # flashcards only (MCQ hides the answer)
    options: Optional[List[str]] = None   # MCQ only


class ChallengeDeckOut(BaseModel):
    deck_id: str
    title: str
    activity_type: Literal["flashcard", "multiple_choice"]
    items: List[ChallengeItemPublic]


class ChallengeAnswer(BaseModel):
    item_id: str
    response: str                # MCQ: chosen option · flashcard: 'knew' | 'didnt'
    time_ms: Optional[int] = None


class ChallengeCompleteRequest(BaseModel):
    answers: List[ChallengeAnswer]


class ChallengeCompleteResult(BaseModel):
    deck_id: str
    total: int
    correct: int
    score_pct: int
    streak: int


class ChallengeLeaderboardEntry(BaseModel):
    rank: int
    user_id: str
    name: str
    score_percent: float
    streak: int
    active_days: int


# Admin authoring (no coach UI in v1; used by admin ingestion)
class ChallengeItemIn(BaseModel):
    front: str
    back: str
    example: Optional[str] = None
    options: Optional[List[str]] = None


class ChallengeCreateRequest(BaseModel):
    title: str
    description: Optional[str] = None
    activity_type: Literal["flashcard", "multiple_choice"] = "flashcard"
    cadence: Literal["daily", "weekly"] = "daily"
    visibility: Literal["private", "club", "public"] = "public"
    source_key: Optional[str] = None
    host_user_id: Optional[int] = None  # defaults to the calling admin


class ChallengeDeckIn(BaseModel):
    title: str
    position: int = 0
    release_at: Optional[str] = None
    items: List[ChallengeItemIn]


# ---------------------------------------------------------------------------
# Public club profile (xaana.club/<club> landing page — see docs/CLUBS_MODEL.md §5)
#
# Everything here is served to *unauthenticated* visitors arriving cold from a
# creator's Telegram channel, so each field is chosen for what is safe to show a
# stranger. Anything member-only (the group invite link, per-promise breakdowns)
# is filtered out server-side rather than hidden in the UI.
# ---------------------------------------------------------------------------

class PublicClubLink(BaseModel):
    """One outbound link on the profile (channel, website, group)."""
    kind: Literal["telegram", "web"]
    label: str
    url: str
    members_only: bool = False


class PublicClubRound(BaseModel):
    """What this club is asking you to do today — the page's primary CTA."""
    kind: Literal["quiz", "checkin"]
    title: str
    subtitle: Optional[str] = None
    item_count: int = 0
    challenge_id: Optional[str] = None
    activity_type: Optional[str] = None
    cadence: Optional[str] = None


class PublicClubLeaderboardRow(BaseModel):
    """A leaderboard row stripped down to what a non-member may see."""
    rank: int
    name: str
    initials: str
    user_id: Optional[str] = None      # only for members whose avatar is public
    score_percent: float = 0.0
    streak: int = 0
    daily_activity: List[float] = Field(default_factory=list)  # 7 score percents, oldest first


class PublicClubViewer(BaseModel):
    """Who is looking — drives the CTA's wording and the member-only bits."""
    authenticated: bool = False
    is_member: bool = False


class PublicClubProfile(BaseModel):
    """Anonymous-readable club landing page payload."""
    club_id: str
    name: str
    tagline: Optional[str] = None
    description: Optional[str] = None
    host_name: Optional[str] = None
    member_count: int = 0
    participant_count: Optional[int] = None
    visibility: str = "public"
    links: List[PublicClubLink] = Field(default_factory=list)
    today: Optional[PublicClubRound] = None
    leaderboard: List[PublicClubLeaderboardRow] = Field(default_factory=list)
    window_start: Optional[str] = None
    window_end: Optional[str] = None
    viewer: PublicClubViewer = Field(default_factory=PublicClubViewer)
