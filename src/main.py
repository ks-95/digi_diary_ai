import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

# Point WeasyPrint to the MSYS2 UCRT64 binary directory where libgobject-2.0-0.dll lives
MSYS2_BIN = r"C:\msys64\ucrt64\bin"
if os.path.exists(MSYS2_BIN):
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(MSYS2_BIN)
    os.environ["PATH"] = MSYS2_BIN + os.pathsep + os.environ.get("PATH", "")

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

import models.models  # noqa: F401
import models.user  # noqa: F401
from routers.admin_telemetry import admin_telemetry_router
from routers.agent_workspace import agent_workspace_router
from routers.ai_case_scan import case_routes_ai
from routers.auth import auth_router
from routers.billing import billing_router, require_active_subscription
from routers.case_diary_export import diary_export_router
from routers.cases import case_routes
from routers.chargesheet import chargesheet_router
from routers.diaries import diaries_router
from routers.moe import moe_router
from routers.training import training_router
from services.ollama_client import ollama_client
from services.seed_knowledge import seed_initial_knowledge
from utils.db import AsyncSessionLocal, Base, engine
from utils.security import get_current_user
from utils.settings import settings


SRC_DIR = Path(__file__).resolve().parent
WEB_DIST_CANDIDATES = [
    SRC_DIR / "web_ui_dist",
    SRC_DIR.parent / "web_ui" / "dist",
]
WEB_UI_DIST = next((p for p in WEB_DIST_CANDIDATES if (p / "index.html").is_file()), None)


async def _init_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for idx_stmt in (
            "CREATE INDEX IF NOT EXISTS ix_cases_owner_id ON cases (owner_id);",
            "CREATE INDEX IF NOT EXISTS ix_case_diaries_case_num ON case_diaries (case_id, diary_number);",
            "CREATE INDEX IF NOT EXISTS ix_seizure_records_case_id ON seizure_records (case_id);",
            "CREATE INDEX IF NOT EXISTS ix_statement_records_case_id ON statement_records (case_id);",
            "CREATE INDEX IF NOT EXISTS ix_learned_rules_skill_active ON learned_rules (skill_key, is_active);",
            "CREATE INDEX IF NOT EXISTS ix_training_examples_skill ON training_examples (skill_key);",
            "CREATE INDEX IF NOT EXISTS ix_telemetry_created_at ON agent_telemetry_events (created_at);",
        ):
            try:
                await conn.execute(text(idx_stmt))
            except Exception:
                pass
        if not settings.DB_CONNECTION.startswith("sqlite"):
            try:
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS complaint_date DATE;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS complainant_address TEXT;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS stolen_property_value VARCHAR(100);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS complaint_summary TEXT;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS police_station VARCHAR(150);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS district VARCHAR(100);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS io_name VARCHAR(150);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS complainant_father VARCHAR(150);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS investigation_domain VARCHAR(20) NOT NULL DEFAULT 'UNCLASSIFIED';"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS legal_code VARCHAR(30) DEFAULT 'BNSS_2023';"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS fir_reg_no VARCHAR(80);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS fir_time VARCHAR(32);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS gde_reference VARCHAR(160);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS place_of_occurrence VARCHAR(255);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS added_sections JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS accused_profiles JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS witness_registry JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS financial_artifacts JSONB NOT NULL DEFAULT '{}'::jsonb;"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS oc_name VARCHAR(160);"))
                await conn.execute(text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS compiled_chargesheet JSONB;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_number_int INTEGER DEFAULT 1;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_number_roman VARCHAR(16) DEFAULT 'I';"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_type VARCHAR(40) DEFAULT 'SUBSEQUENT_CD';"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS place_of_entry VARCHAR(160);"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS sections_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS entries JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS agent_trace JSONB NOT NULL DEFAULT '{}'::jsonb;"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS prev_hash VARCHAR(64) DEFAULT 'GENESIS';"))
                await conn.execute(text("ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS is_trained BOOLEAN DEFAULT FALSE;"))
            except Exception as exc:
                print(f"[Startup Notice] Database compatibility migration notice: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode = (settings.DEPLOYMENT_MODE or "STATION_OFFLINE").strip().upper()
    if settings.ENVIRONMENT.lower() == "production":
        if len(settings.JWT_SECRET_KEY) < 32:
            raise RuntimeError("Set a random JWT_SECRET_KEY with at least 32 characters before production startup.")
        if mode == "DEMO_CLOUD":
            if not settings.DB_SSL and not settings.DB_CONNECTION.startswith("sqlite"):
                raise RuntimeError("DB_SSL=true is required for cloud production database connections.")
            cors_origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
            if not cors_origins or "*" in cors_origins:
                raise RuntimeError("Wildcard CORS origins are not allowed in DEMO_CLOUD production.")
            if settings.STORAGE_BACKEND.lower() != "supabase":
                raise RuntimeError("DEMO_CLOUD production requires STORAGE_BACKEND=supabase.")
            if not (settings.SUPABASE_URL and (settings.SUPABASE_SECRET_KEY or settings.SUPABASE_SERVICE_ROLE_KEY) and settings.SUPABASE_STORAGE_BUCKET):
                raise RuntimeError("Supabase Storage settings are incomplete.")

    if settings.AUTO_INIT_DB and os.environ.get("SKIP_DB_INIT") != "1":
        try:
            await asyncio.wait_for(_init_database(), timeout=5.0)
        except Exception as exc:
            print(f"[Startup Notice] Database initialization skipped or timed out: {exc}")

    if os.environ.get("SKIP_DB_INIT") != "1":
        try:
            async with AsyncSessionLocal() as db:
                await seed_initial_knowledge(db)
        except Exception as exc:
            print(f"[Startup Notice] Seed knowledge notice: {exc}")

    try:
        yield
    finally:
        await ollama_client.close()
        await engine.dispose()


app = FastAPI(
    title="DIGITAL DIARY — Trainable Offline/Hybrid Case Diary Agent",
    description="AI-assisted case registration, trainable 7-stage Case Diary Agent, and court-ready reporting.",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/assets/"):
        response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health/live", tags=["System"])
async def health_live():
    return {
        "status": "alive",
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
        "version": settings.APP_VERSION,
    }


@app.get("/health/ready", tags=["System"])
async def health_ready():
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database is not ready.")
    return {"status": "ready"}


# Public: login/register + admin-key telemetry/license issuing
app.include_router(auth_router)
app.include_router(billing_router)
app.include_router(admin_telemetry_router)

# Protected: requires valid officer JWT + active subscription OR offline station license
protected = [Depends(get_current_user), Depends(require_active_subscription)]
app.include_router(agent_workspace_router, dependencies=protected)
app.include_router(training_router, dependencies=protected)

# Legacy / Flutter API compatibility routes
app.include_router(case_routes, dependencies=protected)
app.include_router(chargesheet_router, dependencies=protected)
app.include_router(diaries_router, dependencies=protected)
app.include_router(case_routes_ai, dependencies=protected)
app.include_router(diary_export_router, dependencies=protected)
app.include_router(moe_router, dependencies=protected)


if WEB_UI_DIST is not None:
    assets_dir = WEB_UI_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web_assets")

    @app.get("/", include_in_schema=False)
    async def serve_web_root():
        return FileResponse(str(WEB_UI_DIST / "index.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_web_spa(full_path: str):
        candidate = WEB_UI_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(WEB_UI_DIST / "index.html"), headers={"Cache-Control": "no-cache"})
else:
    @app.get("/", tags=["System"])
    async def root():
        return {
            "system": "DIGITAL DIARY — Trainable Case Diary Agent",
            "status": "online",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "docs_url": "/docs",
        }
