"""FastAPI application factory. OWNERSHIP: platform.

Modules plug in without editing this file:
- routes:   ``app/<module>/router.py`` exposing ``router`` (listed in ROUTERS)
- startup:  optional ``app/<module>/startup.py`` exposing ``on_startup()`` and/or
            ``on_shutdown()`` (sync functions; keep them fast and idempotent)
"""

from __future__ import annotations

import importlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.core.db import init_db
from app.core.privacy import install_log_redaction

MODULES = ("catalogue", "quote", "advisor", "kyc", "orders", "ml", "partner", "whatsapp")
ROUTERS = ("app.system.router", *(f"app.{m}.router" for m in MODULES))

log = logging.getLogger("app")


def _module_hook(module: str, hook: str) -> None:
    try:
        mod = importlib.import_module(f"app.{module}.startup")
    except ModuleNotFoundError as exc:
        if exc.name == f"app.{module}.startup":
            return
        raise
    fn = getattr(mod, hook, None)
    if callable(fn):
        try:
            fn()
        except Exception:  # a failing optional hook must not take the API down
            log.exception("%s.%s failed", module, hook)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    for m in MODULES:
        _module_hook(m, "on_startup")
    yield
    for m in MODULES:
        _module_hook(m, "on_shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    install_log_redaction()

    app = FastAPI(
        title="Udyam Digital API",
        version=settings.app_version,
        description="Digital-first MSME acquisition & onboarding for Accel Business.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    for path in ROUTERS:
        app.include_router(importlib.import_module(path).router)

    _mount_frontend(app, settings.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path | None) -> None:
    """Serve the Next.js static export (prod). API routes take precedence."""
    if not dist or not Path(dist).is_dir():
        return
    dist = Path(dist)
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    not_found = dist / "404.html"

    @app.exception_handler(404)
    async def spa_404(request: Request, exc):  # pragma: no cover - prod only
        if request.url.path.startswith("/api/") or not not_found.exists():
            detail = getattr(exc, "detail", "Not Found")
            return JSONResponse({"detail": detail}, status_code=404)
        return FileResponse(not_found, status_code=404)


app = create_app()
