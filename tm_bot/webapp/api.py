"""
FastAPI web application for Telegram Mini App.
Provides API endpoints for the React frontend.
"""

import os
from typing import Optional
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from repositories.auth_session_repo import AuthSessionRepository
from utils.logger import get_logger

# Import all routers
from .routers import health, auth, users, promises, templates, distractions, admin, community, focus_timer, youtube_watch, content, plan_sessions, challenges, oauth_consent, flashcards, public_clubs, explore, caption_relay, google_calendar
from .routers import mentor_plans, study_exam_events

logger = get_logger(__name__)


def create_webapp_api(
    root_dir: str,
    bot_token: str,
    static_dir: Optional[str] = None
) -> FastAPI:
    """
    Create and configure the FastAPI application for the web app.
    
    Args:
        root_dir: Root directory for user data
        bot_token: Telegram bot token for auth validation
        static_dir: Optional path to static files directory (React build)
    
    Returns:
        Configured FastAPI application
    """
    app = FastAPI(
        title="Xaana Web App",
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json"
    )
    
    # CORS middleware for development and production
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",  # Vite dev server
            "http://localhost:3000",
            "https://web.telegram.org",
            "https://*.telegram.org",
            "https://xaana.club",
            "https://www.xaana.club",
            "http://xaana.club",  # Allow HTTP during initial setup
            "http://www.xaana.club",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # Store config in app state
    app.state.root_dir = root_dir
    app.state.bot_token = bot_token
    
    # Initialize auth session repository
    auth_session_repo = AuthSessionRepository()
    app.state.auth_session_repo = auth_session_repo
    
    # Initialize bot_username (will be set in startup)
    app.state.bot_username = ""
    
    # Initialize delayed message service
    from platforms.fastapi.scheduler import FastAPIJobScheduler
    from services.delayed_message_service import DelayedMessageService
    from services.learning_pipeline.worker import LearningPipelineWorker
    scheduler = FastAPIJobScheduler()
    delayed_message_service = DelayedMessageService(scheduler)
    app.state.delayed_message_service = delayed_message_service
    app.state.learning_pipeline_worker = LearningPipelineWorker()

    # Daily challenge quiz reminder sweeper (gated by WEBAPP_CHALLENGE_REMINDER_SWEEPER).
    from services.challenge_reminder_service import ChallengeReminderService
    app.state.challenge_reminder_service = ChallengeReminderService(bot_token)

    # Include all routers
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(promises.router)
    app.include_router(templates.router)
    app.include_router(distractions.router)
    app.include_router(admin.router)
    app.include_router(community.router)
    app.include_router(focus_timer.router)
    app.include_router(youtube_watch.router)
    app.include_router(content.router)
    app.include_router(plan_sessions.router)
    app.include_router(mentor_plans.router)
    app.include_router(study_exam_events.router)
    app.include_router(google_calendar.router)
    app.include_router(challenges.router)
    app.include_router(oauth_consent.router)
    app.include_router(flashcards.router)
    app.include_router(public_clubs.router)
    app.include_router(explore.router)
    app.include_router(caption_relay.router)

    # Startup event to log registered routes and fetch bot username
    @app.on_event("startup")
    async def startup_event():
        logger.info(f"[VERSION_CHECK] v2.0 - App startup, registered routes:")
        for route in app.routes:
            if hasattr(route, 'path'):
                methods = getattr(route, 'methods', set())
                logger.info(f"[VERSION_CHECK] v2.0 - Route: {route.path} {methods}")
        
        # Get bot username from env or fetch from API
        username = os.getenv("TELEGRAM_BOT_USERNAME")
        if username:
            logger.info(f"Using bot username from env: {username}")
            app.state.bot_username = username
        else:
            # Fetch from Telegram API
            try:
                import httpx
                async with httpx.AsyncClient() as client:
                    response = await client.get(
                        f"https://api.telegram.org/bot{bot_token}/getMe",
                        timeout=10.0
                    )
                    if response.status_code == 200:
                        data = response.json()
                        if data.get("ok"):
                            username = data["result"].get("username")
                            if username:
                                logger.info(f"Fetched bot username from API: {username}")
                                app.state.bot_username = username
                            else:
                                logger.warning("Bot username not found in API response")
                    else:
                        logger.warning(f"Failed to fetch bot username: HTTP {response.status_code}")
            except Exception as e:
                logger.warning(f"Failed to fetch bot username from API: {e}")
            
            if not app.state.bot_username:
                logger.warning("Bot username not found in env or API, Login Widget may not work")
        
        # Start background task for session cleanup
        import asyncio
        from services.caption_dispatcher import run as run_caption_dispatcher
        app.state.caption_dispatcher = asyncio.create_task(run_caption_dispatcher())
        async def cleanup_task():
            while True:
                await asyncio.sleep(3600)  # Run every hour
                auth_session_repo.cleanup_expired()
        
        asyncio.create_task(cleanup_task())
        logger.info("Started auth session cleanup task")

        # Start background task for due broadcast dispatch.
        async def broadcast_dispatcher():
            from repositories.broadcasts_repo import BroadcastsRepository
            from services.broadcast_service import execute_broadcast_from_db

            poll_interval_seconds = 15
            max_batch_size = 25

            while True:
                try:
                    broadcasts_repo = BroadcastsRepository()
                    due_broadcasts = broadcasts_repo.list_due_broadcasts(
                        now_utc=datetime.now(timezone.utc),
                        limit=max_batch_size,
                    )

                    if due_broadcasts:
                        logger.info(
                            "Broadcast dispatcher found %d due pending broadcast(s)",
                            len(due_broadcasts),
                        )

                    for broadcast in due_broadcasts:
                        try:
                            await execute_broadcast_from_db(
                                response_service=None,
                                broadcast_id=broadcast.broadcast_id,
                                default_bot_token=app.state.bot_token,
                            )
                        except Exception as e:
                            logger.error(
                                "Failed to execute due broadcast %s: %s",
                                broadcast.broadcast_id,
                                e,
                                exc_info=True,
                            )
                except Exception as e:
                    logger.error("Error in broadcast dispatcher loop: %s", e, exc_info=True)

                await asyncio.sleep(poll_interval_seconds)

        asyncio.create_task(broadcast_dispatcher())
        logger.info("Started broadcast dispatcher sweeper (checks every 15 seconds)")
        
        # Start background task for focus timer completion notifications
        async def focus_timer_sweeper():
            """Periodically check for overdue focus sessions and send Telegram notifications."""
            from repositories.sessions_repo import SessionsRepository
            from webapp.notifications import send_focus_finished_notification
            import os
            
            while True:
                try:
                    await asyncio.sleep(30)  # Check every 30 seconds
                    
                    sessions_repo = SessionsRepository()
                    overdue_sessions = sessions_repo.list_overdue_sessions_needing_notification()
                    
                    if overdue_sessions:
                        logger.info(f"Found {len(overdue_sessions)} overdue focus session(s) needing notification")
                    else:
                        # Log occasionally to confirm sweeper is running (every 5 minutes)
                        import time
                        if int(time.time()) % 300 < 30:  # Log roughly every 5 minutes
                            logger.debug("Focus timer sweeper running - no overdue sessions found")
                    
                    for session in overdue_sessions:
                        try:
                            logger.info(f"Processing overdue session {session.session_id} for user {session.user_id}, "
                                      f"expected_end: {session.expected_end_utc}, "
                                      f"planned_duration: {session.planned_duration_minutes} minutes")
                            
                            # Get promise text
                            from repositories.promises_repo import PromisesRepository
                            promises_repo = PromisesRepository()
                            promise = promises_repo.get_promise(int(session.user_id), session.promise_id)
                            promise_text = promise.text if promise else f"Promise #{session.promise_id}"
                            
                            # Calculate proposed hours
                            proposed_hours = (session.planned_duration_minutes or 25) / 60.0
                            
                            # Send notification
                            miniapp_url = os.getenv("MINIAPP_URL", "https://xaana.club")
                            logger.info(f"Sending focus completion notification to user {session.user_id} for session {session.session_id}")
                            await send_focus_finished_notification(
                                bot_token=bot_token,
                                user_id=int(session.user_id),
                                session_id=session.session_id,
                                promise_text=promise_text,
                                proposed_hours=proposed_hours,
                                miniapp_url=miniapp_url,
                            )
                            sessions_repo.mark_session_notified(session.session_id)
                            
                            logger.info(f"✓ Successfully sent focus completion notification for session {session.session_id} to user {session.user_id}")
                        except Exception as e:
                            logger.error(f"❌ FAILED to send focus notification for session {session.session_id} to user {session.user_id}: {e}", exc_info=True)
                            if "button_data_invalid" in str(e).lower():
                                logger.warning(
                                    "Marking session %s as notified after non-retryable Telegram button error to prevent infinite retries",
                                    session.session_id,
                                )
                                sessions_repo.mark_session_notified(session.session_id)
                            # Keep session unnotified on other failures so the sweeper can retry.
                            
                except Exception as e:
                    logger.error(f"Error in focus timer sweeper: {e}", exc_info=True)
                    await asyncio.sleep(60)  # Wait longer on error
        
        asyncio.create_task(focus_timer_sweeper())
        logger.info("✓ Started focus timer completion sweeper (checks every 30 seconds)")

        # Start background task for planned session reminders
        async def plan_session_reminder_sweeper():
            """Periodically check for planned sessions that are due and send reminders."""
            from repositories.plan_sessions_repo import PlanSessionsRepository
            from webapp.notifications import send_plan_session_reminder

            while True:
                try:
                    await asyncio.sleep(60)  # Check every 60 seconds

                    plan_sessions_repo = PlanSessionsRepository()
                    due_sessions = plan_sessions_repo.list_sessions_needing_reminder(lookahead_minutes=1)

                    if due_sessions:
                        logger.info(f"Found {len(due_sessions)} planned session(s) needing reminder")

                    for ps in due_sessions:
                        try:
                            user_id = int(ps["user_id"])
                            plan_session_id = int(ps["id"])
                            promise_id = ps.get("promise_id") or ""
                            promise_text = ps.get("promise_text") or f"Promise {promise_id}"

                            offset = ps.get("reminder_offset_min")
                            await send_plan_session_reminder(
                                bot_token=bot_token,
                                user_id=user_id,
                                plan_session_id=plan_session_id,
                                promise_id=promise_id,
                                promise_text=promise_text,
                                title=ps.get("title"),
                                planned_start=ps.get("planned_start"),
                                planned_duration_min=ps.get("planned_duration_min"),
                                reminder_offset_min=int(10 if offset is None else offset),
                            )
                            plan_sessions_repo.mark_plan_session_notified(plan_session_id)
                            logger.info(
                                f"✓ Sent plan session reminder for session {plan_session_id} to user {user_id}"
                            )
                        except Exception as e:
                            logger.error(
                                f"❌ FAILED to send plan session reminder {ps.get('id')} "
                                f"to user {ps.get('user_id')}: {e}",
                                exc_info=True,
                            )
                            # Keep notified_at unset so the sweeper retries next cycle.

                except Exception as e:
                    logger.error(f"Error in plan session reminder sweeper: {e}", exc_info=True)
                    await asyncio.sleep(60)  # Wait longer on error

        if os.getenv("WEBAPP_PLAN_SESSION_REMINDER_SWEEPER", "0") == "1":
            asyncio.create_task(plan_session_reminder_sweeper())
        logger.info("✓ Started plan session reminder sweeper (checks every 60 seconds)")

        # Start content learning pipeline dispatcher (every 5 seconds when enabled)
        try:
            await app.state.learning_pipeline_worker.start()
        except Exception as e:
            logger.error(f"Failed to start learning pipeline worker: {e}", exc_info=True)

        # Start daily challenge quiz reminder sweeper (gated by env flag).
        try:
            await app.state.challenge_reminder_service.start()
        except Exception as e:
            logger.error(f"Failed to start challenge reminder sweeper: {e}", exc_info=True)

    @app.on_event("shutdown")
    async def shutdown_event():
        import asyncio
        from contextlib import suppress
        caption_task = getattr(app.state, "caption_dispatcher", None)
        if caption_task:
            caption_task.cancel()
            with suppress(asyncio.CancelledError):
                await caption_task
        try:
            worker = getattr(app.state, "learning_pipeline_worker", None)
            if worker:
                await worker.stop()
            reminder = getattr(app.state, "challenge_reminder_service", None)
            if reminder:
                await reminder.stop()
        except Exception as e:
            logger.warning(f"Failed to stop background workers cleanly: {e}")
    
    @app.get("/")
    async def root():
        """Static landing page or serve React app if static_dir is set."""
        # If static_dir is set, serve the React app
        if static_dir and os.path.isdir(static_dir):
            index_path = os.path.join(static_dir, "index.html")
            if os.path.exists(index_path):
                # Prevent caching of index.html to ensure users get latest version
                response = FileResponse(index_path)
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                response.headers["Pragma"] = "no-cache"
                response.headers["Expires"] = "0"
                return response
        
        # Otherwise, serve static landing page
        from fastapi.responses import HTMLResponse
        
        html_content = """
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>Xaana - Your Personal Planning Assistant</title>
            <link rel="icon" type="image/png" href="/assets/xaana_icon_192.png?v=2027" />
            <link rel="apple-touch-icon" href="/assets/xaana_icon_192.png?v=2027" />
            <style>
                * {
                    margin: 0;
                    padding: 0;
                    box-sizing: border-box;
                }
                body {
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    min-height: 100vh;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    padding: 20px;
                }
                .container {
                    background: white;
                    border-radius: 20px;
                    box-shadow: 0 20px 60px rgba(0, 0, 0, 0.3);
                    padding: 60px 40px;
                    max-width: 600px;
                    width: 100%;
                    text-align: center;
                }
                h1 {
                    color: #667eea;
                    font-size: 3em;
                    margin-bottom: 20px;
                    font-weight: 700;
                }
                .subtitle {
                    color: #666;
                    font-size: 1.2em;
                    margin-bottom: 40px;
                    line-height: 1.6;
                }
                .features {
                    text-align: left;
                    margin: 40px 0;
                }
                .feature {
                    padding: 15px 0;
                    border-bottom: 1px solid #eee;
                }
                .feature:last-child {
                    border-bottom: none;
                }
                .feature-title {
                    color: #333;
                    font-size: 1.1em;
                    font-weight: 600;
                    margin-bottom: 5px;
                }
                .feature-desc {
                    color: #666;
                    font-size: 0.95em;
                }
                .status {
                    display: inline-block;
                    background: #10b981;
                    color: white;
                    padding: 8px 20px;
                    border-radius: 20px;
                    font-size: 0.9em;
                    margin-top: 30px;
                }
                .links {
                    margin-top: 40px;
                    display: flex;
                    gap: 15px;
                    justify-content: center;
                    flex-wrap: wrap;
                }
                .link {
                    color: #667eea;
                    text-decoration: none;
                    padding: 10px 20px;
                    border: 2px solid #667eea;
                    border-radius: 8px;
                    transition: all 0.3s;
                }
                .link:hover {
                    background: #667eea;
                    color: white;
                }
            </style>
        </head>
        <body>
            <div class="container">
                <h1>✨ Xaana</h1>
                <p class="subtitle">Your intelligent planning and productivity assistant</p>
                
                <div class="features">
                    <div class="feature">
                        <div class="feature-title">📅 Smart Planning</div>
                        <div class="feature-desc">Plan your time effectively with AI-powered assistance</div>
                    </div>
                    <div class="feature">
                        <div class="feature-title">📊 Weekly Reports</div>
                        <div class="feature-desc">Track your progress and stay accountable</div>
                    </div>
                    <div class="feature">
                        <div class="feature-title">🤖 AI-Powered</div>
                        <div class="feature-desc">Get personalized recommendations and insights</div>
                    </div>
                </div>
                
                <div class="status">🟢 Server Running</div>
                
                <div class="links">
                    <a href="https://t.me/zana_planner_bot" class="link" target="_blank" rel="noopener noreferrer">
                        💬 Open in Telegram
                    </a>
                </div>
            </div>
        </body>
        </html>
        """
        return HTMLResponse(content=html_content)
    
    # Add route for /weekly to serve React app (works with or without static_dir)
    @app.get("/weekly")
    async def weekly_route():
        """
        Route for /weekly - serves React app index.html.
        This route works whether static_dir is set or not.
        """
        # If static_dir is set, serve the built React app
        if static_dir and os.path.isdir(static_dir):
            index_path = os.path.join(static_dir, "index.html")
            if os.path.exists(index_path):
                # Prevent caching of index.html to ensure users get latest version
                response = FileResponse(index_path)
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                response.headers["Pragma"] = "no-cache"
                response.headers["Expires"] = "0"
                return response
            logger.warning(f"[WARNING] static_dir set but index.html not found at {index_path}")
        
        # If no static_dir or file not found, return helpful error
        # In development, the React app should be running on Vite dev server
        # In production, static_dir should be set to the built React app directory
        logger.warning("[WARNING] /weekly route accessed but React app not available. "
                      "static_dir is not set or index.html not found.")
        return JSONResponse(
            status_code=503,
            content={
                "error": "Frontend not available",
                "message": "React app is not built or static_dir is not configured.",
                "hint": "In development, ensure Vite dev server is running. "
                       "In production, build the React app and set static_dir parameter.",
                "static_dir": str(static_dir) if static_dir else None
            }
        )
    
    # Serve static assets (icons, etc.) from assets directory
    # Path: from tm_bot/webapp/api.py -> go up to zana_planner/ -> assets/
    assets_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
        logger.info(f"[DEBUG] Serving static assets from: {assets_dir}")
    else:
        logger.warning(f"[WARNING] Assets directory not found at: {assets_dir}")
    
    # Serve static files if directory is provided
    if static_dir and os.path.isdir(static_dir):
        logger.info(f"[VERSION_CHECK] v2.0 - Registering static file serving, static_dir={static_dir}")

        # pdf.js loads its standard fonts and character maps at runtime from
        # /pdfjs/ (copied into dist/ by vite-plugin-static-copy). Without an
        # explicit mount, the SPA catch-all below answered those requests with
        # index.html, so PDFs relying on standard fonts or CMaps (non-embedded
        # fonts, Persian/Arabic/CJK text) fell back to device system fonts.
        # Mounted before the catch-all route so it wins the match.
        pdfjs_dir = os.path.join(static_dir, "pdfjs")
        if os.path.isdir(pdfjs_dir):
            app.mount("/pdfjs", StaticFiles(directory=pdfjs_dir), name="pdfjs")

        # Custom exception handler to serve static files or index.html
        from starlette.exceptions import HTTPException as StarletteHTTPException
        from starlette.requests import Request
        
        @app.exception_handler(StarletteHTTPException)
        async def custom_404_handler(request: Request, exc: StarletteHTTPException):
            """Handle 404s by checking for static files or serving index.html."""
            path = request.url.path
            
            # For API routes — and pdf.js runtime assets, which must never be
            # answered with index.html (pdf.js would parse the page as font or
            # CMap data) — return a proper JSON error response.
            if path.startswith("/api/") or path.startswith("/pdfjs/"):
                return JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail if hasattr(exc, 'detail') else "Error"}
                )
            
            # Only handle 404s for non-API routes
            if exc.status_code == 404:
                logger.info(f"[VERSION_CHECK] v2.0 - 404 handler for: {path}")
                
                # Handle paths that went through /assets mount - strip the /assets prefix
                # and check in dist/assets/ directory
                if path.startswith("/assets/"):
                    # This is a file request that went through the /assets mount
                    # Strip /assets/ prefix and check in dist/assets/
                    file_name = path[len("/assets/"):]
                    assets_file_path = os.path.join(static_dir, "assets", file_name)
                    if os.path.isfile(assets_file_path):
                        logger.info(f"[VERSION_CHECK] v2.0 - Serving static file from assets: {assets_file_path}")
                        if path.endswith('.js'):
                            return FileResponse(assets_file_path, media_type='application/javascript')
                        elif path.endswith('.css'):
                            return FileResponse(assets_file_path, media_type='text/css')
                        else:
                            return FileResponse(assets_file_path)
                    # If not found, continue to check root and serve index.html
                
                # Don't handle /assets root path (only /assets/...)
                if path == "/assets":
                    return JSONResponse(
                        status_code=exc.status_code,
                        content={"detail": exc.detail if hasattr(exc, 'detail') else "Not found"}
                    )
                
                # Check if it's a static file request in dist root (remove leading slash)
                file_path = os.path.join(static_dir, path.lstrip("/"))
                if os.path.isfile(file_path):
                    logger.info(f"[VERSION_CHECK] v2.0 - Serving static file: {file_path}")
                    if path.endswith('.js'):
                        return FileResponse(file_path, media_type='application/javascript')
                    elif path.endswith('.css'):
                        return FileResponse(file_path, media_type='text/css')
                    else:
                        return FileResponse(file_path)
                
                # Check in assets subdirectory
                assets_file_path = os.path.join(static_dir, "assets", path.lstrip("/"))
                if os.path.isfile(assets_file_path):
                    logger.info(f"[VERSION_CHECK] v2.0 - Serving static file from assets: {assets_file_path}")
                    if path.endswith('.js'):
                        return FileResponse(assets_file_path, media_type='application/javascript')
                    elif path.endswith('.css'):
                        return FileResponse(assets_file_path, media_type='text/css')
                    else:
                        return FileResponse(assets_file_path)
                
                # Otherwise serve index.html for SPA routing
                index_path = os.path.join(static_dir, "index.html")
                if os.path.exists(index_path):
                    logger.info(f"[VERSION_CHECK] v2.0 - Serving index.html for SPA route: {path}")
                    # Prevent caching of index.html to ensure users get latest version
                    response = FileResponse(index_path)
                    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                    response.headers["Pragma"] = "no-cache"
                    response.headers["Expires"] = "0"
                    return response
            
            # For non-404 errors on non-API routes, return JSON response
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail if hasattr(exc, 'detail') else "Error"}
            )
        
        # Keep the catch-all route as backup (though exception handler should catch it)
        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            """Serve the React SPA - serves index.html for non-file routes."""
            logger.info(f"[VERSION_CHECK] v2.0 - Catch-all route hit for: {full_path}")
            # This should rarely be hit if exception handler works
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            index_path = os.path.join(static_dir, "index.html")
            if os.path.exists(index_path):
                # Prevent caching of index.html to ensure users get latest version
                response = FileResponse(index_path)
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                response.headers["Pragma"] = "no-cache"
                response.headers["Expires"] = "0"
                return response
            raise HTTPException(status_code=404, detail="Frontend not found")
    
    return app
