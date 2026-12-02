from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from handlers.message_handlers import MessageHandlers
from services.club_reminder_service import ClubReminderService
from services.reminders import days_since_activity, is_checkin_day


def test_checkin_days_get_farther_apart_and_use_the_local_calendar():
    assert [day for day in range(31) if is_checkin_day(day)] == [0, 1, 2, 4, 6, 9, 12, 16, 23, 30]
    activity = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)
    now = datetime(2026, 12, 2, 8, tzinfo=timezone.utc)
    assert days_since_activity(now, activity, "Europe/Paris") == 0
    assert days_since_activity(now, activity, "DEFAULT") == 1


@pytest.mark.parametrize(
    ("days", "morning", "nightly"),
    [(None, False, False), (0, True, True), (2, True, True), (3, False, False),
     (4, False, True), (15, False, False), (16, False, True)],
)
async def test_scheduled_personal_reminders_gate_automatic_sends(days, morning, nightly):
    last_activity = None if days is None else datetime.now(timezone.utc) - timedelta(days=days)
    handler = MessageHandlers.__new__(MessageHandlers)
    handler.plan_keeper = SimpleNamespace(
        settings_repo=SimpleNamespace(get_reminder_activity=Mock(return_value=("UTC", last_activity))),
    )
    handler.send_morning_reminders = AsyncMock()
    handler.send_nightly_reminders = AsyncMock()
    context = SimpleNamespace(job=SimpleNamespace(data={"user_id": 7}))

    await handler.scheduled_morning_reminders_for_one(context)
    await handler.scheduled_nightly_reminders_for_one(context)
    assert handler.send_morning_reminders.await_count == int(morning)
    assert handler.send_nightly_reminders.await_count == int(nightly)


async def test_group_backoff_resets_with_activity_and_skips_a_completed_checkin():
    service = ClubReminderService()
    now = datetime(2026, 12, 2, 19, 3, tzinfo=timezone.utc)
    service.clubs_repo = SimpleNamespace(
        get_active_clubs_with_telegram=lambda: [
            {"club_id": "club", "name": "French", "telegram_chat_id": "-99",
             "timezone": "Europe/Paris", "reminder_time": "20:00"},
        ],
        get_latest_reminder_activity=Mock(return_value=now - timedelta(days=3)),
        get_club_members_promises=lambda _: [{"user_id": 7, "promise_text": "Read", "promise_uuid": "promise"}],
    )
    service.actions_repo = SimpleNamespace(get_today_checkins=Mock(return_value=set()), get_checkin_streak=Mock(return_value=0))
    bot = SimpleNamespace(send_message=AsyncMock(), pin_chat_message=AsyncMock())
    state = {}
    await service.send_due_club_reminders(bot, state, now)
    bot.send_message.assert_not_awaited()

    service.clubs_repo.get_latest_reminder_activity.return_value = now
    service.actions_repo.get_today_checkins.return_value = {"7"}
    await service.send_due_club_reminders(bot, state, now)
    bot.send_message.assert_not_awaited()

    service.actions_repo.get_today_checkins.return_value = set()
    await service.send_due_club_reminders(bot, state, now)
    await service.send_due_club_reminders(bot, state, now)
    bot.send_message.assert_awaited_once()
