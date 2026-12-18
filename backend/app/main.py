"""FastAPI Application Entry Point for C2-07 Utility Ontology Engine."""

from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.core.rate_limit import RateLimitMiddleware
from backend.app.database import get_async_session
from backend.app.routers.auth import router as auth_router
from backend.app.routers.gateway import router as gateway_router
from backend.app.routers.network import router as network_router
from backend.app.routers.gis import router as gis_router
from backend.app.routers.operational import router as operational_router
from backend.app.routers.audit import router as audit_router
from backend.app.routers.dashboard import router as dashboard_router

app = FastAPI(
    title="C2-07 Utility Ontology Engine",
    description="Enterprise LLM Gateway & Deterministic Distribution Hierarchy Retrieval Engine",
    version="1.0.0",
)

# Rate-limiting middleware (enabled automatically in production or when RATE_LIMIT_ENABLED=true)
app.add_middleware(RateLimitMiddleware)

# CORS Middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount domain routers
app.include_router(network_router)
app.include_router(auth_router)
app.include_router(gateway_router)
app.include_router(gis_router)
app.include_router(operational_router)
app.include_router(audit_router)
app.include_router(dashboard_router)


@app.get(
    "/health",
    tags=["Health"],
    summary="Application and database readiness",
    description="Returns HTTP 200 only when the application can execute a database readiness query.",
)
async def health_check(
    session: AsyncSession = Depends(get_async_session),
):
    """Readiness probe: verify PostgreSQL is reachable before reporting healthy."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        # Do not expose database hosts, usernames, or driver details to callers.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable; service is not ready.",
        ) from exc

    return {
        "status": "healthy",
        "service": "utility-ontology-engine",
        "app_env": settings.APP_ENV,
        "database": "connected",
    }


def _resolve_frontend_dist_dir() -> Path | None:
    """Locate built Vite SPA output when bundled for single-container Cloud Run serving."""
    candidates: list[Path] = []
    if settings.FRONTEND_DIST_DIR:
        candidates.append(Path(settings.FRONTEND_DIST_DIR))
    candidates.append(Path(__file__).resolve().parents[2] / "frontend" / "dist")
    for cand in candidates:
        if cand.is_dir() and (cand / "index.html").is_file():
            return cand.resolve()
    return None


_FRONTEND_DIST = _resolve_frontend_dist_dir()
if _FRONTEND_DIST is not None:
    _ASSETS_DIR = _FRONTEND_DIST / "assets"
    if _ASSETS_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="frontend-assets")

    _INDEX_HTML = _FRONTEND_DIST / "index.html"

    @app.get("/", include_in_schema=False)
    async def serve_spa_root():
        return FileResponse(_INDEX_HTML)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/") or full_path == "health":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
        if full_path:
            try:
                candidate = (_FRONTEND_DIST / full_path).resolve()
                if candidate.is_file() and candidate.is_relative_to(_FRONTEND_DIST):
                    return FileResponse(candidate)
            except (ValueError, OSError):
                pass
        return FileResponse(_INDEX_HTML)
