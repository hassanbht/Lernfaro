import asyncio
from contextlib import asynccontextmanager
import logging
import sys

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from deeptutor.api.security_guard import install_security_guard
from deeptutor.logging import configure_logging
from deeptutor.services.config import (
    ensure_runtime_settings_files,
    export_runtime_settings_to_env,
    load_auth_settings,
    load_system_settings,
)
from deeptutor.services.config.origins import normalize_origins
from deeptutor.services.path_service import get_path_service

ensure_runtime_settings_files()
export_runtime_settings_to_env(overwrite=True)
configure_logging()
logger = logging.getLogger(__name__)


class _SuppressWsNoise(logging.Filter):
    """Suppress noisy uvicorn logs for WebSocket connection churn."""

    _SUPPRESSED = ("connection open", "connection closed")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(f in msg for f in self._SUPPRESSED)


logging.getLogger("uvicorn.error").addFilter(_SuppressWsNoise())

CONFIG_DRIFT_ERROR_TEMPLATE = (
    "Configuration Drift Detected: Capability tool references {drift} are not "
    "registered in the runtime tool registry. Register the missing tools or "
    "remove the stale tool names from the capability manifests."
)


def validate_tool_consistency():
    """
    Validate that capability manifests only reference tools that are actually
    registered in the runtime ``ToolRegistry``.
    """
    try:
        from deeptutor.runtime.registry.capability_registry import get_capability_registry
        from deeptutor.runtime.registry.tool_registry import get_tool_registry

        capability_registry = get_capability_registry()
        tool_registry = get_tool_registry()
        available_tools = set(tool_registry.list_tools())

        referenced_tools = set()
        for manifest in capability_registry.get_manifests():
            referenced_tools.update(manifest.get("tools_used", []) or [])

        drift = referenced_tools - available_tools
        if drift:
            raise RuntimeError(CONFIG_DRIFT_ERROR_TEMPLATE.format(drift=drift))
    except RuntimeError:
        logger.exception("Configuration validation failed")
        raise
    except Exception:
        logger.exception("Failed to load configuration for validation")
        raise


def _build_cors_settings() -> dict[str, object]:
    """Build CORS settings for both localhost and remote Docker deployments."""
    from deeptutor.services.security.production import production_mode, production_origins

    if production_mode():
        # Production: only the configured origins, never localhost defaults or a
        # regex. Startup refuses an empty or wildcard list (production.py).
        return {
            "allow_origins": production_origins(),
            "allow_origin_regex": None,
            "mode": "production",
        }
    system_settings = load_system_settings()
    auth_settings = load_auth_settings()
    frontend_port = str(system_settings["frontend_port"])
    extra_origins = normalize_origins(
        [system_settings["cors_origin"], system_settings["cors_origins"]]
    )
    origins = [
        f"http://localhost:{frontend_port}",
        f"http://127.0.0.1:{frontend_port}",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    for origin in extra_origins:
        if origin not in origins:
            origins.append(origin)

    # Auth is disabled by default. In that local/single-user mode, mirror the
    # pre-v1.3.8 behavior and allow remote Docker/LAN origins out of the box.
    # When auth is enabled, require explicit CORS_ORIGIN(S) for credentialed
    # cross-origin requests.
    allow_origin_regex = None if auth_settings["enabled"] else r"https?://.*"
    mode = "explicit" if auth_settings["enabled"] else "permissive"
    return {
        "allow_origins": origins,
        "allow_origin_regex": allow_origin_regex,
        "mode": mode,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run the application lifecycle under the named ``api-lifespan`` system actor.

    Start-up, background supervisors and migrations have no human actor. They
    run as an explicit, logged system identity (never as an implicit local
    admin); request and WebSocket handlers do not inherit it -- they install
    their own authenticated account or fail closed.
    """
    from deeptutor.multi_user.context import system_actor

    with system_actor("api-lifespan"):
        async with _lifespan(app):
            yield


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """
    Application lifecycle management
    Gracefully handle startup and shutdown events, avoid CancelledError
    """
    # Execute on startup
    logger.info("Application startup")
    app.state.ready = False

    # Production fails closed before anything else is initialised or served.
    from deeptutor.services.security.production import enforce_production_security

    enforce_production_security()

    # Validate configuration consistency
    validate_tool_consistency()

    # Build one process-level dependency graph.  Every adapter resolves turns
    # through this container, so a WebSocket cannot accidentally construct a
    # second store/runtime for the same authenticated scope.
    from deeptutor.app.container import get_application_container

    application_container = getattr(app.state, "application_container", None)
    if application_container is None:
        application_container = get_application_container()
        app.state.application_container = application_container
    await application_container.start()
    from deeptutor.api.utils.progress_broadcaster import ProgressBroadcaster
    from deeptutor.api.utils.task_log_stream import get_task_stream_manager
    from deeptutor.knowledge.progress_events import install_progress_ports

    install_progress_ports(
        broadcast=ProgressBroadcaster.get_instance().broadcast,
        emit_task_event=get_task_stream_manager().emit,
    )
    migration_reports = await application_container.run_startup_data_migrations()
    legacy_reports = migration_reports["legacy_chat"]
    migrated_reports = [report for report in legacy_reports if report.get("source_hash")]
    if migrated_reports:
        logger.info(
            "Legacy chat migration complete: imported=%s skipped=%s archived=%s",
            sum(int(report.get("imported") or 0) for report in migrated_reports),
            sum(int(report.get("skipped") or 0) for report in migrated_reports),
            [report.get("archived_to", "") for report in migrated_reports],
        )
    workspace_migrated = sum(
        int(report.get("migrated") or 0) for report in migration_reports["workspace_preferences"]
    )
    if workspace_migrated:
        logger.info(
            "Workspace session migration complete: migrated=%s scopes=%s",
            workspace_migrated,
            len(migration_reports["workspace_preferences"]),
        )

    try:
        from deeptutor.learning.assessment import reconcile_linked_assessments

        recovered, failed = await reconcile_linked_assessments()
        if recovered or failed:
            logger.info("Linked assessment recovery: recovered=%s failed=%s", recovered, failed)
    except Exception:
        logger.exception("Failed to reconcile linked assessments at startup")

    # Initialize LLM client early so OPENAI_* env vars are available before
    # any downstream provider integrations start.
    try:
        from deeptutor.services.llm import get_llm_client

        llm_client = get_llm_client()
        logger.info(f"LLM client initialized: model={llm_client.config.model}")
    except Exception as e:
        logger.warning(f"Failed to initialize LLM client at startup: {e}")

    try:
        from deeptutor.events.event_bus import get_event_bus

        event_bus = get_event_bus()
        await event_bus.start()
        logger.info("EventBus started")
    except Exception as e:
        logger.warning(f"Failed to start EventBus: {e}")

    async def _start_partners() -> None:
        from deeptutor.services.partners import get_partner_manager

        manager = get_partner_manager()
        manager.configure_runtime_owner(application_container.worker_id)
        await manager.auto_start_partners()

    async def _stop_partners() -> None:
        from deeptutor.services.partners import get_partner_manager

        await get_partner_manager().stop_all(preserve_auto_start=True)

    async def _start_cron() -> None:
        from deeptutor.services.cron import get_cron_service

        await get_cron_service().start()

    async def _stop_cron() -> None:
        from deeptutor.services.cron import get_cron_service

        await get_cron_service().stop()

    async def _start_github_sync() -> None:
        from deeptutor.services.github_source.sync_service import get_sync_service

        await get_sync_service().start()

    async def _stop_github_sync() -> None:
        from deeptutor.services.github_source.sync_service import get_sync_service

        await get_sync_service().stop()

    async def _start_web_source_sync() -> None:
        from deeptutor.services.web_source.scheduler import (
            start_web_source_sync_scheduler,
        )

        await start_web_source_sync_scheduler()

    async def _stop_web_source_sync() -> None:
        from deeptutor.services.web_source.scheduler import (
            stop_web_source_sync_scheduler,
        )

        await stop_web_source_sync_scheduler()

    from deeptutor.runtime.coordination import BackgroundCommandKind

    async def _handle_background_command(command) -> None:
        kind = str(command.kind)
        if kind == BackgroundCommandKind.CRON_RELOAD:
            from deeptutor.services.cron import get_cron_service

            get_cron_service().reload()
            return

        from deeptutor.services.partners import get_partner_manager

        manager = get_partner_manager()
        manager.configure_runtime_owner(application_container.worker_id)
        partner_id = str(command.payload.get("partner_id") or "").strip()
        if not partner_id:
            raise ValueError(f"Background command {kind!r} needs partner_id")
        if kind == BackgroundCommandKind.PARTNER_START:
            instance = await manager.start_partner(partner_id)
            if bool(command.payload.get("persist_auto_start", True)):
                manager.save_config(partner_id, instance.config, auto_start=True)
            return
        if kind == BackgroundCommandKind.PARTNER_STOP:
            await manager.stop_partner(
                partner_id,
                preserve_auto_start=bool(command.payload.get("preserve_auto_start", False)),
            )
            return
        if kind == BackgroundCommandKind.PARTNER_RELOAD:
            instance = manager.get_partner(partner_id)
            if instance is None or not instance.running:
                return
            config = manager.load_config(partner_id)
            if config is not None:
                instance.config = config
            await manager.reload_channels(partner_id)
            return
        raise ValueError(f"Unknown background command kind: {kind}")

    cron_service = None
    try:
        from deeptutor.services.cron import get_cron_service

        cron_service = get_cron_service()
        loop = asyncio.get_running_loop()

        def _notify_cron_change() -> None:
            task = loop.create_task(
                application_container.coordinator.submit_background_command(
                    BackgroundCommandKind.CRON_RELOAD
                )
            )
            task.add_done_callback(
                lambda completed: completed.exception() if not completed.cancelled() else None
            )

        cron_service.change_notifier = _notify_cron_change
    except Exception:
        logger.exception("Failed to configure cron change notifications")

    from deeptutor.runtime.background_leader import BackgroundLeaderSupervisor

    background_supervisor = BackgroundLeaderSupervisor(
        application_container.coordinator,
        application_container.worker_id,
        start_callbacks=[
            _start_partners,
            _start_cron,
            _start_github_sync,
            _start_web_source_sync,
        ],
        stop_callbacks=[
            _stop_partners,
            _stop_cron,
            _stop_github_sync,
            _stop_web_source_sync,
        ],
        recovery_callback=application_container.recover_once,
        control_callback=_handle_background_command,
        renew_interval_seconds=application_container.settings.renew_interval_seconds,
        recovery_interval_seconds=application_container.settings.recovery_interval_seconds,
    )
    app.state.background_supervisor = background_supervisor
    await background_supervisor.start()

    # Ping PocketBase if configured — logs a warning (not an error) if unreachable
    try:
        from deeptutor.services.pocketbase_client import ping_pocketbase

        await ping_pocketbase()
    except Exception as e:
        logger.warning(f"PocketBase startup check failed: {e}")

    # Migrate any v1 memory files (PROFILE.md / SOUL.md / SUMMARY.md) into a
    # backup folder so the v2 three-layer subsystem starts clean.
    try:
        from deeptutor.services.memory import (
            migrate_partner_surface_if_needed,
            migrate_v1_if_needed,
        )
        from deeptutor.services.path_service import get_path_service

        get_path_service().migrate_legacy_memory_markdown()
        backup = migrate_v1_if_needed()
        if backup is not None:
            logger.info("v1 memory archived to %s", backup)
        # Rename the legacy ``tutorbot`` memory surface (footnote refs, L2
        # doc, snapshot/trace dirs, L3 meta keys) to ``partner``.
        migrate_partner_surface_if_needed()
    except Exception as e:
        logger.warning(f"v1 memory migration failed: {e}")

    from deeptutor.multi_user.context import mark_serving

    app.state.ready = True
    mark_serving(True)
    yield

    # Execute on shutdown
    mark_serving(False)
    app.state.ready = False
    logger.info("Application shutdown")

    install_progress_ports(broadcast=None, emit_task_event=None)

    try:
        await background_supervisor.close()
        logger.info("Leader-owned background services stopped")
    except Exception as e:
        logger.warning(f"Failed to stop background leader: {e}")

    try:
        await application_container.close()
        logger.info("Application container closed")
    except Exception as e:
        logger.warning(f"Failed to close application container: {e}")

    # Close MCP server connections. Each one owns an AsyncExitStack inside its
    # own task, so they must be torn down here rather than left to interpreter
    # exit (stdio servers would otherwise leak child processes).
    try:
        from deeptutor.services.mcp import get_mcp_manager

        await get_mcp_manager().shutdown()
        logger.info("MCP connections closed")
    except Exception as e:
        logger.warning(f"Failed to close MCP connections: {e}")

    # Close pooled LLM SDK clients so their keep-alive sockets and transports
    # are released deterministically instead of waiting for interpreter GC.
    try:
        from deeptutor.services.llm.provider_factory import close_runtime_provider_pool

        await close_runtime_provider_pool()
        logger.info("LLM provider pool closed")
    except Exception as e:
        logger.warning(f"Failed to close LLM provider pool: {e}")

    try:
        from deeptutor.runtime.agentic.client import close_agentic_client_pool

        await close_agentic_client_pool()
        logger.info("Agentic LLM client pool closed")
    except Exception as e:
        logger.warning(f"Failed to close agentic LLM client pool: {e}")

    # Stop EventBus
    try:
        from deeptutor.events.event_bus import get_event_bus

        event_bus = get_event_bus()
        await event_bus.stop()
        logger.info("EventBus stopped")
    except Exception as e:
        logger.warning(f"Failed to stop EventBus: {e}")

    # Release pooled PostgreSQL connections (readiness probes / account store).
    try:
        from deeptutor.services.persistence import postgres as postgres_service

        postgres_service.dispose_cached_engine()
    except Exception as e:
        logger.warning(f"Failed to close PostgreSQL engine pool: {e}")


from deeptutor.services.workspace.activity import WorkspaceActivityMiddleware

def _api_docs_settings() -> dict[str, str | None]:
    """URLs of the interactive API documentation and the public OpenAPI schema.

    Both are unauthenticated development aids that enumerate every route. Under
    the production policy they are not mounted at all (the browser contracts are
    exported offline by ``scripts/export_frontend_contracts.py``, which reads the
    schema from the app object instead of over HTTP). Development keeps the
    FastAPI defaults. The policy is read when the app is constructed, so it
    follows the ``ENVIRONMENT`` the process was started with.
    """
    from deeptutor.services.security.production import production_mode

    if production_mode():
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


app = FastAPI(
    title="DeepTutor API",
    version="1.0.0",
    lifespan=lifespan,
    **_api_docs_settings(),
    # Disable automatic trailing slash redirects to prevent protocol downgrade issues
    # when deployed behind HTTPS reverse proxies (e.g., nginx).
    # Without this, FastAPI's 307 redirects may change HTTPS to HTTP.
    # See: https://github.com/HKUDS/DeepTutor/issues/112
    redirect_slashes=False,
)
app.add_middleware(WorkspaceActivityMiddleware)


@app.middleware("http")
async def json_error_boundary(request: Request, call_next):
    """Catch-all so 500s always return JSON, never Starlette's plain-text body.

    Registered as a middleware rather than an ``@app.exception_handler``: a
    handler for ``Exception`` is installed on Starlette's outermost
    ``ServerErrorMiddleware``, so its response skips every middleware added
    here — the 500 would carry no CORS headers (a cross-origin caller sees an
    opaque CORS failure instead of this body) and would never reach the access
    log below. Registered *before* ``CORSMiddleware``, this boundary sits
    inside it, so the response travels back out through the normal stack.
    """
    try:
        return await call_next(request)
    except Exception as exc:
        logger.error(
            "Unhandled exception on %s %s: %s",
            request.method,
            request.url.path,
            exc,
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"{type(exc).__name__}: {exc}",
                "type": type(exc).__name__,
            },
        )


# Optional fastapi-guard screening (off unless security_guard.enabled). Added
# before the access log and CORS middlewares below: Starlette makes the last-added
# middleware outermost, so CORS stays outside the guard (429/403 carry CORS
# headers) and the access log sees what the guard rejects.
install_security_guard(app)

# Access logging is funneled through this one middleware. uvicorn's own
# per-request access log is disabled on every launch path (run_server.py via
# access_log=False; the launcher and Docker via `--no-access-log`), so routine
# 200s — the chatty frontend polling of /settings, /tools, /knowledge-bases,
# etc. — never reach the logs. Only non-200s are surfaced, since those are the
# ones worth seeing.
#
# The `deeptutor.access` logger gets its own INFO stdout handler rather than
# leaning on the root handlers: the root console handler runs at the global log
# level (WARNING by default), which would swallow these INFO access lines.
# propagate=False keeps them from also printing through root if the global
# level is ever lowered to INFO/DEBUG.
_access_logger = logging.getLogger("deeptutor.access")
if not any(getattr(h, "_deeptutor_access_handler", False) for h in _access_logger.handlers):
    _access_handler = logging.StreamHandler(sys.stdout)
    _access_handler.setLevel(logging.INFO)
    _access_handler.setFormatter(logging.Formatter("%(message)s"))
    _access_handler._deeptutor_access_handler = True  # type: ignore[attr-defined]
    _access_logger.addHandler(_access_handler)
    _access_logger.setLevel(logging.INFO)
    _access_logger.propagate = False


@app.middleware("http")
async def selective_access_log(request, call_next):
    response = await call_next(request)
    # An expired app login must not strand provider credentials in a callback URL.
    # Authentication still runs normally; only its failure presentation changes.
    if (
        request.url.path == "/api/video-learning/invidious/account/callback"
        and response.status_code in {401, 403}
    ):
        response = RedirectResponse(
            "/reading?account=authorization_login_required",
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    if response.status_code != 200:
        _access_logger.info(
            '%s - "%s %s HTTP/%s" %d',
            request.client.host if request.client else "-",
            request.method,
            request.url.path,
            request.scope.get("http_version", "1.1"),
            response.status_code,
        )
    return response


_cors_settings = _build_cors_settings()
logger.info(
    "CORS configured: mode=%s allow_origins=%s allow_origin_regex=%s",
    _cors_settings["mode"],
    _cors_settings["allow_origins"],
    _cors_settings["allow_origin_regex"],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_settings["allow_origins"],
    allow_origin_regex=_cors_settings["allow_origin_regex"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize user directories on startup
try:
    from deeptutor.services.setup import init_user_directories

    init_user_directories()
except Exception:
    # Fallback: just create the main directory if it doesn't exist
    user_dir = get_path_service().get_public_outputs_root()
    if not user_dir.exists():
        user_dir.mkdir(parents=True)

# Import routers only after runtime settings are initialized.
# Some router modules load YAML settings at import time.
from deeptutor.api.routers import (
    agent_config,
    attachments,
    auth,
    book,
    capabilities,
    capabilities_settings,
    co_writer,
    courses,
    dashboard,
    file_preview,
    imports,
    knowledge,
    learning_journal,
    marginnote4,
    mastery_path,
    mastery_practice,
    mcp_settings,
    memory,
    notebook,
    outputs,
    partner_groups,
    partners,
    personas,
    plugins,
    practice,
    question,
    question_notebook,
    quiz_judge,
    reading,
    reading_extensions,
    sessions,
    settings,
    skills,
    space_cli_apps,
    space_mcp,
    subagents,
    system,
    task_board,
    unified_ws,
    video_learning,
    visualizers,
    voice,
    workspace,
)
from deeptutor.api.routers import (
    tools as tools_router,
)
from deeptutor.api.routers.file_library import router as file_library_router  # noqa: E402
from deeptutor.api.routers.multi_user import router as multi_user_router  # noqa: E402
from deeptutor.api.routers.guardian import router as guardian_router  # noqa: E402
from deeptutor.api.routers.audience import router as audience_router  # noqa: E402
from deeptutor.api.routers.audience import require_guardian_audience  # noqa: E402
from deeptutor.api.routers.adaptive import router as adaptive_router  # noqa: E402
from deeptutor.api.routers.learning_video import router as learning_video_router  # noqa: E402
from deeptutor.api.routers import commerce as commerce_router  # noqa: E402

# Auth router is public — login/logout/register/status require no token
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
# The declared product audience, and the one action an unacknowledged account can
# take. Mounted beside auth because it is the last thing a signed-in account can
# reach before the age gate opens the rest of the application.
app.include_router(audience_router, prefix="/api/audience", tags=["audience"])
app.include_router(outputs.router, prefix="/files/outputs", tags=["outputs"])
app.include_router(
    workspace.files_router,
    prefix="/files/workspace-items",
    tags=["workspace"],
)

# All other routers require a valid session when AUTH_ENABLED=true.
# require_auth is a no-op when AUTH_ENABLED=false, so this is safe for local use.
from deeptutor.api.routers.auth import (  # noqa: E402
    require_admin,
    require_auth,
    require_learning_surface,
)

_auth = [Depends(require_learning_surface)]
# Partner data is anchored at the admin workspace (data/partners) and shared
# process-wide, so management is admin-gated in multi-user deployments
# (single-user local runs are implicitly admin — no behaviour change there).
_admin = [Depends(require_admin)]

app.include_router(
    multi_user_router,
    prefix="/api/multi-user",
    tags=["multi-user"],
    dependencies=_auth,
)

# The guardian dashboard is account-level self-service, not a learning surface:
# a learner must be able to see who has access to them, accept or refuse a link
# and read feedback regardless of which learning surfaces their policy allows.
# Every handler derives the actor from the session and enforces its own scope,
# so this mounts with plain authentication like commerce does.
app.include_router(
    guardian_router,
    prefix="/api/multi-user",
    tags=["guardian"],
    dependencies=[Depends(require_auth), Depends(require_guardian_audience)],
)

# Adaptive study advice is account-level too: it is built from the learner's own
# mastery evidence, and an account whose policy hides a surface still owns the
# explanation of what it should study next. The handlers derive the learner
# from the session and read the learning store inside that identity.
app.include_router(
    adaptive_router,
    prefix="/api/adaptive",
    tags=["adaptive"],
    dependencies=[Depends(require_auth)],
)

# Lesson videos are account-level as well: the script is built from the learner's
# own mastery topic, and the resulting video belongs to their account. Every
# handler derives the learner from the session and enforces topic, job and
# artifact authorization itself, so this mounts with plain authentication.
app.include_router(
    learning_video_router,
    prefix="/api/learning-video",
    tags=["learning-video"],
    dependencies=[Depends(require_auth)],
)

# Commerce is authenticated but not a learning surface: a restricted learning
# account still owns its subscription and must be able to read it. The admin
# router enforces `require_admin` per endpoint; the public webhook router is
# registered separately because payment providers cannot hold a session.
app.include_router(
    commerce_router.router,
    prefix="/api/commerce",
    tags=["commerce"],
    dependencies=[Depends(require_auth)],
)
app.include_router(
    commerce_router.admin_router,
    prefix="/api/commerce/admin",
    tags=["commerce-admin"],
)
app.include_router(
    commerce_router.webhook_router,
    prefix="/api/commerce",
    tags=["commerce-webhook"],
)
app.include_router(question.router, prefix="/api/question", tags=["question"], dependencies=_auth)
app.include_router(knowledge.router, prefix="/api", tags=["knowledge-bases"], dependencies=_auth)
app.include_router(
    file_preview.router,
    prefix="/api/file-preview",
    tags=["file-preview"],
    dependencies=[Depends(require_auth)],
)
app.include_router(imports.router, prefix="/api/imports", tags=["imports"], dependencies=_auth)
app.include_router(
    dashboard.router, prefix="/api/dashboard", tags=["dashboard"], dependencies=_auth
)
app.include_router(
    mastery_path.router,
    prefix="/api/mastery-paths",
    tags=["mastery-path"],
    dependencies=_auth,
)
# Adaptive Practice & Review is a view over the same Mastery Path records, so it
# carries the same learning-surface (authentication + adults-only) dependency.
app.include_router(
    mastery_practice.router,
    prefix="/api/mastery-paths/practice",
    tags=["mastery-practice"],
    dependencies=_auth,
)
app.include_router(
    file_library_router,
    prefix="/files/library",
    tags=["library"],
    dependencies=_auth,
)
# WebSocket handlers authenticate inside the connection before ``accept``.
# Keep them off HTTP router dependencies: ``require_learning_surface`` takes a
# Request, which FastAPI cannot construct for a WebSocket scope.
app.include_router(question.ws_router, prefix="/ws/questions", tags=["question"])
app.include_router(knowledge.ws_router, prefix="/ws", tags=["knowledge-bases"])
app.include_router(
    mastery_path.ws_router,
    prefix="/ws",
    tags=["mastery-path"],
)
app.include_router(co_writer.router, prefix="/api", tags=["documents"], dependencies=_auth)
app.include_router(notebook.router, prefix="/api", tags=["notebooks"], dependencies=_auth)
app.include_router(
    task_board.router, prefix="/api/task-board", tags=["task-board"], dependencies=_auth
)
app.include_router(book.router, prefix="/api", tags=["books"], dependencies=_auth)
app.include_router(book.ws_router, prefix="/ws", tags=["books"])
app.include_router(reading.router, prefix="/api/reading", tags=["reading"], dependencies=_auth)
app.include_router(
    reading_extensions.router,
    prefix="/api/reading",
    tags=["reading-extensions"],
    dependencies=_auth,
)
app.include_router(memory.router, prefix="/api/memory", tags=["memory"], dependencies=_auth)
app.include_router(
    learning_journal.router,
    prefix="/api/learning-journal",
    tags=["learning-journal"],
    dependencies=_auth,
)
app.include_router(
    capabilities_settings.router,
    prefix="/api/capabilities",
    tags=["capabilities"],
    dependencies=_auth,
)
app.include_router(
    capabilities.router,
    prefix="/api/capabilities",
    tags=["capabilities"],
    dependencies=_auth,
)
app.include_router(sessions.router, prefix="/api/sessions", tags=["sessions"], dependencies=_auth)
app.include_router(courses.router, prefix="/api/courses", tags=["courses"], dependencies=_auth)
app.include_router(
    question_notebook.router,
    prefix="/api/question-notebook",
    tags=["question-notebook"],
    dependencies=_auth,
)
app.include_router(
    practice.router,
    prefix="/api/question-notebook/practice",
    tags=["practice"],
    dependencies=_auth,
)
# Public UI-settings read (auth pages bootstrap the interface language
# before a session exists, so GET /api/settings/ui must not be gated
# by _auth). Mounted first so the path resolves here, not on the gated
# settings router below.
app.include_router(
    settings.public_router,
    prefix="/api/settings",
    tags=["settings"],
)
app.include_router(settings.router, prefix="/api/settings", tags=["settings"], dependencies=_auth)
app.include_router(
    workspace.settings_router,
    prefix="/api/settings/workspace",
    tags=["workspace-settings"],
    dependencies=_auth,
)
app.include_router(
    video_learning.settings_router,
    prefix="/api/settings/video-learning",
    tags=["video-learning-settings"],
    dependencies=_admin,
)
app.include_router(
    mcp_settings.router,
    prefix="/api/settings/mcp",
    tags=["mcp-settings"],
    dependencies=_auth,
)
# Per-user MCP servers. Deliberately only ``_auth``: the router's own routes
# resolve the owner server-side, and everything a non-admin can reach through it
# is remote-transport-only (see the module docstring). The admin registry above
# keeps its own ``require_admin``.
app.include_router(
    space_mcp.router,
    prefix="/api/space/mcp",
    tags=["space-mcp"],
    dependencies=_auth,
)
# CLI apps. Only ``_auth`` here as well, but for a different reason: the two
# routes that install or remove an app carry their own ``require_admin``, and
# what is left for an ordinary account is reading the catalog and toggling its
# own preference among apps an administrator already granted it.
app.include_router(
    space_cli_apps.router,
    prefix="/api/space/cli-apps",
    tags=["space-cli-apps"],
    dependencies=_auth,
)
app.include_router(skills.router, prefix="/api/skills", tags=["skills"], dependencies=_auth)
app.include_router(
    subagents.router, prefix="/api/subagents", tags=["subagents"], dependencies=_auth
)
app.include_router(personas.router, prefix="/api", tags=["personas"], dependencies=_auth)
app.include_router(plugins.router, prefix="/api/plugins", tags=["plugins"])
app.include_router(tools_router.router, prefix="/api/tools", tags=["tools"], dependencies=_auth)
app.include_router(system.router, prefix="/api/system", tags=["system"], dependencies=_auth)
app.include_router(voice.router, prefix="/api/voice", tags=["voice"], dependencies=_auth)
app.include_router(
    video_learning.router,
    prefix="/api/video-learning",
    tags=["video-learning"],
    dependencies=_auth,
)
app.include_router(
    visualizers.router,
    prefix="/api/visualizers",
    tags=["visualizers"],
    dependencies=_auth,
)
app.include_router(
    agent_config.router, prefix="/api/agent-config", tags=["agent-config"], dependencies=_auth
)
# Partners are per-user resources now: anyone may build their own, and an admin
# may assign theirs to others. Only ``_auth`` here — every route in the router
# declares whether it needs *use* or *manage* rights on the partner it names
# (see ``multi_user.partner_access``), which a blanket admin gate could not
# express.
app.include_router(partners.router, prefix="/api/partners", tags=["partners"], dependencies=_auth)
app.include_router(
    partner_groups.router,
    prefix="/api/partner-groups",
    tags=["partner-groups"],
    dependencies=_auth,
)
app.include_router(partners.ws_router, prefix="/ws/partners", tags=["partners"])
app.include_router(
    partner_groups.ws_router,
    prefix="/ws/partner-groups",
    tags=["partner-groups"],
)
app.include_router(
    attachments.router,
    prefix="/files/attachments",
    tags=["attachments"],
    dependencies=_auth,
)

# MarginNote 4 device bridge — pairing/management routes carry _auth in-router;
# sync/heartbeat use device-token auth (the Add-on has no session).
app.include_router(
    marginnote4.router,
    prefix="/api/marginnote4",
    tags=["marginnote4"],
)

# Unified WebSocket endpoint — auth is checked inside the handler (WebSockets
# cannot use FastAPI dependencies in the standard way)
app.include_router(unified_ws.router, tags=["unified-ws"])

# Quiz AI-judge WebSocket — same caveat as unified_ws above; auth is checked
# inside the handler so the WS upgrade isn't rejected by an HTTP-style dep.
app.include_router(quiz_judge.router, prefix="/ws", tags=["quiz-judge"])


@app.get("/")
async def root():
    return {"message": "Welcome to DeepTutor API"}


@app.get("/health/live")
async def health_live():
    return {"status": "alive"}


@app.get("/health/ready")
async def health_ready(request: Request):
    if not bool(getattr(request.app.state, "ready", False)):
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    container = getattr(request.app.state, "application_container", None)
    if container is None or not await container.coordinator.health():
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "reason": "coordination_unavailable"},
        )
    # Required-database readiness: a configured-but-unavailable PostgreSQL
    # service must not be masked by a false-positive readiness response.
    # Values are stable codes only — never URLs or credentials.
    from deeptutor.services.persistence import postgres as postgres_service

    if postgres_service.postgres_enabled():
        try:
            probe = await asyncio.wait_for(
                asyncio.to_thread(postgres_service.probe_readiness), timeout=10
            )
        except asyncio.TimeoutError:
            probe = {
                "configured": True,
                "required": True,
                "available": False,
                "schema_ready": False,
                "error": "probe_timeout",
            }
        if probe.get("required"):
            if not probe.get("available") or not probe.get("schema_ready"):
                return JSONResponse(
                    status_code=503,
                    content={
                        "status": "not_ready",
                        "reason": f"database_{probe.get('error') or 'unavailable'}",
                    },
                )
        elif not probe.get("available") or not probe.get("schema_ready"):
            # Optional database: do not mark the app unhealthy, but do not hide
            # the degraded dependency either.
            return {"status": "ready", "dependencies": {"database": str(probe.get("error"))}}
    return {"status": "ready"}


if __name__ == "__main__":
    from deeptutor.api.run_server import main as run_server_main

    run_server_main()
