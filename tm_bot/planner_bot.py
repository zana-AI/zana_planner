"""
Refactored bot for the planner application.
This version uses platform abstraction to support multiple platforms (Telegram, Discord, etc.).
The web app runs as a separate process; this module runs the Telegram (or other platform) bot only.
"""
import asyncio
import os
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import Mock

# Platform abstraction imports
from platforms.interfaces import IPlatformAdapter
from platforms.telegram.adapter import TelegramPlatformAdapter

# Telegram-specific imports (for backward compatibility during transition)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    CallbackQueryHandler,
    ChatJoinRequestHandler,
)
from telegram.request import HTTPXRequest
from telegram import error as telegram_error, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.exc import OperationalError as SQLOperationalError
from sqlalchemy import text

from llms.llm_handler import LLMHandler, extract_group_followup, GROUP_FOLLOWUP_REMIND_PENDING
from llms.group_router import route_group_message, apply_budget, delay_for, RouterDecision
from services.planner_api_adapter import PlannerAPIAdapter
from services.response_service import ResponseService
from services.club_activity_detection import detect_activity_evidence
from services.club_media_archive import archive_club_media, is_reply_only_group
from handlers.message_handlers import MessageHandlers
from handlers.callback_handlers import CallbackHandlers
from handlers.messages_store import initialize_message_store, get_user_language
from webapp.notifications import send_club_telegram_ready_notification
from router_types import InputContext
from utils.bot_utils import BotUtils
from utils.admin_utils import get_admin_ids, is_admin
from utils.logger import get_logger, configure_admin_error_notifications
from db.postgres_db import get_db_session, utc_now_iso
from repositories.clubs_repo import ClubsRepository, ensure_club_telegram_columns, get_club_columns
from services.telegram_group_reserves import (
    RESERVE_LABEL_RE,
    handle_reserve_join_request,
    register_reserve,
    reserve_is_known,
    reserve_join_policy,
)

logger = get_logger(__name__)
CLUB_TELEGRAM_CONFIRM_PREFIX = "clubtg_confirm:"
_GROUP_ACTIVE_SECONDS = 10 * 60
_GROUP_WARM_SECONDS = 60 * 60
_DEFAULT_BOT_SELF_ALIASES = ("xaana", "zana", "زانا")
_BOT_ALIAS_ENV = "XAANA_BOT_ALIASES"

# ── club UI short labels (en/fa only — long messages go through the LLM) ──────
_CLUB_LABELS: dict[str, dict[str, str]] = {
    "en": {"thinking": "Thinking...", "promise": "Promise", "target": "Target",
           "checkin": "Check-in", "vibe": "Vibe", "members": "Members"},
    "fa": {"thinking": "در حال فکر کردن...", "promise": "تعهد", "target": "هدف",
           "checkin": "چک‌این", "vibe": "حال‌وهوا", "members": "اعضا"},
}

def _ct(lang: str | None, key: str) -> str:
    code = (lang or "en").lower()[:2]
    row = _CLUB_LABELS.get(code, _CLUB_LABELS["en"])
    return row.get(key, _CLUB_LABELS["en"][key])


def _is_staging_or_test_mode() -> bool:
    env = (os.getenv("ENV", "") or os.getenv("ENVIRONMENT", "")).lower()
    if env in {"staging", "stage", "test", "testing"}:
        return True
    return os.getenv("PYTEST_CURRENT_TEST") is not None


# Command name -> MessageHandlers method for central routing
COMMAND_ROUTE_MAP = {
    "start": "start",
    "login": "cmd_login",
    "me": "cmd_me",
    "promises": "list_promises",
    "nightly": "nightly_reminders",
    "morning": "morning_reminders",
    "weekly": "weekly_report",
    "zana": "plan_by_zana",
    "pomodoro": "pomodoro",
    "settimezone": "cmd_settimezone",
    "language": "cmd_language",
    "version": "cmd_version",
    "broadcast": "cmd_broadcast",
    "club": "cmd_club",
    "admin": "cmd_admin",
}

class PlannerBot:
    """
    Main bot class with platform abstraction.
    
    This class is platform-agnostic and works with any IPlatformAdapter implementation.
    For Telegram, use TelegramPlatformAdapter. For other platforms, provide appropriate adapters.
    """

    def __init__(self, platform_adapter: IPlatformAdapter, root_dir: str, miniapp_url: str = "https://xaana.club"):
        """
        Initialize the bot with a platform adapter.

        Args:
            platform_adapter: Platform adapter implementing IPlatformAdapter
            root_dir: Root directory for user data
            miniapp_url: URL for the Telegram mini app
        """
        self.platform_adapter = platform_adapter
        self.root_dir = root_dir
        self.miniapp_url = miniapp_url
        self._group_chat_history = defaultdict(lambda: deque(maxlen=40))
        # chat_id -> (fetched_at, rows) for history read back from Postgres
        self._group_history_cache: dict[int, tuple[float, list[dict]]] = {}
        
        # Initialize core components
        self.llm_handler = LLMHandler()
        self.plan_keeper = PlannerAPIAdapter(root_dir)
        
        # Get response service from platform adapter
        self.response_service = platform_adapter.response_service
        
        # For backward compatibility, also store original response service if available
        if hasattr(self.response_service, 'original'):
            self._original_response_service = self.response_service.original
        else:
            # For non-Telegram platforms (like CLI), use the adapter's response service directly
            # if it implements the compatibility methods (reply_text, send_message)
            if hasattr(self.response_service, 'reply_text'):
                # The adapter's response service can handle Update objects (e.g., TestResponseService)
                self._original_response_service = self.response_service
            else:
                # Fallback: create a response service if adapter doesn't provide one
                self._original_response_service = ResponseService(
                    settings_repo=self.plan_keeper.settings_repo
                )
        
        # Set LLM handler on response service for translation review
        if hasattr(self._original_response_service, 'set_llm_handler'):
            self._original_response_service.set_llm_handler(self.llm_handler)

        # Initialize handlers (still using Telegram-specific handlers for now)
        # In Phase 5, these will be refactored to use base handlers
        if hasattr(platform_adapter, 'application'):
            # Telegram-specific initialization
            self.application = platform_adapter.application
            self.message_handlers = MessageHandlers(
                self.plan_keeper,
                self.llm_handler,
                self.root_dir,
                self.application,
                self._original_response_service,
                self.miniapp_url
            )
            self.callback_handlers = CallbackHandlers(
                self.plan_keeper,
                self.application,
                self._original_response_service,
                self.miniapp_url
            )
            
            # Store plan_keeper, llm_handler, and response_service in bot_data
            self.application.bot_data['plan_keeper'] = self.plan_keeper
            self.application.bot_data['llm_handler'] = self.llm_handler
            self.application.bot_data['response_service'] = self._original_response_service
        else:
            # For non-Telegram platforms, initialize handlers with mock application
            # Create a minimal mock application for handlers that need it
            # Create mock job queue that works with the platform adapter's scheduler
            mock_job_queue = Mock()
            # Make job_queue methods work with our scheduler
            # Note: jobs are actually managed by platform adapter's scheduler,
            # so we return empty list to indicate no Telegram jobs exist
            def get_jobs_by_name(_name):
                # Return empty list - jobs are managed by platform adapter's scheduler
                return []
            mock_job_queue.get_jobs_by_name = get_jobs_by_name
            
            mock_application = Mock()
            mock_application.job_queue = mock_job_queue
            mock_application.bot_data = {}
            mock_application.bot = Mock()  # Some handlers may need bot
            
            self.application = mock_application
            self.message_handlers = MessageHandlers(
                self.plan_keeper,
                self.llm_handler,
                self.root_dir,
                mock_application,
                self._original_response_service,
                self.miniapp_url
            )
            self.callback_handlers = CallbackHandlers(
                self.plan_keeper,
                mock_application,
                self._original_response_service,
                self.miniapp_url
            )
            
            # Store in bot_data for handlers
            mock_application.bot_data['plan_keeper'] = self.plan_keeper
            mock_application.bot_data['llm_handler'] = self.llm_handler
            mock_application.bot_data['response_service'] = self._original_response_service
        
        # Set LLM handler in plan_keeper for time estimation service
        self.plan_keeper.set_llm_handler(self.llm_handler)

        # Initialize message store with settings repository
        initialize_message_store(self.plan_keeper.settings_repo)

        # Register all handlers
        if self.application:
            self._register_handlers()
        
        # For CLI adapter, set bot so input is routed through dispatch()
        if hasattr(platform_adapter, 'set_handlers') and self.message_handlers:
            platform_adapter.set_handlers(self)

    def _build_input_context(self, update, context) -> InputContext:
        """
        Build a platform-agnostic InputContext from a Telegram Update.
        Used by dispatch() to classify and route all incoming inputs.
        """
        from telegram import MessageEntity
        user_id = 0
        chat_id = 0
        input_type = "unknown"
        raw_text = None
        command = None
        command_args = []
        callback_data = None
        message_id = None
        metadata = {}

        if getattr(update, "callback_query", None):
            cq = update.callback_query
            user_id = cq.from_user.id if cq.from_user else 0
            chat_id = cq.message.chat_id if cq.message else user_id
            input_type = "callback"
            callback_data = cq.data
            message_id = cq.message.message_id if cq.message else None
        elif getattr(update, "poll_answer", None):
            pa = update.poll_answer
            user_id = pa.user.id if pa.user else 0
            chat_id = user_id
            if getattr(pa, "voter_chat", None) and hasattr(pa.voter_chat, "id"):
                chat_id = pa.voter_chat.id
            input_type = "poll_answer"
            metadata["poll_id"] = getattr(pa, "poll_id", None)
            metadata["option_ids"] = getattr(pa, "option_ids", [])
        elif getattr(update, "message_reaction", None):
            mr = update.message_reaction
            user_id = mr.user.id if getattr(mr, "user", None) and mr.user else 0
            chat_id = getattr(mr, "chat", None)
            if chat_id and hasattr(chat_id, "id"):
                chat_id = chat_id.id
            chat_id = chat_id or user_id
            input_type = "reaction"
            metadata["message_id"] = getattr(mr, "message_id", None)
            metadata["old_reaction"] = getattr(mr, "old_reaction", None)
            metadata["new_reaction"] = getattr(mr, "new_reaction", None)
        elif getattr(update, "message_reaction_count", None):
            mrc = update.message_reaction_count
            chat_id = getattr(mrc, "chat", None)
            if chat_id and hasattr(chat_id, "id"):
                chat_id = chat_id.id
            else:
                chat_id = 0
            input_type = "reaction"
            metadata["message_id"] = getattr(mrc, "message_id", None)
            metadata["reactions"] = getattr(mrc, "reactions", None)
        elif getattr(update, "my_chat_member", None) or getattr(update, "chat_member", None):
            cm = update.my_chat_member or update.chat_member
            user_id = cm.from_user.id if cm.from_user else 0
            chat_id = cm.chat.id if cm.chat else user_id
            input_type = "chat_member"
            metadata["old_chat_member"] = getattr(cm, "old_chat_member", None)
            metadata["new_chat_member"] = getattr(cm, "new_chat_member", None)
        elif getattr(update, "edited_message", None):
            msg = update.edited_message
            user_id = msg.from_user.id if msg.from_user else 0
            chat_id = msg.chat.id if msg.chat else user_id
            message_id = msg.message_id
            input_type = "edited_message"
            raw_text = (msg.text or msg.caption or "").strip() or None
        elif getattr(update, "effective_message", None):
            msg = update.effective_message
            user_id = update.effective_user.id if update.effective_user else 0
            chat_id = update.effective_chat.id if update.effective_chat else user_id
            message_id = msg.message_id if msg else None
            if update.effective_chat:
                metadata["chat_type"] = getattr(update.effective_chat, "type", None)
            if update.effective_user:
                metadata["sender_name"] = (
                    getattr(update.effective_user, "first_name", None)
                    or getattr(update.effective_user, "username", None)
                    or getattr(update.effective_user, "full_name", None)
                    or "Someone"
                )

            if getattr(msg, "new_chat_members", None):
                input_type = "new_chat_members"
                metadata["new_chat_members"] = msg.new_chat_members
            elif getattr(msg, "left_chat_member", None):
                input_type = "left_chat_member"
                metadata["left_chat_member"] = msg.left_chat_member
            elif getattr(msg, "pinned_message", None):
                input_type = "pinned_message"
                metadata["pinned_message"] = msg.pinned_message
            elif getattr(msg, "voice", None):
                input_type = "voice"
            elif (
                getattr(msg, "document", None)
                and getattr(msg.document, "mime_type", None)
                and (msg.document.mime_type or "").lower() == "application/pdf"
            ):
                input_type = "pdf_document"
            elif getattr(msg, "photo", None) or (
                getattr(msg, "document", None)
                and getattr(msg.document, "mime_type", None)
                and (msg.document.mime_type or "").startswith("image/")
            ):
                input_type = "image"
            elif getattr(msg, "location", None):
                input_type = "location"
                metadata["latitude"] = msg.location.latitude
                metadata["longitude"] = msg.location.longitude
            elif getattr(msg, "poll", None):
                input_type = "poll"
            elif getattr(msg, "text", None):
                text = msg.text or ""
                entities = getattr(msg, "entities", None) or []
                is_command = any(
                    getattr(e, "type", None) == MessageEntity.BOT_COMMAND
                    for e in entities
                )
                if is_command and text.startswith("/"):
                    parts = text.lstrip("/").split(maxsplit=1)
                    command = parts[0].lower() if parts else None
                    command_args = parts[1].split() if len(parts) > 1 and parts[1] else []
                    input_type = "command"
                    raw_text = text
                else:
                    input_type = "text"
                    raw_text = text
            else:
                input_type = "unknown"
                raw_text = getattr(msg, "caption", None) or ""

        language = get_user_language(user_id) if user_id else None
        return InputContext(
            user_id=user_id,
            chat_id=chat_id,
            input_type=input_type,
            raw_text=raw_text,
            command=command,
            command_args=command_args,
            language=language,
            platform_update=update,
            platform_context=context,
            callback_data=callback_data,
            metadata=metadata,
            message_id=message_id,
        )

    def _get_effective_user(self, update):
        """Extract Telegram User from any update type (message, callback, poll_answer)."""
        if getattr(update, "callback_query", None) and update.callback_query.from_user:
            return update.callback_query.from_user
        if getattr(update, "poll_answer", None) and update.poll_answer.user:
            return update.poll_answer.user
        if getattr(update, "my_chat_member", None) and update.my_chat_member.from_user:
            return update.my_chat_member.from_user
        if getattr(update, "chat_member", None) and update.chat_member.from_user:
            return update.chat_member.from_user
        return getattr(update, "effective_user", None)

    async def dispatch(self, update, context) -> None:
        """
        Single entry point for all incoming inputs (commands, text, voice, image, callback, etc.).
        Builds InputContext, applies cross-cutting concerns, then routes.
        """
        try:
            ctx = self._build_input_context(update, context)
            if context and hasattr(context, "user_data") and context.user_data is not None:
                context.user_data["_input_context"] = ctx

            # Cross-cutting: heal invalid persisted timezone values (e.g., DISABLED)
            # Fire-and-forget: offload to thread pool so it never blocks the event loop.
            if ctx.user_id:
                asyncio.create_task(asyncio.to_thread(
                    BotUtils.heal_invalid_timezone, self.plan_keeper, ctx.user_id
                ))

            # Cross-cutting: update user info and avatar (for any input with a user)
            # Fire-and-forget: offload to thread pool so DB writes don't block the event loop.
            effective_user = self._get_effective_user(update)
            if ctx.user_id and effective_user:
                asyncio.create_task(asyncio.to_thread(
                    self.message_handlers._update_user_info, ctx.user_id, effective_user
                ))
            if ctx.user_id and context:
                await self.message_handlers._update_user_avatar_async(context, ctx.user_id)

            # Cross-cutting: log inbound message (command, text, or placeholder for voice/image)
            content_to_log = None
            if ctx.input_type == "command" and ctx.command:
                content_to_log = "/" + ctx.command
                if ctx.command_args:
                    content_to_log += " " + " ".join(ctx.command_args)
            elif ctx.raw_text and ctx.input_type == "text":
                content_to_log = ctx.raw_text
            elif ctx.input_type == "voice":
                content_to_log = "[voice]"
            elif ctx.input_type == "image":
                content_to_log = "[image]"
            if content_to_log is not None and ctx.user_id:
                self._original_response_service.log_user_message(
                    user_id=ctx.user_id,
                    content=content_to_log,
                    message_id=ctx.message_id,
                    chat_id=ctx.chat_id,
                )

            # Intercept free-text onboarding replies in private DMs
            if (
                ctx.input_type == "text"
                and not self._is_group_chat(ctx)
                and ctx.user_id
                and ctx.raw_text
            ):
                if await self._maybe_capture_onboarding_reply(ctx, context):
                    return

            if self._is_group_chat(ctx) and ctx.input_type in {
                "command",
                "text",
                "voice",
                "image",
                "pdf_document",
                "location",
                "poll",
                "new_chat_members",
                "left_chat_member",
            }:
                await self._handle_group_input(ctx)
                return

            # Ack policy: send "Thinking..." only for LLM-bound types when response will be editable text
            processing_msg = None
            llm_bound = ctx.input_type in ("text", "voice", "image")
            if llm_bound and ctx.user_id:
                settings = await self.plan_keeper.async_get_settings(ctx.user_id)
                voice_mode_enabled = bool(settings and getattr(settings, "voice_mode", None) == "enabled")
                if ctx.input_type == "text" or not voice_mode_enabled:
                    processing_msg = await self._original_response_service.send_processing_message(
                        update, user_id=ctx.user_id, user_lang=ctx.language
                    )
                    if processing_msg and context and hasattr(context, "user_data") and context.user_data is not None:
                        context.user_data["_processing_msg"] = processing_msg
            ctx.processing_msg = processing_msg

            # Route by input_type
            if ctx.input_type == "callback":
                await self._route_callback(ctx)
                return
            if ctx.input_type == "command" and ctx.command:
                await self._route_command(ctx)
                return
            if ctx.input_type == "text":
                await self._route_to_agent(ctx)
                return
            if ctx.input_type == "voice":
                await self.message_handlers.on_voice(update, context)
                return
            if ctx.input_type == "image":
                await self.message_handlers.on_image(update, context)
                return
            if ctx.input_type == "pdf_document":
                await self.message_handlers.on_pdf_document(update, context)
                return
            if ctx.input_type == "location":
                await self.message_handlers.on_location_shared(update, context)
                return
            if ctx.input_type == "poll":
                await self.message_handlers.on_poll_created(update, context)
                return
            if ctx.input_type == "poll_answer":
                await self.message_handlers.on_poll_answer(update, context)
                return
            if ctx.input_type == "edited_message":
                await self._on_message_edited(ctx)
                return
            if ctx.input_type == "reaction":
                await self._on_reaction(ctx)
                return
            if ctx.input_type == "pinned_message":
                await self._on_message_pinned(ctx)
                return
            if ctx.input_type == "chat_member":
                await self._on_chat_member(ctx)
                return
            if ctx.input_type == "new_chat_members":
                return
            if ctx.input_type == "left_chat_member":
                left_user = ctx.metadata.get("left_chat_member")
                if left_user and not getattr(left_user, "is_bot", False):
                    await self._maybe_offer_reserve_registration(ctx.platform_context.bot, ctx.chat_id)
                    club = self._get_club_for_group_chat(ctx.chat_id)
                    if club:
                        user_id = getattr(left_user, "id", None)
                        if user_id:
                            ClubsRepository().remove_member(club["club_id"], user_id)
                            logger.info("club_member_sync (left_chat_member): removed user %s from club %s", user_id, club["club_id"])
                return

            logger.warning("dispatch: unhandled input_type=%s", ctx.input_type)
            await self._route_to_agent(ctx)
        finally:
            await self._cleanup_orphan_processing_message(context)

    def _is_group_chat(self, ctx: InputContext) -> bool:
        chat_type = ctx.metadata.get("chat_type")
        if chat_type in {"group", "supergroup"}:
            return True
        chat = getattr(ctx.platform_update, "effective_chat", None)
        if chat and getattr(chat, "type", None) in {"group", "supergroup"}:
            return True
        return bool(ctx.chat_id and ctx.chat_id < 0)

    async def _handle_group_input(self, ctx: InputContext) -> None:
        """Keep group behavior club-scoped and avoid personal assistant routing."""
        if ctx.input_type == "new_chat_members":
            await self._welcome_group_members(ctx)
            return

        if ctx.input_type == "left_chat_member":
            left_user = ctx.metadata.get("left_chat_member")
            if left_user and not getattr(left_user, "is_bot", False):
                await self._maybe_offer_reserve_registration(ctx.platform_context.bot, ctx.chat_id)
                club = self._get_club_for_group_chat(ctx.chat_id)
                if club:
                    ClubsRepository().remove_member(club["club_id"], left_user.id)
            return

        if ctx.input_type == "text":
            self._record_group_visible_message(ctx)
            if await self._handle_group_content_links(ctx):
                return

        if ctx.input_type == "command":
            command, _, target = (ctx.command or "").lower().partition("@")
            if target and is_reply_only_group(ctx.chat_id):
                username, _ = await self._resolve_bot_identity(ctx)
                if target != username:
                    return
            if command == "status":
                await self._reply_with_group_club_summary(ctx)
            elif command == "club":
                await self._reply_with_group_club_info(ctx)
            return

        # Skip non-text noise (stickers, gifs, etc. arrive as non-text update types)
        if ctx.input_type != "text" or not (ctx.raw_text or "").strip():
            return

        if is_reply_only_group(ctx.chat_id):
            username, bot_id = await self._resolve_bot_identity(ctx)
            message = ctx.platform_update.effective_message
            reply = getattr(message, "reply_to_message", None)
            reply_user = getattr(reply, "from_user", None)
            mentioned = username and re.search(
                rf"(?<![\w@])@{re.escape(username)}(?!\w)", ctx.raw_text, re.IGNORECASE
            )
            if mentioned or (bot_id and getattr(reply_user, "id", None) == bot_id):
                await self._handle_group_llm_message(
                    ctx, reply_context=self._get_group_reply_context(ctx)
                )
            return

        bot_self_aliases = await self._get_bot_self_aliases(ctx)
        is_mentioned = await self._message_addresses_bot(ctx, bot_self_aliases=bot_self_aliases)
        router_message = await self._clean_group_user_message(
            ctx,
            bot_self_aliases=bot_self_aliases,
            fallback_text=False,
        )
        conversation_state = self._get_group_conversation_state(ctx)
        reply_context = self._get_group_reply_context(ctx)
        club = self._get_club_for_group_chat(ctx.chat_id)
        vibe = (club or {}).get("club_vibe") or "coach"
        club_id = (club or {}).get("club_id", "")
        club_language = (club or {}).get("club_language")
        ptb_context = getattr(ctx, "platform_context", None)
        bot_data = getattr(ptb_context, "bot_data", {}) if ptb_context else {}

        # Soft check-ins become DB ground truth before router/LLM context is built.
        if club:
            await self._maybe_record_group_activity_checkin(ctx, club, bot_data)

        member_status = self._get_today_checkin_status(club_id, club_language) if club else []
        sender_name = ctx.metadata.get("sender_name") or ""
        sender_checked_in = any(
            m.get("status") == "done" and (
                str(m.get("user_id") or "") == str(ctx.user_id)
                or (
                    sender_name
                    and (
                        m.get("name") == sender_name
                        or (m.get("non_latin_name") and m["non_latin_name"] == sender_name)
                        or (m.get("latin_name") and m["latin_name"] == sender_name)
                    )
                )
            )
            for m in member_status
        )

        # Call Groq router for every text message — it decides IGNORE/REACT_EMOJI/SHORT_REPLY/FULL_REPLY.
        # It needs to know who the message was aimed at: without the reply target
        # and the roster it can only reason about whether the bot itself was
        # addressed, and answers every side conversation as if it were invited.
        decision: RouterDecision = await asyncio.to_thread(
            route_group_message,
            router_message,
            sender_name,
            vibe,
            is_mentioned,
            self._group_transcript_before_current(ctx),
            conversation_state=conversation_state,
            reply_to_bot=bool(reply_context.get("reply_to_is_bot")),
            reply_to_sender_name=reply_context.get("reply_to_sender_name"),
            member_names=self._group_member_names(member_status, ctx.user_id),
        )
        # The daily budget shapes the action rather than gating it: a spontaneous
        # text reply that no longer fits becomes an emoji reaction, so the bot
        # gets quieter over the day instead of disappearing mid-conversation.
        action = apply_budget(bot_data, ctx.chat_id, vibe, decision.action, is_commanded=is_mentioned)
        logger.debug(
            "group_router: %s → %s (%s)%s",
            sender_name,
            action,
            decision.reason,
            "" if action == decision.action else f" [budget: was {decision.action}]",
        )

        if action == "IGNORE":
            return

        delay = delay_for(action, is_commanded=is_mentioned)

        if action == "REACT_EMOJI":
            await asyncio.sleep(delay)
            await self._send_emoji_reaction(ctx, decision.emoji)
            return

        await asyncio.sleep(delay)
        if is_mentioned:
            await self._handle_group_llm_message(
                ctx,
                member_status=member_status,
                sender_checked_in=sender_checked_in,
                short_reply=(action == "SHORT_REPLY"),
                conversation_state=conversation_state,
                reply_context=reply_context,
                bot_self_aliases=bot_self_aliases,
            )
        else:
            await self._handle_group_task_completion(
                ctx,
                member_status=member_status,
                sender_checked_in=sender_checked_in,
                short_reply=(action == "SHORT_REPLY"),
                conversation_state=conversation_state,
                reply_context=reply_context,
                bot_self_aliases=bot_self_aliases,
            )

    async def _handle_group_content_links(self, ctx: InputContext) -> bool:
        from services.club_content_ingest_service import group_content_urls, ingest_club_links

        user = getattr(ctx.platform_update, "effective_user", None)
        if not ctx.user_id or getattr(user, "is_bot", False):
            return False
        message = getattr(ctx.platform_update, "effective_message", None)
        urls = group_content_urls(ctx.raw_text or "", message,
                                  getattr(getattr(self, "message_handlers", None), "miniapp_url", "") or "https://xaana.club")
        if not urls:
            return False
        club = await asyncio.to_thread(self._get_club_for_group_chat, ctx.chat_id)
        if not club:
            return False
        try:
            await ingest_club_links(urls, str(club["club_id"]), ctx.user_id)
        except PermissionError:
            return True  # Don't route a nonmember's link to the assistant.
        except Exception:
            logger.exception("Club content import failed: club=%s message=%s", club["club_id"], ctx.message_id)
            message = ("این پیوند هنوز به باشگاه اضافه نشد. لطفاً دوباره بفرست."
                       if str(club.get("club_language") or "").startswith("fa")
                       else "This link wasn't added to the club yet. Please send it again.")
            await self._reply_to_group_message(ctx, message, parse_mode=None)
        return True

    async def _on_chat_join_request_update(self, update, context) -> None:
        """Join requests have no normal message, so handle them outside dispatch()."""
        request = getattr(update, "chat_join_request", None)
        bot = getattr(context, "bot", None)
        if not request or not bot:
            return
        try:
            result = await handle_reserve_join_request(bot, request)
            logger.info("Reserve join request %s for chat %s", result, request.chat.id)
        except Exception as error:
            logger.exception(
                "Reserve join request failed for chat %s and user %s: %s",
                request.chat.id, request.from_user.id, type(error).__name__,
            )
            await self._notify_admins_about_group_setup(
                bot=bot,
                message=(
                    "Reserve join request needs attention.\n"
                    f"Chat ID: {request.chat.id}\n"
                    f"Requester ID: {request.from_user.id}\n"
                    f"Failure: {type(error).__name__}. Check the new member's role in the group."
                ),
            )

    def _claim_welcome(self, ctx: InputContext, members: list) -> list:
        """Filter `members` down to those not welcomed in this chat yet.

        Telegram announces a join twice — once as a new_chat_members service
        message, once as a chat_member update — and which of the two arrives
        depends on the group size and how the person joined. We listen to both
        so nobody slips in unnoticed, and dedupe here so nobody gets two hellos.
        """
        ptb_context = getattr(ctx, "platform_context", None)
        bot_data = getattr(ptb_context, "bot_data", None)
        if bot_data is None:
            return list(members)
        seen = bot_data.setdefault("welcomed_members", {})
        now = time.time()
        for key, stamp in list(seen.items()):
            if now - stamp > 3600:
                del seen[key]
        fresh = []
        for member in members:
            key = f"{ctx.chat_id}:{getattr(member, 'id', None)}"
            if key in seen:
                continue
            seen[key] = now
            fresh.append(member)
        return fresh

    async def _welcome_group_members(self, ctx: InputContext, members: list | None = None) -> None:
        members = members if members is not None else (ctx.metadata.get("new_chat_members") or [])
        members = [m for m in members if not getattr(m, "is_bot", False)]
        allowed_members = []
        for member in members:
            if reserve_join_policy(ctx.chat_id, member.id) is False:
                try:
                    await ctx.platform_context.bot.ban_chat_member(ctx.chat_id, member.id)
                    await ctx.platform_context.bot.unban_chat_member(ctx.chat_id, member.id, only_if_banned=True)
                except Exception as error:
                    logger.warning("Could not remove unauthorized reserve join in %s: %s", ctx.chat_id, type(error).__name__)
                continue
            allowed_members.append(member)
        members = allowed_members
        members = self._claim_welcome(ctx, members)
        human_names = []
        for member in members:
            name = (getattr(member, "first_name", "") or getattr(member, "username", "") or "").strip()
            if name:
                human_names.append(name)
        if not human_names:
            return

        club = self._get_club_for_group_chat(ctx.chat_id)
        if not club:
            if is_reply_only_group(ctx.chat_id):
                return
            # The group isn't linked to a club yet (setup still in progress).
            # Say something anyway — an arriving member met by silence is the
            # worst possible first impression of the bot.
            await ctx.platform_context.bot.send_message(
                chat_id=ctx.chat_id,
                text=(
                    f"Welcome {', '.join(human_names)}! 👋 I'm Xaana. "
                    "This group isn't connected to a club yet — once the admin links it, "
                    "I'll track the shared promise and daily check-ins here."
                ),
                parse_mode=None,
            )
            return

        # Sync new members into club_members
        repo = ClubsRepository()
        for member in members:
            if getattr(member, "is_bot", False):
                continue
            member_id = getattr(member, "id", None)
            if member_id:
                added = repo.add_member(
                    club["club_id"],
                    member_id,
                    first_name=getattr(member, "first_name", None),
                    username=getattr(member, "username", None),
                )
                if added:
                    logger.info("club_member_sync (new_chat_members): added user %s to club %s", member_id, club["club_id"])

        if is_reply_only_group(ctx.chat_id):
            return

        names_str = ", ".join(human_names)
        prompt = (
            f"{names_str} just joined the group. "
            f"Write a short, warm welcome (2-3 lines max). "
            f"Mention they joined {club['club_name']} and the shared promise. "
            f"Tell them to use /club to learn more. No markdown."
        )
        target_text = ""
        if club.get("target_count_per_week") is not None:
            t = float(club["target_count_per_week"])
            target_text = f"{int(t) if t.is_integer() else t} times/week"
        message = await asyncio.to_thread(
            self.llm_handler.get_response_group_safe,
            prompt,
            {
                "club_name": club.get("club_name"),
                "promise_text": club.get("promise_text"),
                "target_text": target_text,
                "club_vibe": club.get("club_vibe"),
                "club_description": club.get("club_description"),
                "club_goal": club.get("club_goal"),
                "recent_messages": [],
                "member_status": [],
            },
            club.get("club_language"),
        )
        message = str(message or "").strip()
        if not message:
            # Fallback to simple template if LLM fails
            message = f"Welcome {names_str}! 👋 This group is connected to {club['club_name']} on Xaana. Use /club to see the shared promise."
        sent = await ctx.platform_context.bot.send_message(chat_id=ctx.chat_id, text=message, parse_mode=None)
        self._record_group_bot_message(ctx, message, sent_message=sent)

    async def _reply_with_group_club_summary(self, ctx: InputContext) -> None:
        from services.club_reminder_service import (
            build_club_reminder_message,
            create_club_checkin_keyboard,
            _display_name,
            _owner_timezone,
        )
        from repositories.actions_repo import ActionsRepository

        club = self._get_club_for_group_chat(ctx.chat_id)
        if not club:
            club = self._link_ready_club_for_group_chat(ctx)
        if not club:
            await self._reply_with_group_setup_help(ctx)
            return

        club_id = club["club_id"]
        club_name = club["club_name"]
        language = club.get("club_language")
        timezone_name = _owner_timezone(str(club.get("owner_user_id") or ""))

        clubs_repo = ClubsRepository()
        actions_repo = ActionsRepository()

        raw_members = clubs_repo.get_club_members_promises(club_id)
        if not raw_members:
            await self._reply_to_group_message(ctx, f"{club_name} has no active members yet.", parse_mode=None)
            return

        promise_text = next((m.get("promise_text") for m in raw_members if m.get("promise_text")), None)
        promise_uuid = next((m.get("promise_uuid") for m in raw_members if m.get("promise_uuid")), None)

        checked_in_today = actions_repo.get_today_checkins(promise_uuid) if promise_uuid else set()

        members = []
        for m in raw_members:
            uid = int(m["user_id"])
            streak = 0
            if promise_uuid:
                try:
                    streak = actions_repo.get_checkin_streak(uid, promise_uuid)
                except Exception:
                    pass
            status = "done" if str(uid) in checked_in_today else None
            members.append({
                "user_id": uid,
                "name": _display_name(m, language),
                "promise_text": m.get("promise_text"),
                "status": status,
                "streak": streak,
            })

        message = build_club_reminder_message(
            club_name,
            members,
            promise_text=promise_text,
            language=language,
            timezone=timezone_name,
        )
        if not message:
            await self._reply_to_group_message(ctx, f"{club_name} — no promise set yet.", parse_mode=None)
            return

        keyboard = create_club_checkin_keyboard(club_id) if promise_uuid else None
        sent = await ctx.platform_context.bot.send_message(
            chat_id=ctx.chat_id,
            text=message,
            parse_mode=None,
            reply_markup=keyboard,
        )
        self._record_group_bot_message(ctx, message, sent_message=sent)
        if keyboard and sent:
            try:
                bot_data = ctx.platform_context.bot_data
                if "club_checkins" not in bot_data:
                    bot_data["club_checkins"] = {}
                bot_data["club_checkins"][(sent.chat_id, sent.message_id)] = {
                    "club_id": club_id,
                    "club_name": club_name,
                    "promise_text": promise_text,
                    "promise_uuid": promise_uuid,
                    "language": language,
                    "timezone": timezone_name,
                    "members": members,
                    "sent_at_utc": datetime.utcnow().isoformat(),
                }
            except Exception:
                pass

            # Pin the status card silently so it's always visible at the top
            try:
                await ctx.platform_context.bot.pin_chat_message(
                    chat_id=ctx.chat_id,
                    message_id=sent.message_id,
                    disable_notification=True,
                )
            except Exception as e:
                logger.debug("Could not pin /status message in chat %s: %s", ctx.chat_id, e)

    async def _reply_with_group_club_info(self, ctx: InputContext) -> None:
        """Static club info card for /club — no check-in data, no keyboard."""
        club = self._get_club_for_group_chat(ctx.chat_id)
        if not club:
            club = self._link_ready_club_for_group_chat(ctx)
        if not club:
            await self._reply_with_group_setup_help(ctx)
            return

        lang = club.get("club_language")
        raw_members = ClubsRepository().get_club_members_promises(club["club_id"])
        member_count = len(raw_members)

        lines = [f"🏷 {club['club_name']}"]
        if club.get("club_description"):
            lines.append(club["club_description"])
        lines.append("")
        if club.get("promise_text"):
            lines.append(f"{_ct(lang, 'promise')}: {club['promise_text']}")
        if club.get("target_count_per_week") is not None:
            t = float(club["target_count_per_week"])
            lines.append(f"{_ct(lang, 'target')}: {int(t) if t.is_integer() else t}×/week")
        if club.get("club_checkin_what_counts"):
            lines.append(f"{_ct(lang, 'checkin')}: {club['club_checkin_what_counts']}")
        if club.get("club_vibe"):
            lines.append(f"{_ct(lang, 'vibe')}: {club['club_vibe']}")
        lines.append(f"{_ct(lang, 'members')}: {member_count}")

        await self._reply_to_group_message(ctx, "\n".join(lines), parse_mode=None)

    async def _reply_with_group_setup_help(self, ctx: InputContext) -> None:
        msg = await asyncio.to_thread(
            self.llm_handler.get_response_group_safe,
            (
                "This Telegram group is not yet connected to a Xaana club. "
                "Briefly explain how to get connected (add bot as admin, ask Xaana admin to confirm the link). "
                "Mention they can use /club once connected. Keep it short — 3-4 lines max."
            ),
            {"recent_messages": [], "member_status": []},
            None,
        )
        msg = str(msg or "").strip()
        if not msg:
            msg = "This group isn't connected to a Xaana club yet. Add me as admin and ask a Xaana admin to confirm the link. Then use /club."
        await self._reply_to_group_message(ctx, msg, parse_mode=None)

    @staticmethod
    def _is_emoji_only(text: str) -> bool:
        """Return True if the text contains only emoji, whitespace, or common reaction chars."""
        import re
        # Strip bot mention, whitespace, common punctuation
        cleaned = re.sub(r"@\w+", "", text).strip()
        if not cleaned:
            return True
        # Remove all emoji (Unicode ranges covering emoji blocks)
        no_emoji = re.sub(
            r"[\U0001F300-\U0001FFFF"
            r"\U00002600-\U000027BF"
            r"\U0001F000-\U0001F02F"
            r"\u2000-\u206F"
            r"\uFE00-\uFE0F"
            r"\u20D0-\u20FF"
            r"]+",
            "",
            cleaned,
        ).strip()
        return len(no_emoji) == 0

    @staticmethod
    def _is_short_ack(text: str) -> bool:
        """Return True for short social acknowledgements that don't need a bot reply."""
        import re
        cleaned = re.sub(r"@\w+", "", text).strip()
        if not cleaned or len(cleaned) > 30:
            return False
        ack_pattern = re.compile(
            r"^(ok|okay|اوا|باشه|ممنون|thanks|آره|نه|هوم|آها|عالی|ایول|خب|خوب|"
            r"سلام|hi|hey|wow|oh|اوه|ههه|هاها|مرسی|دستت درد نکنه|👌|🙏|👍)+[!.،؟?]*$",
            re.IGNORECASE,
        )
        return bool(ack_pattern.match(cleaned))

    @staticmethod
    def _is_task_completion(text: str) -> bool:
        """
        Return True if the message looks like a member sharing that they completed
        the club activity — regardless of whether they @mentioned the bot.
        Intentionally general: game result shares, workout logs, 'I did it' messages.
        """
        import re
        if not text or len(text.strip()) < 5:
            return False
        patterns = [
            r"\d\s*/\s*\d",                      # score like 1/6, 3/5
            r"[\U0001F7E9\U0001F7E8\U0001F7E5\U0001F7E6\U0001F7E7\U00002B1B\U00002B1C]{3,}",  # coloured squares
            r"بازی کردم|played|did it|انجام دادم|زدم|دویدم|ran|finished|تموم کردم",
            r"روز\s*\d+\s*ام",                   # "Day N" in Persian
            r"streak|روز\s+پشت\s+هم",
            r"حریف\s*می.طلبم|challenge",         # challenge call-out
        ]
        combined = re.compile("|".join(patterns), re.IGNORECASE | re.UNICODE)
        return bool(combined.search(text))

    async def _maybe_record_group_activity_checkin(self, ctx: InputContext, club: dict, bot_data: dict) -> bool:
        """Auto-count high-confidence group activity evidence as today's club check-in."""
        evidence = detect_activity_evidence(
            ctx.raw_text or "",
            what_counts=club.get("club_checkin_what_counts"),
            promise_text=club.get("promise_text"),
        )
        if not evidence.matched:
            return False
        if not ctx.user_id or not club.get("club_id"):
            return False

        from repositories.actions_repo import ActionsRepository

        club_id = str(club["club_id"])
        clubs_repo = ClubsRepository()
        try:
            raw_members = clubs_repo.get_club_members_promises(club_id)
        except Exception as exc:
            logger.debug("soft_checkin: could not load club members for %s: %s", club_id, exc)
            return False

        member_row = next((m for m in raw_members if str(m.get("user_id")) == str(ctx.user_id)), None)
        if not member_row:
            return False

        promise_uuid = next((m.get("promise_uuid") for m in raw_members if m.get("promise_uuid")), None)
        if not promise_uuid:
            return False

        actions_repo = ActionsRepository()
        try:
            checked_in = clubs_repo.get_today_club_checkins(club_id)
            is_new_checkin = str(ctx.user_id) not in checked_in
            if is_new_checkin:
                notes = f"source=group_activity_evidence;reason={evidence.reason[:120]}"
                actions_repo.append_club_checkin(ctx.user_id, promise_uuid, notes=notes)
                logger.info(
                    "soft_checkin: recorded user %s in club %s (%s, %.2f)",
                    ctx.user_id,
                    club_id,
                    evidence.reason,
                    evidence.confidence,
                )
            has_live_card = any(
                str(s.get("club_id") or "") == club_id
                for s in (bot_data.get("club_checkins") or {}).values()
                if isinstance(s, dict)
            )
            await self._refresh_group_checkin_cards(ctx, club, bot_data, promise_uuid)
            if is_new_checkin and not has_live_card:
                # No reminder card to update — give the user visible feedback
                try:
                    sender_name = ctx.metadata.get("sender_name") or "You"
                    bot = getattr(ctx.platform_context, "bot", None)
                    if bot:
                        await bot.send_message(
                            chat_id=ctx.chat_id,
                            text=f"✅ {sender_name}, check-in recorded for today! 🔥",
                        )
                except Exception as fb_exc:
                    logger.debug("soft_checkin: feedback reply failed: %s", fb_exc)
            return True
        except Exception as exc:
            logger.warning("soft_checkin: failed for user %s club %s: %s", ctx.user_id, club_id, exc)
            return False

    async def _refresh_group_checkin_cards(
        self,
        ctx: InputContext,
        club: dict,
        bot_data: dict,
        promise_uuid: str,
    ) -> None:
        """Best-effort refresh of any live check-in cards cached in bot_data."""
        if not bot_data or "club_checkins" not in bot_data:
            return

        from repositories.actions_repo import ActionsRepository
        from services.club_reminder_service import (
            build_club_reminder_message,
            create_club_checkin_keyboard,
            _owner_timezone,
        )

        club_id = str(club.get("club_id") or "")
        if not club_id:
            return

        actions_repo = ActionsRepository()
        checked_in = actions_repo.get_today_checkins(promise_uuid)
        language = club.get("club_language")
        timezone_name = _owner_timezone(str(club.get("owner_user_id") or ""))
        bot = getattr(ctx.platform_context, "bot", None)

        for state_key, state in list(bot_data.get("club_checkins", {}).items()):
            if str(state.get("club_id") or "") != club_id:
                continue
            if isinstance(state_key, tuple) and state_key and state_key[0] != ctx.chat_id:
                continue

            members = state.get("members") or []
            for member in members:
                uid = str(member.get("user_id"))
                if uid in checked_in:
                    member["status"] = "done"
                elif member.get("status") == "done":
                    member["status"] = None
                try:
                    member["streak"] = actions_repo.get_checkin_streak(int(member["user_id"]), promise_uuid)
                except Exception:
                    pass

            state["language"] = state.get("language") or language
            state["timezone"] = state.get("timezone") or timezone_name
            sent_at = state.get("sent_at_utc")
            try:
                now_utc_card = datetime.fromisoformat(sent_at) if sent_at else None
            except Exception:
                now_utc_card = None
            new_text = build_club_reminder_message(
                state.get("club_name") or club.get("club_name") or "Club",
                members,
                promise_text=state.get("promise_text") or club.get("promise_text"),
                language=state.get("language"),
                now_utc=now_utc_card,
                timezone=state.get("timezone"),
            )
            if not bot or not new_text or not isinstance(state_key, tuple) or len(state_key) != 2:
                continue
            try:
                await bot.edit_message_text(
                    chat_id=state_key[0],
                    message_id=state_key[1],
                    text=new_text,
                    parse_mode=None,
                    reply_markup=create_club_checkin_keyboard(club_id),
                )
            except Exception as exc:
                logger.debug("soft_checkin: could not refresh check-in card %s: %s", state_key, exc)

    async def _maybe_capture_onboarding_reply(self, ctx: InputContext, ptb_context) -> bool:
        """
        If this user has a pending club onboarding free-text question, capture
        their reply as the club_goal and clear the pending state.
        Returns True if the message was consumed.
        """
        try:
            pending = ptb_context.bot_data.get("club_onboarding_pending", {})
            state = pending.get(ctx.user_id)
            if not state:
                return False

            goal_text = (ctx.raw_text or "").strip()
            if not goal_text or len(goal_text) < 5:
                return False  # too short — let normal DM flow handle it

            club_id = state["club_id"]
            club_name = state["club_name"]
            ClubsRepository().update_club_context(club_id, club_goal=goal_text)
            from memory.club_memory import club_memory_upsert_fact
            club_memory_upsert_fact(self.root_dir, club_id, "club_goal", goal_text)
            pending.pop(ctx.user_id, None)

            await ctx.platform_context.bot.send_message(
                chat_id=ctx.user_id,
                text=f"Got it! I'll keep that in mind for {club_name}. You're all set — I'm ready to coach the group.",
                parse_mode=None,
            )
            logger.info("club_onboarding: captured goal for club %s from user %s", club_id, ctx.user_id)
            return True
        except Exception as e:
            logger.warning("_maybe_capture_onboarding_reply error: %s", e)
            return False

    def _get_club_memory_block(self, club_id: str) -> str:
        """Return formatted club memory for LLM prompt injection."""
        try:
            from memory.club_memory import club_memory_format_for_prompt
            return club_memory_format_for_prompt(self.root_dir, club_id)
        except Exception:
            return ""

    def _get_recent_club_checkin_context(self, club_id: str, days: int = 7, language: str | None = None) -> dict:
        """Return compact, club-scoped recent check-ins for group LLM context."""
        if not club_id:
            return {}
        try:
            from services.club_reminder_service import _display_name
            rows = ClubsRepository().get_recent_checkins(club_id, days=days)
            entries = []
            for row in rows:
                checkin_date = row.get("checkin_date")
                entries.append({
                    "name": _display_name(row, language),
                    "non_latin_name": (row.get("non_latin_name") or "").strip(),
                    "latin_name": (row.get("latin_name") or "").strip(),
                    "date": str(checkin_date) if checkin_date else "",
                    "count": int(row.get("checkin_count") or 1),
                })
            return {"days": days, "entries": entries}
        except Exception as exc:
            logger.debug("_get_recent_club_checkin_context failed for club %s: %s", club_id, exc)
            return {}

    def _get_today_checkin_status(self, club_id: str, language: str | None = None) -> list[dict]:
        """
        Return today's check-in status for every active club member.
        Each entry: {"user_id": str, "name": str, "status": "done" | "pending"}
        """
        from services.club_reminder_service import _display_name
        try:
            clubs_repo = ClubsRepository()
            raw_members = clubs_repo.get_club_members_promises(club_id)
            if not raw_members:
                return []
            checked_in = clubs_repo.get_today_club_checkins(club_id)
            return [
                {
                    "user_id": str(m["user_id"]),
                    "name": _display_name(m, language),
                    "username": (m.get("username") or "").strip(),
                    "non_latin_name": (m.get("non_latin_name") or "").strip(),
                    "latin_name": (m.get("latin_name") or "").strip(),
                    "status": "done" if str(m["user_id"]) in checked_in else "pending",
                }
                for m in raw_members
            ]
        except Exception:
            return []

    async def _send_emoji_reaction(self, ctx: InputContext, emoji: str) -> None:
        """Add an emoji reaction to the triggering message without sending any text."""
        try:
            from telegram import ReactionTypeEmoji
            message = getattr(ctx.platform_update, "effective_message", None)
            if not message:
                return
            await message.set_reaction([ReactionTypeEmoji(emoji)])
        except Exception as e:
            logger.debug("_send_emoji_reaction failed: %s", e)

    async def _handle_group_task_completion(
        self,
        ctx: InputContext,
        member_status: list | None = None,
        sender_checked_in: bool = False,
        short_reply: bool = False,
        conversation_state: str = "cold",
        reply_context: dict | None = None,
        bot_self_aliases: list[str] | None = None,
    ) -> None:
        """React proactively when a member shares a task completion without @mentioning the bot."""
        club = self._get_club_for_group_chat(ctx.chat_id)
        if not club:
            return

        sender_name = ctx.metadata.get("sender_name") or "Someone"
        text = ctx.raw_text or ""
        target_text = ""
        if club.get("target_count_per_week") is not None:
            t = float(club["target_count_per_week"])
            target_text = f"{int(t) if t.is_integer() else t} times/week"

        if member_status is None:
            member_status = self._get_today_checkin_status(club.get("club_id", ""), club.get("club_language"))

        # Neutral framing on purpose: "shared" read as a completion claim, so an
        # aside about a bug or a link came back congratulated as a check-in.
        response = await asyncio.to_thread(
            self.llm_handler.get_response_group_safe,
            f"{sender_name} wrote in the group: {text}",
            {
                "chat_id": ctx.chat_id,
                "club_name": club.get("club_name"),
                "club_description": club.get("club_description"),
                "club_vibe": club.get("club_vibe"),
                "club_checkin_what_counts": club.get("club_checkin_what_counts"),
                "club_goal": club.get("club_goal"),
                "club_memory": self._get_club_memory_block(club.get("club_id", "")),
                "promise_text": club.get("promise_text"),
                "target_text": target_text,
                "recent_messages": self._get_recent_group_messages(ctx),
                "member_status": member_status,
                "sender_name": sender_name,
                "sender_checked_in": sender_checked_in,
                "proactive": True,
                "short_reply": short_reply,
                "conversation_state": conversation_state,
                "reply_context": reply_context or {},
                "bot_self_aliases": bot_self_aliases or [],
                "response_mode": "PROACTIVE",
            },
            club.get("club_language"),
        )
        response = str(response or "").strip()
        if response:
            await self._reply_to_group_message(ctx, response, parse_mode=None)

    async def _handle_group_llm_message(
        self,
        ctx: InputContext,
        member_status: list | None = None,
        sender_checked_in: bool = False,
        short_reply: bool = False,
        conversation_state: str = "cold",
        reply_context: dict | None = None,
        bot_self_aliases: list[str] | None = None,
    ) -> None:
        club = self._get_club_for_group_chat(ctx.chat_id)
        if not club:
            club = self._link_ready_club_for_group_chat(ctx)
        if not club:
            await self._reply_with_group_setup_help(ctx)
            return

        sender_name = ctx.metadata.get("sender_name") or ""
        user_message = await self._clean_group_user_message(ctx, bot_self_aliases=bot_self_aliases)
        target_text = ""
        if club.get("target_count_per_week") is not None:
            target = float(club["target_count_per_week"])
            target_text = str(int(target)) if target.is_integer() else str(target)
            target_text = f"{target_text} times/week"

        if member_status is None:
            member_status = self._get_today_checkin_status(club.get("club_id", ""), club.get("club_language"))
        recent_checkins = self._get_recent_club_checkin_context(
            club.get("club_id", ""),
            days=7,
            language=club.get("club_language"),
        )

        processing_msg = await self._reply_to_group_message(
            ctx,
            _ct(club.get("club_language"), "thinking"),
            parse_mode=None,
            record_history=False,
        )
        response_text = await asyncio.to_thread(
            self.llm_handler.get_response_group_safe,
            user_message,
            {
                "chat_id": ctx.chat_id,
                "club_name": club.get("club_name"),
                "club_description": club.get("club_description"),
                "club_vibe": club.get("club_vibe"),
                "club_checkin_what_counts": club.get("club_checkin_what_counts"),
                "club_goal": club.get("club_goal"),
                "club_memory": self._get_club_memory_block(club.get("club_id", "")),
                "promise_text": club.get("promise_text"),
                "target_text": target_text,
                "recent_messages": self._get_recent_group_messages(ctx),
                "member_status": member_status,
                "recent_checkins": recent_checkins,
                "sender_name": sender_name,
                "sender_checked_in": sender_checked_in,
                "short_reply": short_reply,
                "conversation_state": conversation_state,
                "reply_context": reply_context or {},
                "bot_self_aliases": bot_self_aliases or [],
                "response_mode": "SHORT_REPLY" if short_reply else "FULL_REPLY",
            },
            club.get("club_language"),
        )
        response_text, followup_action = extract_group_followup(str(response_text or ""))
        response_text = response_text.strip()
        if not response_text and not followup_action:
            response_text = "I am having trouble right now. Please try again in a moment."

        if response_text:
            delivered = False
            if processing_msg:
                try:
                    await processing_msg.edit_text(text=response_text, parse_mode=None)
                    self._record_group_bot_message(ctx, response_text, sent_message=processing_msg)
                    delivered = True
                except Exception as e:
                    logger.debug("Could not edit group processing reply: %s", e)
            if not delivered:
                await self._reply_to_group_message(ctx, response_text, parse_mode=None)
        elif processing_msg:
            # The reply was the action alone; drop the "thinking" placeholder so the
            # follow-up stands on its own instead of trailing an empty message.
            try:
                await processing_msg.delete()
            except Exception as e:
                logger.debug("Could not clear group processing reply: %s", e)

        if followup_action:
            await self._run_group_followup(ctx, followup_action)

    # A reply may ask for one follow-up message; repeated asks inside this window
    # reuse the first one rather than posting the reminder again.
    _FOLLOWUP_COOLDOWN_SECONDS = 1800

    async def _run_group_followup(self, ctx: InputContext, action: str) -> None:
        """Send the second message a reply asked for.

        The group responder has no tools, so "I'll remind them" used to be a
        promise nothing could keep — it would answer warmly and then never act.
        It can now request one concrete follow-up, which lands as its own message
        straight after the reply it was promised in.
        """
        if action != GROUP_FOLLOWUP_REMIND_PENDING:
            logger.debug("group_followup: unknown action %r for chat %s", action, ctx.chat_id)
            return

        ptb_context = getattr(ctx, "platform_context", None)
        bot_data = getattr(ptb_context, "bot_data", None)
        if bot_data is not None:
            seen = bot_data.setdefault("group_followup_at", {})
            key = f"{ctx.chat_id}:{action}"
            now = time.time()
            if now - float(seen.get(key) or 0.0) < self._FOLLOWUP_COOLDOWN_SECONDS:
                logger.debug("group_followup: %s cooling down for chat %s", action, ctx.chat_id)
                return
            seen[key] = now

        # Short beat so the two messages read as a reply and then an action,
        # rather than as one wall of text.
        await asyncio.sleep(2)
        logger.info("group_followup: running %s for chat %s", action, ctx.chat_id)
        await self._reply_with_group_club_summary(ctx)

    async def _reply_to_group_message(self, ctx: InputContext, text: str, **kwargs):
        record_history = bool(kwargs.pop("record_history", True))
        message = getattr(ctx.platform_update, "effective_message", None)
        if message:
            try:
                sent = await message.reply_text(text=text, **kwargs)
                if record_history:
                    self._record_group_bot_message(ctx, text, sent_message=sent)
                return sent
            except Exception as e:
                logger.debug("Could not reply to group message directly: %s", e)

        bot = getattr(ctx.platform_context, "bot", None)
        if not bot:
            return None
        sent = await bot.send_message(chat_id=ctx.chat_id, text=text, **kwargs)
        if record_history:
            self._record_group_bot_message(ctx, text, sent_message=sent)
        return sent

    async def _clean_group_user_message(
        self,
        ctx: InputContext,
        bot_self_aliases: list[str] | None = None,
        fallback_text: bool = True,
    ) -> str:
        message = getattr(ctx.platform_update, "effective_message", None)
        text_value = (
            getattr(message, "text", None)
            or getattr(message, "caption", None)
            or ctx.raw_text
            or ""
        )
        username, _bot_id = await self._resolve_bot_identity(ctx)
        cleaned = str(text_value or "").strip()
        if username:
            cleaned = cleaned.replace(f"@{username}", "").replace(f"@{username.lower()}", "")
        cleaned = self._strip_bot_self_references(cleaned, bot_self_aliases or await self._get_bot_self_aliases(ctx))

        command = (ctx.command or "").split("@", 1)[0].lower()
        if command:
            cleaned = cleaned.replace(f"/{ctx.command}", "", 1).strip()

        cleaned = cleaned.strip()
        if cleaned:
            return cleaned
        return "The user addressed you in the group." if fallback_text else ""

    def _message_timestamp_utc(self, message) -> str:
        value = getattr(message, "date", None)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat()
        return datetime.now(timezone.utc).isoformat()

    def _append_group_history(self, chat_id: int, entry: dict) -> None:
        if not chat_id:
            return
        history = self._group_chat_history[chat_id]
        message_id = entry.get("message_id")
        if message_id is not None:
            for idx, existing in enumerate(history):
                if existing.get("message_id") == message_id:
                    history[idx] = {**existing, **entry}
                    return
        history.append(entry)

    def _record_group_visible_message(self, ctx: InputContext) -> None:
        if not ctx.chat_id or not ctx.raw_text:
            return

        message = getattr(ctx.platform_update, "effective_message", None)
        sender = getattr(ctx.platform_update, "effective_user", None)
        sender_name = (
            getattr(sender, "first_name", None)
            or getattr(sender, "username", None)
            or getattr(sender, "full_name", None)
            or "Someone"
        )
        text_value = str(ctx.raw_text or "").strip()
        if not text_value:
            return

        reply_context = self._get_group_reply_context(ctx)
        self._append_group_history(ctx.chat_id, {
            "message_id": ctx.message_id,
            "sender_user_id": getattr(sender, "id", None),
            "sender_name": str(sender_name).strip()[:80] or "Someone",
            "text": text_value[:800],
            "created_at_utc": self._message_timestamp_utc(message),
            "is_bot": False,
            "reply_to_message_id": reply_context.get("reply_to_message_id"),
            "reply_to_sender_name": reply_context.get("reply_to_sender_name"),
            "reply_to_text": reply_context.get("reply_to_text"),
            "reply_to_is_bot": reply_context.get("reply_to_is_bot", False),
        })

    def _record_group_bot_message(self, ctx: InputContext, text: str, sent_message=None) -> None:
        if not ctx.chat_id or not text:
            return
        bot = getattr(ctx.platform_context, "bot", None)
        sender_name = (
            getattr(bot, "first_name", None)
            or getattr(bot, "username", None)
            or "Xaana"
        )
        reply_context = self._get_group_reply_context(ctx)
        # Inbound group messages are logged centrally in dispatch(), but group
        # replies are sent straight through the Telegram bot object rather than
        # ResponseService, so without this the stored transcript only ever had
        # the members' half of the conversation.
        try:
            from repositories.conversation_repo import ConversationRepository
            ConversationRepository().save_message(
                user_id=getattr(bot, "id", 0) or 0,
                message_type="bot",
                content=str(text or "")[:4000],
                message_id=getattr(sent_message, "message_id", None),
                chat_id=ctx.chat_id,
            )
        except Exception as e:
            logger.debug("Could not persist group bot message: %s", e)
        self._append_group_history(ctx.chat_id, {
            "message_id": getattr(sent_message, "message_id", None),
            "sender_user_id": getattr(bot, "id", None),
            "sender_name": str(sender_name).strip()[:80] or "Xaana",
            "text": str(text or "").strip()[:800],
            "created_at_utc": self._message_timestamp_utc(sent_message),
            "is_bot": True,
            "reply_to_message_id": ctx.message_id,
            "reply_to_sender_name": ctx.metadata.get("sender_name") or reply_context.get("reply_to_sender_name"),
            "reply_to_text": (ctx.raw_text or "")[:500],
            "reply_to_is_bot": False,
        })

    # The responder prompt already slices recent_messages[-28:]; this used to hand
    # it 16, so the extra room was never used.
    GROUP_HISTORY_WINDOW = 28
    _GROUP_HISTORY_REFETCH_SECONDS = 300

    def _get_recent_group_messages(self, ctx: InputContext) -> list[dict]:
        if not ctx.chat_id:
            return []
        live = list(self._group_chat_history.get(ctx.chat_id, []))
        if len(live) >= self.GROUP_HISTORY_WINDOW:
            return live[-self.GROUP_HISTORY_WINDOW:]

        # Process memory is cold — a restart or deploy cleared it, or this club is
        # quiet. The same conversation is in Postgres, so read it back rather than
        # answering as if the group had just started talking.
        stored = self._load_group_history(ctx.chat_id)
        if not stored:
            return live
        seen = {m.get("message_id") for m in live if m.get("message_id") is not None}
        merged = [m for m in stored if m.get("message_id") not in seen] + live
        return merged[-self.GROUP_HISTORY_WINDOW:]

    def _group_transcript_before_current(self, ctx: InputContext) -> list[dict]:
        """Recent group history with the message being routed removed.

        The incoming message is recorded before routing so reply lookups can
        find it, which meant the router was handed its own input back as the
        last line of the "recent" conversation — a wasted slot out of four.
        """
        if ctx.message_id is None:
            return self._get_recent_group_messages(ctx)
        return [
            m for m in self._get_recent_group_messages(ctx)
            if m.get("message_id") != ctx.message_id
        ]

    def _group_member_names(self, member_status: list | None, sender_user_id=None) -> list[str]:
        """Roster for the router, sender excluded.

        Each member collapses to their aliases joined by "/" so a message that
        opens with a Persian first name still matches the Latin display name.
        """
        names: list[str] = []
        for member in member_status or []:
            if not isinstance(member, dict):
                continue
            if sender_user_id is not None and str(member.get("user_id") or "") == str(sender_user_id):
                continue
            aliases: list[str] = []
            for key in ("name", "non_latin_name", "latin_name"):
                value = str(member.get(key) or "").strip()
                if value and value not in aliases:
                    aliases.append(value)
            username = str(member.get("username") or "").strip().lstrip("@")
            if username:
                aliases.append(f"@{username}")
            if aliases:
                names.append("/".join(aliases[:4]))
        return names

    def _load_group_history(self, chat_id: int) -> list[dict]:
        """Recent stored messages for a group, memoised briefly.

        Guarded by a short TTL so a quiet club — one that never fills the window —
        doesn't hit the database on every single message.
        """
        now = time.time()
        cached = self._group_history_cache.get(chat_id)
        if cached and now - cached[0] < self._GROUP_HISTORY_REFETCH_SECONDS:
            return cached[1]
        try:
            from repositories.conversation_repo import ConversationRepository
            rows = ConversationRepository().get_recent_group_history(
                chat_id, limit=self.GROUP_HISTORY_WINDOW
            )
        except Exception as e:
            logger.debug("Could not load stored group history for %s: %s", chat_id, e)
            rows = []
        self._group_history_cache[chat_id] = (now, rows)
        return rows

    def _get_group_conversation_state(self, ctx: InputContext) -> str:
        if not ctx.chat_id:
            return "cold"
        now = datetime.now(timezone.utc)
        for item in reversed(list(self._group_chat_history.get(ctx.chat_id, []))):
            if (
                ctx.message_id is not None
                and item.get("message_id") == ctx.message_id
                and not item.get("is_bot")
            ):
                continue
            raw_ts = item.get("created_at_utc")
            try:
                ts = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            age = (now - ts.astimezone(timezone.utc)).total_seconds()
            if age <= _GROUP_ACTIVE_SECONDS:
                return "active"
            if age <= _GROUP_WARM_SECONDS:
                return "warm"
            return "cold"
        return "cold"

    def _get_group_reply_context(self, ctx: InputContext) -> dict:
        message = getattr(ctx.platform_update, "effective_message", None)
        reply_to_message = getattr(message, "reply_to_message", None)
        if not reply_to_message:
            return {}
        reply_id = getattr(reply_to_message, "message_id", None)
        reply_author = getattr(reply_to_message, "from_user", None)
        reply_text = (
            getattr(reply_to_message, "text", None)
            or getattr(reply_to_message, "caption", None)
            or ""
        )
        history_match = None
        if reply_id is not None:
            for item in reversed(list(self._group_chat_history.get(ctx.chat_id, []))):
                if item.get("message_id") == reply_id:
                    history_match = item
                    break
        sender_name = (
            getattr(reply_author, "first_name", None)
            or getattr(reply_author, "username", None)
            or getattr(reply_author, "full_name", None)
            or (history_match or {}).get("sender_name")
            or "Someone"
        )
        return {
            "reply_to_message_id": reply_id,
            "reply_to_sender_name": str(sender_name).strip()[:80] or "Someone",
            "reply_to_text": (reply_text or (history_match or {}).get("text") or "")[:500],
            "reply_to_is_bot": bool(getattr(reply_author, "is_bot", False) or (history_match or {}).get("is_bot")),
        }

    async def _get_bot_self_aliases(self, ctx: InputContext) -> list[str]:
        username, _bot_id = await self._resolve_bot_identity(ctx)
        aliases = {alias.strip().lstrip("@") for alias in _DEFAULT_BOT_SELF_ALIASES if alias.strip()}
        if username:
            aliases.add(username.strip().lstrip("@").lower())
        bot = getattr(ctx.platform_context, "bot", None)
        for value in (
            getattr(bot, "username", None),
            getattr(bot, "first_name", None),
            getattr(bot, "name", None),
        ):
            if value:
                aliases.add(str(value).strip().lstrip("@").lower())
        for value in (os.getenv(_BOT_ALIAS_ENV, "") or "").split(","):
            if value.strip():
                aliases.add(value.strip().lstrip("@").lower())
        return sorted(aliases, key=len, reverse=True)

    @staticmethod
    def _text_has_bot_self_reference(text: str, aliases: list[str]) -> bool:
        haystack = str(text or "")
        for alias in aliases:
            if not alias:
                continue
            pattern = rf"(?i)(^|[\s,.:;!?،؛؟])@?{re.escape(alias)}(?=$|[\s,.:;!?،؛؟])"
            if re.search(pattern, haystack):
                return True
        return False

    @staticmethod
    def _strip_bot_self_references(text: str, aliases: list[str]) -> str:
        cleaned = str(text or "")
        for alias in aliases:
            if not alias:
                continue
            pattern = rf"(?i)(^|[\s,.:;!?،؛؟])@?{re.escape(alias)}(?=$|[\s,.:;!?،؛؟])"
            cleaned = re.sub(pattern, r"\1", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned)
        return cleaned.strip(" \t\r\n,.:;!?،؛؟")

    async def _message_addresses_bot(
        self,
        ctx: InputContext,
        bot_self_aliases: list[str] | None = None,
    ) -> bool:
        message = getattr(ctx.platform_update, "effective_message", None)
        if not message:
            return False

        text_value = (getattr(message, "text", None) or getattr(message, "caption", None) or ctx.raw_text or "")
        entities = list(getattr(message, "entities", None) or getattr(message, "caption_entities", None) or [])
        reply_to_message = getattr(message, "reply_to_message", None)
        bot_self_aliases = bot_self_aliases or await self._get_bot_self_aliases(ctx)

        needs_bot_identity = bool(
            "@" in text_value
            or entities
            or reply_to_message
            or self._text_has_bot_self_reference(text_value, bot_self_aliases)
        )
        if not needs_bot_identity:
            return False

        username, bot_id = await self._resolve_bot_identity(ctx)

        if username and f"@{username}" in text_value.lower():
            return True
        if self._text_has_bot_self_reference(text_value, bot_self_aliases):
            return True

        if reply_to_message:
            reply_author = getattr(reply_to_message, "from_user", None)
            if bot_id and getattr(reply_author, "id", None) == bot_id:
                return True
            reply_id = getattr(reply_to_message, "message_id", None)
            if reply_id is not None:
                for item in reversed(list(self._group_chat_history.get(ctx.chat_id, []))):
                    if item.get("message_id") == reply_id:
                        return bool(item.get("is_bot"))

        for entity in entities:
            entity_type = getattr(entity, "type", None)
            if entity_type == "text_mention":
                mentioned_user = getattr(entity, "user", None)
                if bot_id and getattr(mentioned_user, "id", None) == bot_id:
                    return True
            if entity_type == "mention" and username:
                try:
                    mention_text = entity.extract_from(text_value)
                except Exception:
                    offset = int(getattr(entity, "offset", 0) or 0)
                    length = int(getattr(entity, "length", 0) or 0)
                    mention_text = text_value[offset:offset + length]
                if mention_text.strip().lower() == f"@{username}":
                    return True

        return False

    async def _resolve_bot_identity(self, ctx: InputContext) -> tuple[Optional[str], Optional[int]]:
        bot = getattr(ctx.platform_context, "bot", None)
        if not bot:
            return None, None

        username = (getattr(bot, "username", "") or "").strip().lower() or None
        bot_id = getattr(bot, "id", None)
        if username and bot_id:
            return username, bot_id

        try:
            me = await bot.get_me()
        except Exception as e:
            logger.debug("Could not resolve bot identity for group mention detection: %s", e)
            return username, bot_id

        username = (getattr(me, "username", "") or "").strip().lower()
        bot_id = getattr(me, "id", bot_id)
        return username or None, bot_id

    def _get_group_title(self, ctx: InputContext) -> str:
        chat = getattr(ctx.platform_update, "effective_chat", None)
        return (getattr(chat, "title", "") or "").strip()

    def _link_ready_club_for_group_chat(self, ctx: InputContext) -> Optional[dict]:
        if not ctx.chat_id or not ctx.user_id:
            return None

        group_title = self._get_group_title(ctx)
        if not group_title:
            return None

        now = utc_now_iso()
        with get_db_session() as session:
            ensure_club_telegram_columns(session)
            club_columns = get_club_columns(session)
            if not {"telegram_status", "telegram_chat_id"}.issubset(club_columns):
                return None

            rows = session.execute(
                text("""
                    SELECT club_id
                    FROM clubs
                    WHERE owner_user_id = :owner_user_id
                      AND COALESCE(status, 'active') = 'active'
                      AND telegram_status = 'ready'
                      AND NULLIF(trim(COALESCE(telegram_chat_id, '')), '') IS NULL
                      AND lower(trim(name)) = lower(trim(:group_name))
                    ORDER BY COALESCE(telegram_ready_at_utc, created_at_utc) DESC;
                """),
                {
                    "owner_user_id": str(ctx.user_id),
                    "group_name": group_title,
                },
            ).mappings().fetchall()
            if len(rows) != 1:
                return None

            session.execute(
                text("""
                    UPDATE clubs
                    SET telegram_chat_id = :telegram_chat_id,
                        updated_at_utc = :updated_at
                    WHERE club_id = :club_id
                      AND telegram_status = 'ready'
                      AND NULLIF(trim(COALESCE(telegram_chat_id, '')), '') IS NULL;
                """),
                {
                    "club_id": str(rows[0]["club_id"]),
                    "telegram_chat_id": str(ctx.chat_id),
                    "updated_at": now,
                },
            )

        return self._get_club_for_group_chat(ctx.chat_id)

    def _get_club_for_group_chat(self, chat_id: int) -> Optional[dict]:
        if not chat_id:
            return None
        with get_db_session() as session:
            ensure_club_telegram_columns(session)
            row = session.execute(
                text("""
                    SELECT
                        c.club_id,
                        c.owner_user_id,
                        c.name AS club_name,
                        c.description AS club_description,
                        c.vibe AS club_vibe,
                        c.checkin_what_counts AS club_checkin_what_counts,
                        c.club_goal AS club_goal,
                        c.language AS club_language,
                        p.text AS promise_text,
                        pi.target_value AS target_count_per_week
                    FROM clubs c
                    LEFT JOIN promise_club_shares pcs ON pcs.club_id = c.club_id
                    LEFT JOIN promises p
                        ON p.promise_uuid = pcs.promise_uuid
                       AND p.is_deleted = 0
                    LEFT JOIN promise_instances pi
                        ON pi.promise_uuid = p.promise_uuid
                       AND pi.user_id = p.user_id
                       AND pi.status = 'active'
                    WHERE c.telegram_chat_id = :chat_id
                      AND c.telegram_status IN ('ready', 'connected')
                    ORDER BY COALESCE(c.telegram_ready_at_utc, c.created_at_utc) DESC
                    LIMIT 1;
                """),
                {"chat_id": str(chat_id)},
            ).mappings().fetchone()
        return dict(row) if row else None

    async def _cleanup_orphan_processing_message(self, context) -> None:
        """Delete a leftover processing message that was not consumed by handlers."""
        if not context or not hasattr(context, "user_data") or context.user_data is None:
            return
        msg = context.user_data.pop("_processing_msg", None)
        if not msg:
            return
        try:
            await msg.delete()
        except Exception as e:
            logger.debug("cleanup orphan processing message failed: %s", e)

    async def _route_command(self, ctx: InputContext) -> None:
        """Route command to the corresponding MessageHandlers method."""
        if (ctx.command or "").split("@", 1)[0] == "reserve_add":
            await self._handle_private_reserve_add(ctx)
            return
        if (ctx.command or "").split("@", 1)[0] == "reserve_list":
            await self._handle_private_reserve_list(ctx)
            return
        handler_name = COMMAND_ROUTE_MAP.get(ctx.command)
        if not handler_name:
            logger.warning("Unknown command: %s", ctx.command)
            return
        handler = getattr(self.message_handlers, handler_name, None)
        if not handler:
            logger.warning("Handler not found for command %s: %s", ctx.command, handler_name)
            return
        await handler(ctx.platform_update, ctx.platform_context)

    async def _handle_private_reserve_add(self, ctx: InputContext) -> None:
        """Register a clean bot-only group from a configured admin's private DM."""
        bot = getattr(ctx.platform_context, "bot", None)
        if not bot or self._is_group_chat(ctx) or not is_admin(ctx.user_id):
            return
        if len(ctx.command_args) != 3 or ctx.command_args[2].upper() != "CLEAN":
            message = "Use /reserve_add C0002 -100... CLEAN once you have left the group, checked its history and removed any extra named invite links."
        else:
            try:
                chat_id = int(ctx.command_args[1])
                result = await register_reserve(bot, chat_id, ctx.user_id, ctx.command_args[0])
                message = (
                    f"Reserve {result['label']} is available. Chat ID: {result['chat_id']}. "
                    "No invite link stored. The group's previous primary invite link "
                    "has been revoked; named links made by other admins still need a manual check."
                )
            except (ValueError, telegram_error.TelegramError) as error:
                message = f"Reserve registration rejected: {error}"
            except Exception as error:
                logger.exception("Private reserve registration failed for admin %s", ctx.user_id)
                message = f"Reserve registration failed ({type(error).__name__}). Check migration/status."
        await bot.send_message(ctx.user_id, message)

    async def _handle_private_reserve_list(self, ctx: InputContext) -> None:
        """Show the admin current pool state without returning invite links."""
        bot = getattr(ctx.platform_context, "bot", None)
        if not bot or self._is_group_chat(ctx) or not is_admin(ctx.user_id):
            return
        with get_db_session() as session:
            rows = session.execute(text("""
                SELECT label, chat_id, status, club_id
                FROM telegram_group_reserves ORDER BY label
            """)).mappings().fetchall()
        lines = ["Telegram reserves:"]
        lines.extend(
            f"{row['label']} — {row['status']} — {row['chat_id']}"
            + (f" — club {row['club_id']}" if row['club_id'] else "")
            for row in rows
        )
        if not rows:
            lines.append("None registered yet.")
        await bot.send_message(ctx.user_id, "\n".join(lines))

    async def _route_callback(self, ctx: InputContext) -> None:
        """Delegate callback to CallbackHandlers."""
        if (ctx.callback_data or "").startswith(CLUB_TELEGRAM_CONFIRM_PREFIX):
            await self._handle_club_telegram_confirm_callback(ctx)
            return
        await self.callback_handlers.handle_promise_callback(
            ctx.platform_update, ctx.platform_context
        )

    async def _handle_club_telegram_confirm_callback(self, ctx: InputContext) -> None:
        query = getattr(ctx.platform_update, "callback_query", None)
        if not query:
            return

        if not is_admin(ctx.user_id):
            await query.answer("Only Xaana admins can confirm this.", show_alert=True)
            return

        club_id = (ctx.callback_data or "").replace(CLUB_TELEGRAM_CONFIRM_PREFIX, "", 1).strip()
        if not club_id:
            await query.answer("Missing club id.", show_alert=True)
            return

        confirmed = await self._confirm_pending_club_telegram_link(
            club_id=club_id,
            admin_user_id=ctx.user_id,
            bot_token=os.getenv("BOT_TOKEN", ""),
        )
        if not confirmed:
            await query.answer("Could not confirm. Open Club Setup and link it manually.", show_alert=True)
            return

        await query.answer("Club Telegram group confirmed.")
        text_value = "\n".join([
            "Club Telegram group confirmed.",
            f"Club: {confirmed['club_name']}",
            f"Chat ID: {confirmed['telegram_chat_id']}",
        ])
        try:
            await query.edit_message_text(text=text_value, parse_mode=None)
        except Exception as e:
            logger.debug("Could not edit club Telegram confirmation message: %s", e)

    async def _route_to_agent(self, ctx: InputContext) -> None:
        """Route text to the LLM agent pipeline."""
        await self.message_handlers.handle_message(
            ctx.platform_update, ctx.platform_context
        )

    async def _on_message_edited(self, ctx: InputContext) -> None:
        """Log edited message; update last_seen. No reply."""
        if ctx.user_id:
            await self._log_structured_event(
                event_type="edited_message",
                user_id=ctx.user_id,
                chat_id=ctx.chat_id,
                source_message_id=ctx.message_id,
                content_preview=(ctx.raw_text or "")[:200] if ctx.raw_text else None,
                payload={"raw_text_length": len(ctx.raw_text or "")},
            )

    async def _on_reaction(self, ctx: InputContext) -> None:
        """Log message reaction; update last_seen. No reply (or optional lightweight response later)."""
        if ctx.user_id:
            await self._log_structured_event(
                event_type="message_reaction",
                user_id=ctx.user_id,
                chat_id=ctx.chat_id,
                source_message_id=ctx.metadata.get("message_id"),
                content_preview=None,
                payload=dict(ctx.metadata),
            )

    async def _on_message_pinned(self, ctx: InputContext) -> None:
        """Log pinned message; update last_seen. No reply."""
        if ctx.user_id:
            await self._log_structured_event(
                event_type="pinned_message",
                user_id=ctx.user_id,
                chat_id=ctx.chat_id,
                source_message_id=ctx.message_id,
                content_preview=None,
                payload=dict(ctx.metadata),
            )

    async def _sync_club_member_from_update(self, chat_id: int, user, new_status: str) -> None:
        """Sync a Telegram group member join/leave into club_members."""
        if not chat_id or not user or getattr(user, "is_bot", False):
            return
        club = self._get_club_for_group_chat(chat_id)
        if not club:
            return
        club_id = club["club_id"]
        user_id = getattr(user, "id", None)
        if not user_id:
            return
        repo = ClubsRepository()
        if new_status in ("member", "administrator", "creator"):
            added = repo.add_member(
                club_id,
                user_id,
                first_name=getattr(user, "first_name", None),
                username=getattr(user, "username", None),
            )
            if added:
                logger.info("club_member_sync: added user %s to club %s", user_id, club_id)
        elif new_status in ("left", "kicked", "banned"):
            repo.remove_member(club_id, user_id)
            logger.info("club_member_sync: removed user %s from club %s", user_id, club_id)

    async def _on_chat_member(self, ctx: InputContext) -> None:
        """Handle chat member updates and auto-connect club Telegram links when possible."""
        if ctx.user_id:
            await self._log_structured_event(
                event_type="chat_member",
                user_id=ctx.user_id,
                chat_id=ctx.chat_id,
                source_message_id=None,
                content_preview=None,
                payload=dict(ctx.metadata),
            )

        update = ctx.platform_update

        # Sync non-bot member joins/leaves (CHAT_MEMBER updates)
        chat_member_update = getattr(update, "chat_member", None)
        if chat_member_update:
            new_member = getattr(chat_member_update, "new_chat_member", None)
            new_status = getattr(new_member, "status", None)
            member_user = getattr(new_member, "user", None)
            chat = getattr(chat_member_update, "chat", None)
            chat_id = getattr(chat, "id", None)
            if chat_id and new_status and member_user:
                old_status = getattr(getattr(chat_member_update, "old_chat_member", None), "status", None)
                joined = new_status in ("member", "administrator", "creator") and old_status in (
                    "left", "kicked", "banned", None,
                )
                if joined and not getattr(member_user, "is_bot", False):
                    policy = reserve_join_policy(chat_id, member_user.id)
                    if policy is False:
                        bot = getattr(ctx.platform_context, "bot", None)
                        if bot:
                            try:
                                await bot.ban_chat_member(chat_id, member_user.id)
                                await bot.unban_chat_member(chat_id, member_user.id, only_if_banned=True)
                                logger.warning("Removed unauthorized join from reserve group %s", chat_id)
                            except Exception as error:
                                logger.warning("Could not remove unauthorized reserve join in %s: %s", chat_id, type(error).__name__)
                        return
                await self._sync_club_member_from_update(chat_id, member_user, new_status)
                if new_status in ("left", "kicked", "banned") and not member_user.is_bot:
                    await self._maybe_offer_reserve_registration(ctx.platform_context.bot, chat_id)
                if joined and not getattr(member_user, "is_bot", False):
                    await self._welcome_group_members(ctx, members=[member_user])

        my_chat_member = getattr(update, "my_chat_member", None)
        if not my_chat_member:
            return

        chat = getattr(my_chat_member, "chat", None)
        if not chat or getattr(chat, "type", None) not in ("group", "supergroup"):
            return

        new_member = getattr(my_chat_member, "new_chat_member", None)
        new_status = getattr(new_member, "status", None)
        if new_status != "administrator":
            return

        old_member = getattr(my_chat_member, "old_chat_member", None)
        old_status = getattr(old_member, "status", None)
        if old_status == "administrator":
            return

        bot = getattr(ctx.platform_context, "bot", None)
        if not bot:
            return

        chat_id = getattr(chat, "id", None)
        chat_title = (getattr(chat, "title", "") or "").strip()
        if not chat_id:
            return

        await self._notify_admins_about_group_setup(
            bot=bot,
            message=(
                "Telegram group detected; no invite link was created.\n"
                f"Group: \"{chat_title or chat_id}\"\n"
                f"Chat ID: {chat_id}\n"
                "To make this a reserve: remove any named invite links, check the "
                "group history, then leave the group. Xaana will message you the "
                "exact registration command once you are the last one out."
            ),
        )

    async def _maybe_offer_reserve_registration(self, bot, chat_id) -> None:
        """DM admins the ready-to-send command the moment a group becomes eligible.

        Registration needs a bot-only group, so the useful moment is when the last
        human leaves -- not when the bot is promoted, which is while admins are
        still inside. Echoing the chat ID back means nobody has to hunt for it.
        """
        try:
            chat_id = int(chat_id)
        except (TypeError, ValueError):
            return
        if chat_id >= 0 or reserve_is_known(chat_id) or self._get_club_for_group_chat(chat_id):
            return
        try:
            if await bot.get_chat_member_count(chat_id) != 1:
                return
            me = await bot.get_me()
            if (await bot.get_chat_member(chat_id, me.id)).status != "administrator":
                return
            title = ((await bot.get_chat(chat_id)).title or "").strip()
        except Exception as error:
            logger.debug("Could not assess reserve candidacy for %s: %s", chat_id, type(error).__name__)
            return

        label = title.upper()
        if RESERVE_LABEL_RE.fullmatch(label):
            instruction = f"/reserve_add {label} {chat_id} CLEAN"
        else:
            instruction = (
                "Rename the group to a reserve label such as C0006 first, then send "
                f"/reserve_add <LABEL> {chat_id} CLEAN"
            )
        await self._notify_admins_about_group_setup(
            bot=bot,
            message=(
                f'Group "{title or chat_id}" is now bot-only and Xaana has the rights it needs.'
                + chr(10)
                + "To add it to the reserve pool, send:"
                + chr(10)
                + instruction
                + chr(10)
                + "CLEAN confirms you removed any named invite links and checked the group history."
            ),
        )

    async def _notify_admins_about_group_setup(self, bot, message: str, reply_markup=None) -> None:
        """Send operational club-group setup updates to configured admins."""
        admin_ids = sorted(get_admin_ids())
        if not admin_ids:
            return
        for admin_id in admin_ids:
            try:
                await bot.send_message(chat_id=admin_id, text=message, reply_markup=reply_markup, parse_mode=None)
            except Exception as e:
                logger.debug("Could not notify admin %s about group setup: %s", admin_id, e)

    async def _stage_club_group_candidate(
        self,
        chat_id: int,
        chat_title: str,
        actor_user_id: int,
        invite_link: str,
    ) -> Optional[dict]:
        """Best-effort mapping from group title to one unlinked club, waiting for admin confirmation."""
        normalized_title = (chat_title or "").strip()
        if not normalized_title:
            return None

        now = utc_now_iso()
        with get_db_session() as session:
            ensure_club_telegram_columns(session)
            club_columns = get_club_columns(session)

            required = {"telegram_status", "telegram_invite_link", "telegram_chat_id"}
            if not required.issubset(club_columns):
                return None

            pending_rows = session.execute(
                text("""
                    SELECT club_id, owner_user_id, name, telegram_status
                    FROM clubs
                    WHERE (
                        telegram_status = 'pending_admin_setup'
                        OR (
                            telegram_status = 'ready'
                            AND NULLIF(trim(COALESCE(telegram_chat_id, '')), '') IS NULL
                        )
                    )
                      AND lower(trim(name)) = lower(trim(:group_name))
                    ORDER BY COALESCE(telegram_requested_at_utc, created_at_utc) DESC;
                """),
                {"group_name": normalized_title},
            ).mappings().fetchall()

            # Only propose an unambiguous exact name match. Admin must still confirm.
            if len(pending_rows) != 1:
                return None

            row = pending_rows[0]
            set_parts = [
                "telegram_invite_link = :invite_link",
                "telegram_chat_id = :telegram_chat_id",
                "updated_at_utc = :updated_at",
            ]
            params = {
                "club_id": str(row["club_id"]),
                "invite_link": invite_link,
                "telegram_chat_id": str(chat_id),
                "updated_at": now,
            }

            if "telegram_setup_by_admin_id" in club_columns and actor_user_id:
                set_parts.append("telegram_setup_by_admin_id = :setup_by_admin_id")
                params["setup_by_admin_id"] = str(actor_user_id)

            session.execute(
                text(f"""
                    UPDATE clubs
                    SET {", ".join(set_parts)}
                    WHERE club_id = :club_id;
                """),
                params,
            )

            return {
                "club_id": str(row["club_id"]),
                "club_name": str(row["name"]),
                "telegram_status": str(row["telegram_status"]),
            }

    async def _confirm_pending_club_telegram_link(
        self,
        club_id: str,
        admin_user_id: int,
        bot_token: str,
    ) -> Optional[dict]:
        """Mark a staged Telegram group candidate as ready after admin confirmation."""
        now = utc_now_iso()
        with get_db_session() as session:
            ensure_club_telegram_columns(session)
            row = session.execute(
                text("""
                    SELECT club_id, owner_user_id, name, telegram_invite_link, telegram_chat_id
                    FROM clubs
                    WHERE club_id = :club_id
                    LIMIT 1;
                """),
                {"club_id": club_id},
            ).mappings().fetchone()
            if not row or not row["telegram_invite_link"] or not row["telegram_chat_id"]:
                return None

            session.execute(
                text("""
                    UPDATE clubs
                    SET telegram_status = 'ready',
                        telegram_ready_at_utc = :ready_at,
                        telegram_setup_by_admin_id = :admin_id,
                        updated_at_utc = :updated_at
                    WHERE club_id = :club_id;
                """),
                {
                    "club_id": club_id,
                    "ready_at": now,
                    "admin_id": str(admin_user_id),
                    "updated_at": now,
                },
            )

            result = {
                "club_id": str(row["club_id"]),
                "club_name": str(row["name"]),
                "owner_user_id": int(row["owner_user_id"]),
                "telegram_invite_link": str(row["telegram_invite_link"]),
                "telegram_chat_id": str(row["telegram_chat_id"]),
            }

        if bot_token:
            asyncio.create_task(
                send_club_telegram_ready_notification(
                    bot_token=bot_token,
                    user_id=result["owner_user_id"],
                    club_name=result["club_name"],
                    invite_link=result["telegram_invite_link"],
                    club_id=result["club_id"],
                )
            )
        return result

    async def _log_structured_event(
        self,
        event_type: str,
        user_id: int,
        chat_id: int,
        source_message_id: Optional[int],
        content_preview: Optional[str],
        payload: dict,
    ) -> None:
        """Log a structured event for non-text interactions (edits, reactions, pins, chat_member)."""
        from datetime import datetime
        try:
            settings = await self.plan_keeper.async_get_settings(user_id)
            if hasattr(settings, "last_seen"):
                settings.last_seen = datetime.now()
                await self.plan_keeper.async_save_settings(settings)
        except Exception as e:
            logger.debug("Could not update last_seen for event %s: %s", event_type, e)
        event_content = f"[{event_type}]"
        if content_preview:
            event_content += " " + content_preview[:100]
        try:
            await asyncio.to_thread(
                lambda: self._original_response_service.log_user_message(
                    user_id=user_id,
                    content=event_content,
                    message_id=source_message_id,
                    chat_id=chat_id,
                )
            )
        except Exception as e:
            logger.warning("Could not log structured event %s: %s", event_type, e)

    async def _archive_group_attachment(self, update, context) -> None:
        chat_id = update.effective_chat.id
        try:
            club_id = await asyncio.to_thread(ClubsRepository().get_linked_club_id, chat_id)
            if club_id:
                await archive_club_media(self.root_dir, club_id, update, context.bot)
        except Exception as error:
            logger.warning(
                "Could not archive club media (chat %s, update %s, %s)",
                chat_id, update.update_id, type(error).__name__,
            )

    def _register_handlers(self) -> None:
        """Register all command and message handlers. All inputs land on dispatch()."""
        self.application.add_handler(
            MessageHandler(filters.ChatType.GROUPS & filters.ATTACHMENT, self._archive_group_attachment),
            group=-1,
        )
        # All commands go through central dispatch
        for cmd in COMMAND_ROUTE_MAP:
            self.application.add_handler(CommandHandler(cmd, self.dispatch))

        # Message handlers (text, location, voice, image, poll) -> dispatch
        self.application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.dispatch)
        )
        # Catch-all for commands not in COMMAND_ROUTE_MAP (e.g. /status in group chats)
        self.application.add_handler(
            MessageHandler(filters.COMMAND, self.dispatch)
        )
        self.application.add_handler(MessageHandler(filters.LOCATION, self.dispatch))
        self.application.add_handler(MessageHandler(filters.VOICE, self.dispatch))
        self.application.add_handler(
            MessageHandler(
                filters.PHOTO | (filters.Document.MimeType("image/")),
                self.dispatch,
            )
        )
        self.application.add_handler(
            MessageHandler(
                filters.Document.MimeType("application/pdf"),
                self.dispatch,
            )
        )
        self.application.add_handler(MessageHandler(filters.POLL, self.dispatch))

        # Edited messages -> dispatch
        self.application.add_handler(
            MessageHandler(filters.UpdateType.EDITED_MESSAGE, self.dispatch)
        )
        # Pinned message (service message) -> dispatch
        self.application.add_handler(
            MessageHandler(filters.StatusUpdate.PINNED_MESSAGE, self.dispatch)
        )
        self.application.add_handler(
            MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, self.dispatch)
        )
        self.application.add_handler(
            MessageHandler(filters.StatusUpdate.LEFT_CHAT_MEMBER, self.dispatch)
        )

        # Callback query handler -> dispatch
        self.application.add_handler(CallbackQueryHandler(self.dispatch))
        self.application.add_handler(ChatJoinRequestHandler(self._on_chat_join_request_update))

        # Poll answers (when users vote) -> dispatch
        from telegram.ext import PollAnswerHandler
        self.application.add_handler(PollAnswerHandler(self.dispatch))

        # Message reactions -> dispatch
        from telegram.ext import MessageReactionHandler
        self.application.add_handler(MessageReactionHandler(self.dispatch))

        # Chat member updates -> dispatch
        from telegram.ext import ChatMemberHandler
        self.application.add_handler(ChatMemberHandler(self.dispatch, ChatMemberHandler.MY_CHAT_MEMBER))
        self.application.add_handler(ChatMemberHandler(self.dispatch, ChatMemberHandler.CHAT_MEMBER))

        # “Todo list” style texts (checkboxes / markdown lists)
        # Option A: keep your general TEXT handler and route inside it
        # # Option B: add a thin filter for todo-like lines:
        # from telegram.ext import MessageFilter
        # class TodoFilter(MessageFilter):
        #     def filter(self, message) -> bool:
        #         t = (message.text or "").strip()
        #         if not t: return False
        #         # Common todo patterns: Markdown checkboxes or checkbox emojis
        #         return any(p in t for p in ("- [ ]", "- [x]", "☐", "✅", "☑️"))
        # todo_filter = TodoFilter()
        # self.application.add_handler(MessageHandler(todo_filter & ~filters.COMMAND, self.message_handlers.on_todo_text))

    def get_user_timezone(self, user_id: int) -> str:
        """Get user timezone using the settings repository."""
        return BotUtils.get_user_timezone(self.plan_keeper, user_id)

    def set_user_timezone(self, user_id: int, tzname: str) -> None:
        """Set user timezone using the settings repository."""
        BotUtils.set_user_timezone(self.plan_keeper, user_id, tzname)

    def bootstrap_schedule_existing_users(self) -> None:
        """
        On bot startup, (re)schedule reminder jobs for all existing users.
        
        Source of truth is PostgreSQL (users table). The prior filesystem scan was legacy
        (older SQLite/YAML versions created per-user directories). With PostgreSQL, many
        users may not have a directory, so scanning root_dir would miss them and reminders
        would not be scheduled.
        """
        job_scheduler = self.platform_adapter.job_scheduler
        
        # Fetch user ids from Postgres (user_id stored as TEXT)
        user_ids: list[int] = []
        try:
            from sqlalchemy import text
            from db.postgres_db import get_db_session

            with get_db_session() as session:
                rows = session.execute(
                    text("SELECT user_id FROM users WHERE timezone IS DISTINCT FROM 'DISABLED';")
                ).fetchall()

            for r in rows:
                try:
                    user_ids.append(int(r[0]))
                except Exception:
                    continue

            logger.info(f"bootstrap_schedule_existing_users: found {len(user_ids)} users in DB")
        except Exception as e:
            logger.exception(f"bootstrap_schedule_existing_users: failed to fetch users from DB: {e}")
            return

        # Schedule per-user jobs. If one user fails, continue.
        scheduled_count = 0
        is_quiet_mode = _is_staging_or_test_mode()
        if is_quiet_mode:
            logger.info(
                "bootstrap_schedule_existing_users: quiet mode enabled (staging/test); per-user scheduler logs suppressed"
            )
        for user_id in user_ids:
            try:
                tzname = self.get_user_timezone(user_id) or "UTC"
                logger.debug(f"bootstrap: scheduling reminders for user {user_id} (tz: {tzname})")

                if self.message_handlers:
                    # Morning reminders
                    job_scheduler.schedule_daily(
                        user_id=user_id,
                        tz=tzname,
                        callback=self.message_handlers.scheduled_morning_reminders_for_one,
                        hh=8,
                        mm=30,
                        name_prefix="morning",
                    )

                    # Noon cleanup
                    job_scheduler.schedule_daily(
                        user_id=user_id,
                        tz=tzname,
                        callback=self.message_handlers.scheduled_noon_cleanup_for_one,
                        hh=12,
                        mm=0,
                        name_prefix="noon_cleanup",
                    )

                    # Nightly reminders
                    job_scheduler.schedule_daily(
                        user_id=user_id,
                        tz=tzname,
                        callback=self.message_handlers.scheduled_nightly_reminders_for_one,
                        hh=22,
                        mm=59,
                        name_prefix="nightly",
                    )
                    scheduled_count += 1
                    if is_quiet_mode:
                        if scheduled_count % 100 == 0:
                            logger.info(
                                "bootstrap_schedule_existing_users: progress %s/%s users scheduled",
                                scheduled_count,
                                len(user_ids),
                            )
                    else:
                        logger.info(f"bootstrap: scheduled all reminders for user {user_id} (tz: {tzname})")
            except Exception as e:
                logger.exception(f"bootstrap_schedule_existing_users: failed scheduling for user {user_id}: {e}")
                continue
        
        logger.info(f"bootstrap_schedule_existing_users: successfully scheduled reminders for {scheduled_count}/{len(user_ids)} users")

        # Repeating tick every 15 min — sends reminders to clubs whose
        # configured reminder_time falls within the current window.
        try:
            job_scheduler.schedule_repeating(
                name="club_reminder_tick",
                callback=self._send_due_club_reminders,
                seconds=900,
            )
            logger.info("bootstrap_schedule_existing_users: scheduled club_reminder_tick every 15 min")
        except Exception as exc:
            logger.exception("bootstrap_schedule_existing_users: failed to schedule club_reminder_tick: %s", exc)

        # Repeating tick every 15 min — sends the rendered leaderboard image to
        # clubs whose configured leaderboard_time falls within the current
        # window (opt-in only; skipped when unset).
        try:
            job_scheduler.schedule_repeating(
                name="club_leaderboard_tick",
                callback=self._send_due_club_leaderboards,
                seconds=900,
            )
            logger.info("bootstrap_schedule_existing_users: scheduled club_leaderboard_tick every 15 min")
        except Exception as exc:
            logger.exception("bootstrap_schedule_existing_users: failed to schedule club_leaderboard_tick: %s", exc)

        # Repeating tick every 5 min — dispatches due promise reminders.
        try:
            job_scheduler.schedule_repeating(
                name="promise_reminder_tick",
                callback=self._dispatch_promise_reminders,
                seconds=300,
            )
            logger.info("bootstrap_schedule_existing_users: scheduled promise_reminder_tick every 5 min")
        except Exception as exc:
            logger.exception("bootstrap_schedule_existing_users: failed to schedule promise_reminder_tick: %s", exc)

        try:
            job_scheduler.schedule_repeating(
                name="plan_session_reminder_tick",
                callback=self._dispatch_plan_session_reminders,
                seconds=60,
            )
            logger.info("bootstrap_schedule_existing_users: scheduled plan_session_reminder_tick every 60 sec")
        except Exception as exc:
            logger.exception("bootstrap_schedule_existing_users: failed to schedule plan_session_reminder_tick: %s", exc)

    def run(self) -> None:
        """
        Start the bot. For Telegram this runs polling; for other platforms, their event loop.
        """
        try:
            if hasattr(self.platform_adapter, "application"):
                # Request update types needed for dispatch (messages, edits, reactions, pins, chat_member)
                allowed = [
                    "message", "edited_message", "channel_post", "edited_channel_post",
                    "callback_query", "poll", "poll_answer",
                    "my_chat_member", "chat_member", "chat_join_request",
                    "message_reaction", "message_reaction_count",
                ]
                logger.info("run_polling with allowed_updates: %s", allowed)
                self.application.run_polling(allowed_updates=allowed)
            else:
                asyncio.run(self.platform_adapter.start())
        except BaseException as e:
            logger.exception("Bot run loop failed: %s", e)
            raise

    async def _send_due_club_reminders(self, context) -> None:
        """Scheduled callback (every 15 min): send reminders to clubs whose time is now due."""
        from services.club_reminder_service import ClubReminderService
        bot = getattr(context, "bot", None)
        if bot is None:
            logger.warning("[ClubReminder] No bot instance in context — skipping tick")
            return
        try:
            service = ClubReminderService()
            await service.send_due_club_reminders(bot, context.bot_data)
        except Exception as exc:
            logger.exception("[ClubReminder] Tick failed: %s", exc)

    async def _send_due_club_leaderboards(self, context) -> None:
        """Scheduled callback (every 15 min): send leaderboard images to clubs whose time is now due."""
        from services.club_reminder_service import ClubReminderService
        bot = getattr(context, "bot", None)
        if bot is None:
            logger.warning("[ClubLeaderboard] No bot instance in context — skipping tick")
            return
        try:
            service = ClubReminderService()
            await service.send_due_club_leaderboards(bot, context.bot_data, self.miniapp_url)
        except Exception as exc:
            logger.exception("[ClubLeaderboard] Tick failed: %s", exc)

    async def _dispatch_promise_reminders(self, context) -> None:
        """Scheduled callback (every 5 min): send due promise reminders to users."""
        from services.reminder_dispatch import ReminderDispatchService
        from sqlalchemy import text
        from db.postgres_db import get_db_session
        bot = getattr(context, "bot", None)
        if bot is None:
            return

        due: list[tuple[int, str, dict]] = []

        def collect(user_id: int, promise_uuid: str, reminder: dict) -> None:
            due.append((user_id, promise_uuid, reminder))

        try:
            ReminderDispatchService().dispatch_due_reminders(callback=collect)
        except Exception as exc:
            logger.exception("[PromiseReminder] dispatch_due_reminders failed: %s", exc)
            return

        for user_id, promise_uuid, _reminder in due:
            try:
                with get_db_session() as session:
                    row = session.execute(
                        text("SELECT text FROM promises WHERE promise_uuid = :uuid AND is_deleted = 0 LIMIT 1;"),
                        {"uuid": promise_uuid},
                    ).fetchone()
                promise_text = row[0] if row else None
                msg = f"⏰ Time to work on: {promise_text}" if promise_text else "⏰ Reminder: time to keep your promise!"
                await bot.send_message(chat_id=user_id, text=msg)
            except Exception as exc:
                logger.warning("[PromiseReminder] Failed to send to user %s: %s", user_id, exc)

    async def _dispatch_plan_session_reminders(self, context) -> None:
        """Scheduled callback (every 60 sec): send due planned-session reminders."""
        bot_token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
        if not bot_token:
            logger.warning("[PlanSessionReminder] No bot token configured; skipping tick")
            return
        try:
            from services.plan_session_reminder_service import PlanSessionReminderService

            sent = await PlanSessionReminderService().dispatch_due_reminders(bot_token=bot_token)
            if sent:
                logger.info("[PlanSessionReminder] Sent %d planned-session reminder(s)", sent)
        except Exception as exc:
            logger.exception("[PlanSessionReminder] Tick failed: %s", exc)


def main():
    """Main entry point for the bot."""
    from dotenv import load_dotenv
    load_dotenv()

    ROOT_DIR = os.getenv("ROOT_DIR")
    if not ROOT_DIR:
        logger.error("ROOT_DIR environment variable is not set")
        raise ValueError("ROOT_DIR environment variable is required")
    
    # In Docker, ROOT_DIR should already be an absolute path
    # For local development, resolve it
    if not os.path.isabs(ROOT_DIR):
        try:
            ROOT_DIR = os.path.abspath(subprocess.check_output(f'echo {ROOT_DIR}', shell=True).decode().strip())
        except Exception:
            ROOT_DIR = os.path.abspath(ROOT_DIR)
    
    BOT_TOKEN = os.getenv("BOT_TOKEN")
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN environment variable is not set")
        raise ValueError("BOT_TOKEN environment variable is required")
    configure_admin_error_notifications(bot_token=BOT_TOKEN)

    MINIAPP_URL = os.getenv("MINIAPP_URL", "https://xaana.club")

    # Optional Sentry initialization (if DSN is provided). Web app has its own Sentry if needed.
    SENTRY_DSN = os.getenv("SENTRY_DSN")
    if SENTRY_DSN:
        try:
            import sentry_sdk  # pylint: disable=import-error
            from sentry_sdk.integrations.logging import LoggingIntegration  # pylint: disable=import-error
            import logging as std_logging
            sentry_logging = LoggingIntegration(
                level=std_logging.INFO,  # capture >= INFO as breadcrumbs
                event_level=std_logging.ERROR  # send >= ERROR as full Sentry events
            )
            sentry_sdk.init(
                dsn=SENTRY_DSN,
                send_default_pii=True,
                integrations=[sentry_logging],
                traces_sample_rate=1.0,
            )
            logger.info("Sentry initialized successfully")
        except Exception as e:
            logger.warning(f"Failed to initialize Sentry (optional): {str(e)}")

    # Configure httpx logger to reduce noise
    import logging as std_logging
    httpx_logger = std_logging.getLogger("httpx")
    httpx_logger.setLevel(std_logging.WARNING)
    
    # Configure apscheduler logger to reduce noise
    apscheduler_logger = std_logging.getLogger("apscheduler.scheduler")
    apscheduler_logger.setLevel(std_logging.WARNING)

    logger.info(f"Starting Xaana AI bot with ROOT_DIR={ROOT_DIR}")

    # Create Telegram platform adapter
    request = HTTPXRequest(connect_timeout=10, read_timeout=20)
    application = Application.builder().token(BOT_TOKEN).request(request).concurrent_updates(True).build()

    async def error_handler(update, context):
        err = context.error
        if isinstance(err, telegram_error.NetworkError):
            logger.warning("Telegram network error (will retry): %s", err)
            return
        if isinstance(err, SQLOperationalError):
            logger.warning("Database connection error (check Cloud SQL / authorized networks): %s", err)
            return
        logger.exception("Update %s caused error %s", update, err)

    application.add_error_handler(error_handler)

    # Create plan_keeper first to get settings_repo
    plan_keeper = PlannerAPIAdapter(ROOT_DIR)
    
    # Initialize response service with settings_repo
    response_service = ResponseService(
        settings_repo=plan_keeper.settings_repo
    )
    
    # Create platform adapter
    platform_adapter = TelegramPlatformAdapter(application, response_service)
    
    # Create and run bot
    bot = PlannerBot(platform_adapter, ROOT_DIR, MINIAPP_URL)
    
    try:
        # Bootstrap can take a while for large user bases; run it in the background so
        # polling starts immediately. Set BOOTSTRAP_SCHEDULER_SYNC=1 to keep old behavior.
        if os.getenv("BOOTSTRAP_SCHEDULER_SYNC", "0") == "1":
            bot.bootstrap_schedule_existing_users()
        else:
            def _bootstrap_wrapper() -> None:
                try:
                    bot.bootstrap_schedule_existing_users()
                except Exception as exc:
                    logger.exception("bootstrap background thread failed: %s", exc)

            bootstrap_thread = threading.Thread(
                target=_bootstrap_wrapper,
                name="bootstrap-scheduler",
                daemon=True,
            )
            bootstrap_thread.start()
            logger.info("bootstrap_schedule_existing_users: started background bootstrap thread")

        bot.run()
    except BaseException as e:
        logger.exception("Planner bot failed: %s", e)
        raise

    logger.info("Planner bot stopped normally")


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise  # allow sys.exit() to pass through
    except KeyboardInterrupt:
        logger.info("Planner bot interrupted by user")
        sys.exit(0)
    except BaseException as e:
        logger.exception("Unhandled exception in planner bot: %s", e)
        sys.exit(1)
