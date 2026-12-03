"""Zero-PII performance telemetry & offline station license administration."""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from services.license_service import generate_signed_license
from services.telemetry_service import export_telemetry_csv, get_telemetry_summary
from utils.db import get_db
from utils.security import decode_access_token
from utils.settings import settings


admin_telemetry_router = APIRouter(prefix="/api/admin", tags=["Admin Telemetry & Licensing"])


def _verify_admin_or_user(
    x_admin_key: Optional[str] = Header(default=None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> str:
    configured_key = (settings.ADMIN_API_KEY or "").strip()
    if configured_key and x_admin_key and hmac.compare_digest(configured_key, x_admin_key.strip()):
        return "admin"
    raw = None
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization.split(" ", 1)[1].strip()
    elif token:
        raw = token
    if raw and decode_access_token(raw):
        return "officer"
    raise HTTPException(status_code=401, detail="Authentication or X-Admin-Key required.")


def _require_admin_key(x_admin_key: Optional[str] = Header(default=None, alias="X-Admin-Key")) -> None:
    configured = (settings.ADMIN_API_KEY or "").strip()
    if not configured:
        # In local dev without ADMIN_API_KEY set, allow local generation only if explicitly not production
        if settings.ENVIRONMENT.lower() == "production":
            raise HTTPException(status_code=503, detail="ADMIN_API_KEY is not configured.")
        return
    if not x_admin_key or not hmac.compare_digest(configured, x_admin_key.strip()):
        raise HTTPException(status_code=403, detail="Invalid X-Admin-Key.")


class LicenseGenerateIn(BaseModel):
    station_name: str
    district: str = "JHARGRAM P D"
    plan_tier: str = "STATION_OFFLINE_PRO"
    max_officers: int = 25
    expires_at: Optional[str] = None
    machine_id: str = ""


@admin_telemetry_router.get("/telemetry/summary")
async def telemetry_summary(
    db: AsyncSession = Depends(get_db),
    _caller: str = Depends(_verify_admin_or_user),
):
    return await get_telemetry_summary(db)


@admin_telemetry_router.get("/telemetry/export-csv")
async def telemetry_export_csv(
    db: AsyncSession = Depends(get_db),
    _caller: str = Depends(_verify_admin_or_user),
):
    csv_text = await export_telemetry_csv(db)
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=zero_pii_agent_telemetry.csv"},
    )


@admin_telemetry_router.post("/license/generate")
async def issue_station_license(
    body: LicenseGenerateIn,
    _admin: None = Depends(_require_admin_key),
):
    key = generate_signed_license(
        station_name=body.station_name,
        district=body.district,
        plan_tier=body.plan_tier,
        max_officers=body.max_officers,
        expires_at=body.expires_at,
        machine_id=body.machine_id,
    )
    return {
        "license_key": key,
        "station_name": body.station_name,
        "district": body.district,
        "plan_tier": body.plan_tier,
        "max_officers": body.max_officers,
    }
