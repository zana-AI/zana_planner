"""Run against PostgreSQL using an isolated schema that is rolled back."""

from contextlib import nullcontext
from datetime import date, datetime, timezone
from importlib import import_module
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from db.postgres_db import get_db_session
from repositories.mentor_plans_repo import MentorPlansRepository
from repositories.plan_sessions_repo import PlanSessionsRepository
from repositories.study_exam_events_repo import StudyExamEventsRepository
from webapp.dependencies import get_current_user
from webapp.routers import mentor_plans, study_exam_events

try:
    import pytest
    pytestmark = pytest.mark.requires_postgres
except ImportError:
    pass


class StudyExamEventsTest(TestCase):
    def setUp(self):
        outer = get_db_session()
        db = outer.__enter__()
        self.addCleanup(outer.__exit__, None, None, None)
        connection = db.connection()
        self.addCleanup(db.rollback)
        schema = f"test_study_exam_{uuid4().hex}"
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
        for ddl in (
            "CREATE TABLE users (user_id text PRIMARY KEY, first_name text, last_name text)",
            "CREATE TABLE promises (promise_uuid text PRIMARY KEY, user_id text, is_deleted int, current_id text, text text)",
            "CREATE TABLE actions (action_uuid text PRIMARY KEY, user_id text, promise_uuid text, action_type text, time_spent_hours float, at_utc text)",
            "CREATE TABLE plan_sessions (id int PRIMARY KEY, user_id text, title text, planned_start timestamptz, planned_duration_min int, status text, notes text, promise_uuid text, content_id text, actual_duration_min int, completed_at_utc text, created_at text)",
            "CREATE TABLE checklist_items (id int PRIMARY KEY, session_id int, text text, done int, position int)",
        ):
            connection.exec_driver_sql(ddl)
        with Operations.context(MigrationContext.configure(connection)):
            import_module("db.alembic.versions.049_mentor_plan_access").upgrade()
            import_module("db.alembic.versions.050_study_exam_events").upgrade()
        fixture = Session(bind=connection)
        self.addCleanup(fixture.close)
        self.fixture = fixture
        for module in ("repositories.mentor_plans_repo", "repositories.study_exam_events_repo", "repositories.plan_sessions_repo"):
            stub = patch(f"{module}.get_db_session", lambda: nullcontext(fixture))
            stub.start()
            self.addCleanup(stub.stop)
        fixture.execute(text("INSERT INTO users VALUES ('1', 'Learner', NULL), ('2', 'Mentor', NULL), ('3', 'Other', NULL)"))
        fixture.execute(text("INSERT INTO promises VALUES ('book-1', '1', 0, 'P01', 'Study_book')"))
        fixture.execute(text("INSERT INTO actions VALUES ('action-1', '1', 'book-1', 'log_time', 1.5, '2026-12-10T18:00:00Z')"))
        fixture.execute(text("INSERT INTO plan_sessions (id, user_id, title, status) VALUES (10, '1', 'Test practice', 'planned')"))

        self.exams = StudyExamEventsRepository()
        self.plans = MentorPlansRepository()
        event = dict(
            event_key="national-exam", title="کنکور", exam_date=date(2028, 7, 7),
            status="tentative", countdown_at=datetime(2028, 7, 7, 4, 30, tzinfo=timezone.utc), time_zone="Asia/Tehran",
        )
        self.exams.save_events("1", [event, {
            **event, "event_key": "personal-exam", "title": "Private exam", "exam_date": date(2027, 1, 1),
            "status": "attended", "countdown_at": None, "time_zone": None,
        }])
        self.exams.save_events("3", [{**event, "event_key": "someone-elses-exam"}])

        self.plans.grant("1", "2", "Study plan", "Asia/Tehran", ["book-1"], [10])
        self.app = FastAPI()
        self.app.include_router(mentor_plans.router)
        self.app.include_router(study_exam_events.router)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def test_owner_gets_their_own_calendar_in_date_order(self):
        self.assertEqual(self.client.get("/api/study-exams").status_code, 401)
        self.app.dependency_overrides[get_current_user] = lambda: 1
        response = self.client.get("/api/study-exams")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual([event["event_key"] for event in response.json()], ["personal-exam", "national-exam"])
        self.assertEqual(response.json()[1]["countdown_at"], "2028-07-07T04:30:00+00:00")

    def test_checklists_are_scoped_and_only_untimed_followups_auto_complete(self):
        self.fixture.execute(text("""
            INSERT INTO plan_sessions (id, user_id, title, promise_uuid, status)
            VALUES (11, '1', 'Timed study', 'book-1', 'planned')
        """))
        self.fixture.execute(text("""
            INSERT INTO checklist_items VALUES
            (100,10,'Call',0,0), (101,10,'Confirm',0,1), (102,11,'Private exercise',0,0)
        """))
        repo = PlanSessionsRepository()
        self.assertIsNone(repo.toggle_checklist_item(100, 10, 2, True))
        self.assertIsNone(repo.toggle_checklist_item(102, 10, 1, True))
        self.assertEqual(repo.toggle_checklist_item(101, 10, 1, True)['status'], 'planned')
        plan = self.plans.get_plan('1', '2')
        self.assertEqual(len(plan['sessions']), 1)
        self.assertEqual([(i['text'], i['done']) for i in plan['sessions'][0]['checklist']],
                         [('Call', False), ('Confirm', True)])
        self.assertEqual(repo.toggle_checklist_item(100, 10, 1, True)['status'], 'done')
        self.assertEqual(repo.toggle_checklist_item(100, 10, 1, False)['status'], 'planned')
        self.assertEqual(repo.toggle_checklist_item(102, 11, 1, True)['status'], 'planned')
        self.assertEqual(self.fixture.execute(text("SELECT count(*) FROM actions")).scalar_one(), 1)

    def test_sharing_keeps_existing_plan_scope_and_requires_ownership(self):
        self.app.dependency_overrides[get_current_user] = lambda: 2
        route = "/api/mentor/plans/1"
        self.assertEqual(self.client.get(route).json()["exam_events"], [])
        self.assertEqual(self.client.get("/api/study-exams").json(), [])
        with self.assertRaises(ValueError):
            self.plans.share_exam_events("1", "2", ["someone-elses-exam"])
        self.plans.share_exam_events("1", "2", ["national-exam", "national-exam"])
        self.plans.grant("1", "2", "Study plan", "Asia/Tehran", ["book-1"], [10])
        plan = self.client.get(route).json()
        self.assertEqual([exam["event_key"] for exam in plan["exam_events"]], ["national-exam"])
        self.assertEqual(plan["books"][0]["hours"], 1.5)
        self.assertEqual(plan["sessions"][0]["id"], 10)
        self.assertEqual(self.client.get("/api/mentor/plans/3").status_code, 404)
        self.assertEqual(self.client.put(route, json={}).status_code, 405)

        self.app.dependency_overrides[get_current_user] = lambda: 1
        self.assertEqual(self.client.delete("/api/mentor/access/2").status_code, 204)
        self.app.dependency_overrides[get_current_user] = lambda: 2
        self.assertEqual(self.client.get(route).status_code, 404)
