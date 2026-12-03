"""Offline-verifiable HMAC-SHA256 signed station license manager."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import StationLicense
from utils.settings import settings


PREFIX = "DD-LIC-"


def _signing_secret() -> str:
    secret = (settings.LICENSE_SIGNING_SECRET or settings.JWT_SECRET_KEY or "digital-diary-offline-signing-dev-key").strip()
    return secret


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64u_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def generate_signed_license(
    station_name: str,
    district: str = "ALL",
    plan_tier: str = "STATION_OFFLINE_PRO",
    max_officers: int = 25,
    expires_at: Optional[str] = None,
    machine_id: str = "",
) -> str:
    """Issue a compact offline-verifiable license key: DD-LIC-<b64_payload>.<sig16>."""
    if not expires_at:
        exp_dt = datetime(datetime.now(timezone.utc).year + 1, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
        expires_at = exp_dt.isoformat()

    payload = {
        "st": station_name.strip(),
        "dt": district.strip(),
        "tier": plan_tier.strip(),
        "max": int(max_officers),
        "exp": expires_at,
        "mid": machine_id.strip(),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = _b64u_encode(raw)
    sig = hmac.new(_signing_secret().encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()[:20]
    return f"{PREFIX}{b64}.{sig}"


def verify_signed_license(license_key: str) -> Dict[str, Any]:
    """Verify HMAC signature and expiry offline without contacting any server."""
    key = (license_key or "").strip()
    if not key.startswith(PREFIX) or "." not in key:
        raise ValueError("Invalid license key format. Expected DD-LIC-...")
    body = key[len(PREFIX):]
    b64, sig = body.rsplit(".", 1)
    expected_sig = hmac.new(_signing_secret().encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()[:20]
    if not hmac.compare_digest(expected_sig, sig):
        raise ValueError("License signature verification failed.")

    payload = json.loads(_b64u_decode(b64).decode("utf-8"))
    exp_raw = payload.get("exp")
    exp_dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
    if exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    if exp_dt < datetime.now(timezone.utc):
        raise ValueError(f"License expired on {exp_dt.date().isoformat()}.")

    return {
        "station_name": payload["st"],
        "district": payload.get("dt", "ALL"),
        "plan_tier": payload.get("tier", "STATION_OFFLINE_PRO"),
        "max_officers": int(payload.get("max", 25)),
        "expires_at": exp_dt,
        "machine_id": payload.get("mid", ""),
    }


async def activate_station_license(
    db: AsyncSession,
    license_key: str,
    activated_by: Optional[str] = None,
) -> StationLicense:
    meta = verify_signed_license(license_key)
    existing = await db.scalar(select(StationLicense).where(StationLicense.license_key == license_key.strip()))
    if existing:
        existing.status = "active"
        await db.commit()
        await db.refresh(existing)
        return existing

    # Deactivate older licenses cleanly
    old_rows = (await db.execute(select(StationLicense).where(StationLicense.status == "active"))).scalars().all()
    for row in old_rows:
        row.status = "superseded"

    lic = StationLicense(
        license_key=license_key.strip(),
        station_name=meta["station_name"],
        district=meta["district"],
        plan_tier=meta["plan_tier"],
        max_officers=meta["max_officers"],
        expires_at=meta["expires_at"],
        machine_id=meta["machine_id"] or None,
        status="active",
        activated_by=activated_by,
    )
    db.add(lic)
    await db.commit()
    await db.refresh(lic)
    return lic


async def get_active_station_license(db: AsyncSession) -> Optional[StationLicense]:
    row = await db.scalar(
        select(StationLicense)
        .where(StationLicense.status == "active")
        .order_by(StationLicense.activated_at.desc())
        .limit(1)
    )
    if not row:
        return None
    exp = row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        return None
    return row
