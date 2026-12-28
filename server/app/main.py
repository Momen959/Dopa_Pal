import asyncio
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.database import engine, Base, SessionLocal, ensure_schema_migrations, get_db

# Import models to register them with SQLAlchemy Base
from app.models.user import User
from app.models.task import Task, SubBlock
from app.models.state import StateLog
from app.models.reward import Reward
from app.models.integration import IntegrationToken
from app.models.memory import ChatHistoryMessage, UserMemory, PendingAgentAction, TaskDraft
from app.models.orb import OrbDevice, ChecklistItem, DoorAlertLog
from app.models.day import DayRecord, ProfileField, EnergyCalibrationLog, DayResizeProposal
from app.models.interrupt import InterruptEvent, NotificationPreference, FocusModeRecord, BubbleQueueItem
from app.models.sync import SyncRun, SyncQueueItem, DismissalRecord, SourceLink
from app.models.assistant import AssistantConversation, AssistantProposal
from app.models.settings import AccountSetting, AccountAppearance
from app.models.work import SpreadProposal, TaskMoveRecord, PropagationJob, PPLedgerEntry
from app.models.auth import AccountCredential, AccountSession
from app.models.storage import StorageMoveJournal
from app.models.onboarding import OnboardingSession, OnboardingAnswer

# Import routers
from app.api.v1.auth import router as auth_router
from app.api.v1.storage import router as storage_router
from app.api.v1.onboarding import router as onboarding_router
from app.api.v1.tasks import router as tasks_router
from app.api.v1.state import router as state_router
from app.api.v1.users import router as users_router
from app.api.v1.rewards import router as rewards_router
from app.api.v1.integrations import router as integrations_router
from app.api.v1.chat import router as chat_router
from app.api.v1.drafts import router as drafts_router
from app.api.v1.day import router as day_router
from app.api.v1.interrupts import router as interrupts_router
from app.api.v1.auth_google import router as auth_google_router
from app.api.v1.auth_notion import router as auth_notion_router
from app.api.v1.auth_jira import router as auth_jira_router
from app.api.v1.sync import router as sync_router
from app.api.v1.orb import router as orb_router

from app.services.websocket_manager import manager as ws_manager
from app.services.google_service import sync_google, get_token_entry as google_token, SYNC_INTERVAL_MINUTES
from app.services.notion_service import sync_notion, SYNC_INTERVAL_MINUTES as NOTION_INTERVAL
from app.services.jira_service import sync_jira
from app.services import interrupt_service, sync_queue_service
from app.services.orb_serial_service import start_optional_serial_bridge, stop_optional_serial_bridge

logger = logging.getLogger(__name__)

# Implementation parameter (not an SRS requirement): tick cadence for the
# server-side Flow 3 interrupt evaluation scheduler (FR-INT-01..07).
INTERRUPT_EVAL_INTERVAL_SECONDS = max(
    5, int(os.getenv("INTERRUPT_EVAL_INTERVAL_SECONDS", "30"))
)


_background_tasks: list[asyncio.Task] = []
_sync_event = asyncio.Event()


async def _periodic_interrupt_evaluation():
    """Server-side scheduler for Flow 3 interrupts (FR-INT-01..07).

    Evaluates morning check-up wake times, close-out thresholds, 24h hard deadlines,
    and Focus Mode `ends_at` expirations across every account without waiting for
    a client request or poll.
    """
    if get_db in app.dependency_overrides:
        return
    while not _sync_event.is_set():
        try:
            db = SessionLocal()
            try:
                outcomes = interrupt_service.run_interrupt_evaluation_tick(db)
            finally:
                db.close()

            for entry in outcomes:
                account_id = entry["account_id"]
                for delivered in entry.get("newly_delivered") or []:
                    ev = delivered.get("event") if isinstance(delivered, dict) else None
                    if not isinstance(ev, dict):
                        continue
                    logger.info(
                        "Scheduled interrupt delivered: account_id=%d cls=%s event_id=%s",
                        account_id,
                        ev.get("cls"),
                        ev.get("event_id"),
                    )
                    try:
                        await ws_manager.publish(account_id, "interrupt_delivered", ev)
                    except Exception as exc:
                        logger.warning(
                            "WS publish failed for interrupt account_id=%d: %s",
                            account_id,
                            exc,
                        )
            # FR-TSK-11 / AC-TSK-08: retry any due failed external state propagations in the background
            from app.services import work_service
            db_prop = SessionLocal()
            try:
                for u in (
                    db_prop.query(User)
                    .filter(User.state == "active", User.storage_mode == "server")
                    .all()
                ):
                    await work_service.retry_failed_propagations(db_prop, u, force=False)
            finally:
                db_prop.close()
        except Exception as e:
            logger.error("Background interrupt evaluation loop error: %s", e)

        try:
            await asyncio.wait_for(
                _sync_event.wait(),
                timeout=INTERRUPT_EVAL_INTERVAL_SECONDS,
            )
            break
        except asyncio.TimeoutError:
            continue


async def _periodic_google_sync():
    """Run Google sync into `sync_queue_items` every SYNC_INTERVAL_MINUTES (FR-SYN-01, FR-SYN-13)."""
    if get_db in app.dependency_overrides:
        return
    while not _sync_event.is_set():
        try:
            db = SessionLocal()
            try:
                tokens = (
                    db.query(IntegrationToken)
                    .join(User, User.id == IntegrationToken.user_id)
                    .filter(IntegrationToken.provider == "google", User.storage_mode == "server")
                    .all()
                )
                for token in tokens:
                    try:
                        res = sync_google(db, token.user_id)
                        entry = (
                            {"status": "ok", "provider": "google", "label": "Google"}
                            if res.get("success")
                            else sync_queue_service._build_provider_failure_entry("google", str(res.get("error") or "Google sync failed"))
                        )
                        sync_queue_service.record_single_provider_run(db, token.user_id, "google", entry, trigger="schedule")
                        await ws_manager.publish(token.user_id, "sync_queue_updated", {"provider": "google"})
                        logger.info("Background Google queue sync done for user %d", token.user_id)
                    except Exception as e:
                        sync_queue_service.record_single_provider_run(
                            db, token.user_id, "google",
                            sync_queue_service._build_provider_failure_entry("google", str(e)),
                            trigger="schedule",
                        )
                        logger.warning("Background Google sync failed for user %d: %s", token.user_id, e)
            finally:
                db.close()
        except Exception as e:
            logger.error("Background Google sync loop error: %s", e)

        try:
            await asyncio.wait_for(
                _sync_event.wait(),
                timeout=SYNC_INTERVAL_MINUTES * 60,
            )
            break
        except asyncio.TimeoutError:
            continue


JIRA_INTERVAL = 15


async def _periodic_notion_sync():
    """Run Notion sync into `sync_queue_items` every NOTION_INTERVAL (FR-SYN-01, FR-SYN-13)."""
    if get_db in app.dependency_overrides:
        return
    while not _sync_event.is_set():
        try:
            db = SessionLocal()
            try:
                tokens = (
                    db.query(IntegrationToken)
                    .join(User, User.id == IntegrationToken.user_id)
                    .filter(IntegrationToken.provider == "notion", User.storage_mode == "server")
                    .all()
                )
                for token in tokens:
                    try:
                        res = await sync_notion(db, token.user_id)
                        entry = (
                            {"status": "ok", "provider": "notion", "label": "Notion", "found": res.get("found", 0), "added": res.get("added", 0), "pruned": res.get("pruned", 0)}
                            if res.get("success")
                            else sync_queue_service._build_provider_failure_entry("notion", str(res.get("error") or "Notion sync failed"))
                        )
                        sync_queue_service.record_single_provider_run(db, token.user_id, "notion", entry, trigger="schedule")
                        await ws_manager.publish(token.user_id, "sync_queue_updated", {"provider": "notion"})
                        logger.info("Background Notion queue sync done for user %d", token.user_id)
                    except Exception as e:
                        sync_queue_service.record_single_provider_run(
                            db, token.user_id, "notion",
                            sync_queue_service._build_provider_failure_entry("notion", str(e)),
                            trigger="schedule",
                        )
                        logger.warning("Background Notion sync failed for user %d: %s", token.user_id, e)
            finally:
                db.close()
        except Exception as e:
            logger.error("Background Notion sync loop error: %s", e)

        try:
            await asyncio.wait_for(
                _sync_event.wait(),
                timeout=NOTION_INTERVAL * 60,
            )
            break
        except asyncio.TimeoutError:
            continue


async def _periodic_jira_sync():
    """Run Jira sync into `sync_queue_items` every JIRA_INTERVAL (FR-SYN-01, FR-SYN-13)."""
    if get_db in app.dependency_overrides:
        return
    while not _sync_event.is_set():
        try:
            db = SessionLocal()
            try:
                tokens = (
                    db.query(IntegrationToken)
                    .join(User, User.id == IntegrationToken.user_id)
                    .filter(IntegrationToken.provider == "jira", User.storage_mode == "server")
                    .all()
                )
                for token in tokens:
                    try:
                        res = await sync_jira(db, token.user_id)
                        entry = (
                            {"status": "ok", "provider": "jira", "label": "Jira", "found": res.get("found", 0), "added": res.get("added", 0), "pruned": res.get("pruned", 0)}
                            if res.get("success")
                            else sync_queue_service._build_provider_failure_entry("jira", str(res.get("error") or "Jira sync failed"))
                        )
                        sync_queue_service.record_single_provider_run(db, token.user_id, "jira", entry, trigger="schedule")
                        await ws_manager.publish(token.user_id, "sync_queue_updated", {"provider": "jira"})
                        logger.info("Background Jira queue sync done for user %d", token.user_id)
                    except Exception as e:
                        sync_queue_service.record_single_provider_run(
                            db, token.user_id, "jira",
                            sync_queue_service._build_provider_failure_entry("jira", str(e)),
                            trigger="schedule",
                        )
                        logger.warning("Background Jira sync failed for user %d: %s", token.user_id, e)
            finally:
                db.close()
        except Exception as e:
            logger.error("Background Jira sync loop error: %s", e)

        try:
            await asyncio.wait_for(
                _sync_event.wait(),
                timeout=JIRA_INTERVAL * 60,
            )
            break
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if get_db not in app.dependency_overrides:
        ensure_schema_migrations(engine)
        from app.services import auth_service, storage_service
        db_init = SessionLocal()
        try:
            auth_service.initialize_migration_claim_token(db_init)
            storage_service.recover_interrupted_storage_moves(db_init)
        finally:
            db_init.close()
    await ws_manager.startup()

    _background_tasks.append(asyncio.create_task(_periodic_interrupt_evaluation()))
    _background_tasks.append(asyncio.create_task(_periodic_google_sync()))
    _background_tasks.append(asyncio.create_task(_periodic_notion_sync()))
    _background_tasks.append(asyncio.create_task(_periodic_jira_sync()))
    serial_task = start_optional_serial_bridge()
    if serial_task is not None:
        _background_tasks.append(serial_task)

    yield

    _sync_event.set()
    await stop_optional_serial_bridge()
    for t in _background_tasks:
        t.cancel()
    await ws_manager.shutdown()

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="The Ambient Cognitive Translation Layer for the ADHD Brain",
    version="0.1.0",
    lifespan=lifespan
)

# Enable CORS for local client development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Optional production TLS guard (NFR-ENC-01): when ENFORCE_TLS=true, refuse non-HTTPS requests
if os.getenv("ENFORCE_TLS", "").strip().lower() in {"1", "true", "yes"}:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def _enforce_tls_middleware(request: Request, call_next):
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
        if proto != "https" and request.url.path != "/health":
            return JSONResponse(
                status_code=426,
                content={"detail": "HTTPS (TLS 1.2+) is required (NFR-ENC-01)."},
            )
        return await call_next(request)

# Include API Routers (auth_router & storage_router first; orb_router before tasks_router so /ws/orb matches before /ws/{user_id})
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(storage_router, prefix=settings.API_V1_STR)
app.include_router(onboarding_router, prefix=settings.API_V1_STR)
app.include_router(orb_router, prefix=settings.API_V1_STR)
app.include_router(tasks_router, prefix=settings.API_V1_STR)
app.include_router(state_router, prefix=settings.API_V1_STR)
app.include_router(users_router, prefix=settings.API_V1_STR)
app.include_router(rewards_router, prefix=settings.API_V1_STR)
app.include_router(integrations_router, prefix=settings.API_V1_STR)
app.include_router(chat_router, prefix=settings.API_V1_STR)
app.include_router(drafts_router, prefix=settings.API_V1_STR)
app.include_router(day_router, prefix=settings.API_V1_STR)
app.include_router(interrupts_router, prefix=settings.API_V1_STR)
app.include_router(auth_google_router, prefix=settings.API_V1_STR)
app.include_router(auth_notion_router, prefix=settings.API_V1_STR)
app.include_router(auth_jira_router, prefix=settings.API_V1_STR)
app.include_router(sync_router, prefix=settings.API_V1_STR)

@app.get("/", tags=["System"])
def read_root():
    return {
        "message": f"Welcome to the {settings.PROJECT_NAME} API",
        "docs_url": "/docs",
        "version": "0.1.0"
    }

@app.get("/health", tags=["System"])
def health_check():
    return {"status": "healthy"}
