"""Strictly zero-PII operational telemetry for data engineering & performance monitoring."""
from __future__ import annotations

import csv
import hashlib
import io
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import AgentTelemetryEvent
from utils.settings import settings


def hash_station(station_name: Optional[str]) -> str:
    raw = (station_name or "default_station").strip().lower()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


async def record_agent_event(
    db: AsyncSession,
    *,
    station_name: Optional[str],
    skill_key: str,
    ai_provider: str,
    model_used: str,
    latency_ms: int,
    rules_applied: int = 0,
    exemplars_recalled: int = 0,
    officer_edited: bool = False,
    officer_approved_for_training: bool = False,
    status: str = "success",
    error_code: Optional[str] = None,
) -> None:
    if not settings.TELEMETRY_ENABLED:
        return
    try:
        ev = AgentTelemetryEvent(
            station_hash=hash_station(station_name),
            deployment_mode=settings.DEPLOYMENT_MODE.upper(),
            skill_key=skill_key[:50],
            ai_provider=ai_provider[:40],
            model_used=model_used[:100],
            latency_ms=max(0, int(latency_ms)),
            rules_applied=max(0, int(rules_applied)),
            exemplars_recalled=max(0, int(exemplars_recalled)),
            officer_edited=officer_edited,
            officer_approved_for_training=officer_approved_for_training,
            status=status[:20],
            error_code=error_code[:80] if error_code else None,
            app_version=settings.APP_VERSION,
            rule_pack_version=settings.RULE_PACK_VERSION,
        )
        db.add(ev)
        await db.commit()
    except Exception:
        await db.rollback()


async def get_telemetry_summary(db: AsyncSession) -> Dict[str, Any]:
    rows = (
        await db.execute(
            select(AgentTelemetryEvent).order_by(AgentTelemetryEvent.created_at.desc()).limit(500)
        )
    ).scalars().all()

    total = len(rows)
    avg_latency = int(sum(r.latency_ms for r in rows) / total) if total else 0
    approved = sum(1 for r in rows if r.officer_approved_for_training)
    edited = sum(1 for r in rows if r.officer_edited)

    by_skill: Dict[str, Dict[str, Any]] = {}
    by_provider: Dict[str, int] = {}
    for r in rows:
        by_provider[r.ai_provider] = by_provider.get(r.ai_provider, 0) + 1
        bucket = by_skill.setdefault(
            r.skill_key,
            {"skill_key": r.skill_key, "runs": 0, "avg_latency_ms": 0, "_sum_lat": 0, "approved_count": 0},
        )
        bucket["runs"] += 1
        bucket["_sum_lat"] += r.latency_ms
        if r.officer_approved_for_training:
            bucket["approved_count"] += 1

    skill_stats = []
    for b in by_skill.values():
        b["avg_latency_ms"] = int(b["_sum_lat"] / b["runs"]) if b["runs"] else 0
        del b["_sum_lat"]
        skill_stats.append(b)

    return {
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
        "app_version": settings.APP_VERSION,
        "rule_pack_version": settings.RULE_PACK_VERSION,
        "total_events": total,
        "avg_latency_ms": avg_latency,
        "approved_for_training_count": approved,
        "officer_edited_count": edited,
        "by_provider": by_provider,
        "by_skill": skill_stats,
        "pii_guarantee": "Zero PII stored: only station_hash, skill_key, provider, latency_ms, and rule counts.",
    }


async def export_telemetry_csv(db: AsyncSession) -> str:
    rows = (
        await db.execute(select(AgentTelemetryEvent).order_by(AgentTelemetryEvent.created_at.desc()))
    ).scalars().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "event_id",
        "created_at",
        "station_hash",
        "deployment_mode",
        "skill_key",
        "ai_provider",
        "model_used",
        "latency_ms",
        "rules_applied",
        "exemplars_recalled",
        "officer_edited",
        "officer_approved_for_training",
        "status",
        "error_code",
        "app_version",
        "rule_pack_version",
    ])
    for r in rows:
        writer.writerow([
            str(r.event_id),
            r.created_at.isoformat() if r.created_at else "",
            r.station_hash,
            r.deployment_mode,
            r.skill_key,
            r.ai_provider,
            r.model_used,
            r.latency_ms,
            r.rules_applied,
            r.exemplars_recalled,
            r.officer_edited,
            r.officer_approved_for_training,
            r.status,
            r.error_code or "",
            r.app_version,
            r.rule_pack_version,
        ])
    return buf.getvalue()
