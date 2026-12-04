"""Auth-scoped 7-Stage Case Diary Agent workspace endpoints for Web UI & Flutter."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from controllers.controller import extract_owner_id
from models.models import AppSetting, Case, CaseDiary, SeizureRecord, StatementRecord
from services.agent_doc_generator import (
    build_case_diary_docx,
    build_seizure_list_docx,
    build_statement_docx,
    build_wbp39_chargesheet_docx,
)
from services.agent_engine import _custody_snapshots, case_diary_agent
from services.document_parser import extract_documents_from_uploads, extract_text_from_upload
from services.license_service import get_active_station_license
from services.ollama_client import ollama_client
from services.training_engine import get_runtime_settings, get_training_overview
from utils.db import get_db
from utils.roman import calculate_sha256, format_indian_date, int_to_roman, normalize_fir_number
from utils.security import get_current_user
from utils.settings import settings


agent_workspace_router = APIRouter(prefix="/api", tags=["Agent Workspace"])


class AgentCaseCreate(BaseModel):
    crime_number: str
    fir_number: str
    fir_reg_no: Optional[str] = None
    fir_date: Optional[str] = None
    fir_time: Optional[str] = None
    police_station: str = "CYBER CRIME P.S"
    district: str = "JHARGRAM P D"
    legal_code: str = "BNSS_2023"
    gde_reference: Optional[str] = None
    place_of_occurrence: Optional[str] = None
    complainant_name: str
    complainant_father: Optional[str] = None
    complainant_phone: Optional[str] = None
    complainant_address: Optional[str] = None
    offense_sections: List[str] = Field(default_factory=list)
    added_sections: List[str] = Field(default_factory=list)
    accused_profiles: List[Dict[str, Any]] = Field(default_factory=list)
    witness_registry: List[Dict[str, Any]] = Field(default_factory=list)
    financial_artifacts: Dict[str, Any] = Field(default_factory=dict)
    fir_particulars: Optional[Dict[str, Any]] = None
    complaint_summary: Optional[str] = None
    io_name: str = "SI Investigation Officer"
    oc_name: Optional[str] = None
    auto_draft_first_cd: bool = True


class ManualDiaryEntryIn(BaseModel):
    time: str = "12:00 hrs"
    place: Optional[str] = None
    synopsis: str
    particulars: str
    attachment: Optional[str] = None


class ManualDiaryRequest(BaseModel):
    mode: str = "same_day_append"  # same_day_append | new_cd
    target_diary_id: Optional[str] = None
    entry_date: Optional[date] = None
    place_of_entry: Optional[str] = None
    closing_time: Optional[str] = None
    entries: List[ManualDiaryEntryIn]


class AgentCaseUpdate(BaseModel):
    case_status: Optional[str] = None
    legal_code: Optional[str] = None
    offense_sections: Optional[List[str]] = None
    added_sections: Optional[List[str]] = None
    accused_profiles: Optional[List[Dict[str, Any]]] = None
    witness_registry: Optional[List[Dict[str, Any]]] = None
    financial_artifacts: Optional[Dict[str, Any]] = None
    complaint_summary: Optional[str] = None
    io_name: Optional[str] = None
    oc_name: Optional[str] = None


class FirstCDRequest(BaseModel):
    entry_date: Optional[date] = None
    extra_notes: str = ""
    place_of_entry: Optional[str] = None


class NilCDRequest(BaseModel):
    entry_date: Optional[date] = None
    nil_scenario: str = "AWAITING_REPORTS"
    custom_details: str = ""
    place_of_entry: Optional[str] = None


class DiaryUpdateRequest(BaseModel):
    entry_date: Optional[date] = None
    place_of_entry: Optional[str] = None
    entries: Optional[List[Dict[str, Any]]] = None
    investigation_summary: Optional[str] = None
    action_taken: Optional[str] = None
    attachments: Optional[List[str]] = None
    is_locked: Optional[bool] = None


class SeizureItemIn(BaseModel):
    sl_no: int = 1
    description: str
    estimated_value: Optional[str] = "NA"
    imei_or_id: Optional[str] = None
    remarks: Optional[str] = None


class SeizureWitnessIn(BaseModel):
    name: str
    father_name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None


class SeizureGenerateRequest(BaseModel):
    seizure_date: Optional[str] = None
    seizure_time: str = "14:30 hrs"
    place_of_seizure: str
    seized_from_name: str
    seized_from_details: Optional[str] = None
    pr_reg_no: Optional[str] = None
    items: List[SeizureItemIn]
    witnesses: List[SeizureWitnessIn] = Field(default_factory=list)
    seizing_officer: Optional[str] = None
    videography_ref: Optional[str] = None
    raw_notes: str = ""
    also_draft_cd: bool = True


class StatementGenerateRequest(BaseModel):
    person_name: str
    person_role: str = "WITNESS"
    father_name: Optional[str] = None
    age: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    language: str = "en"
    statement_date: Optional[str] = None
    camp_location: Optional[str] = None
    raw_notes: str
    also_draft_cd: bool = True


class SettingsUpdateRequest(BaseModel):
    ollama_host: Optional[str] = None
    ollama_model: Optional[str] = None
    ollama_vision_model: Optional[str] = None
    default_legal_code: Optional[str] = None
    default_police_station: Optional[str] = None
    default_district: Optional[str] = None
    default_io_name: Optional[str] = None


def _parse_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(val.strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


async def _owned_case(case_id: str, db: AsyncSession, owner_id: Optional[str]) -> Case:
    try:
        cid = uuid.UUID(str(case_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid case ID.")
    stmt = select(Case).where(Case.case_id == cid)
    if owner_id:
        stmt = stmt.where(Case.owner_id == owner_id)
    case_obj = (await db.execute(stmt)).scalar_one_or_none()
    if not case_obj:
        raise HTTPException(status_code=404, detail="Case not found or access denied.")
    return case_obj


def _serialize_case(c: Case) -> Dict[str, Any]:
    return {
        "case_id": str(c.case_id),
        "crime_number": c.crime_number,
        "fir_number": c.fir_number,
        "fir_reg_no": c.fir_reg_no,
        "fir_date": format_indian_date(c.complaint_date) if c.complaint_date else "",
        "fir_time": c.fir_time,
        "police_station": c.police_station or "",
        "district": c.district or "",
        "legal_code": c.legal_code or "BNSS_2023",
        "gde_reference": c.gde_reference,
        "place_of_occurrence": c.place_of_occurrence,
        "complainant_name": c.complainant_name,
        "complainant_father": c.complainant_father,
        "complainant_phone": c.complainant_phone,
        "complainant_address": c.complainant_address,
        "offense_sections": c.offense_sections or [],
        "added_sections": c.added_sections or [],
        "accused_profiles": c.accused_profiles or [],
        "witness_registry": c.witness_registry or [],
        "financial_artifacts": c.financial_artifacts or {},
        "complaint_summary": c.complaint_summary,
        "io_name": c.io_name or "",
        "oc_name": c.oc_name,
        "case_status": c.case_status,
        "compiled_chargesheet": c.compiled_chargesheet,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def _serialize_diary(d: CaseDiary, fallback_idx: int = 1) -> Dict[str, Any]:
    cd_int = d.cd_number_int or fallback_idx
    cd_rom = d.cd_number_roman or int_to_roman(cd_int)
    entries = d.entries or [
        {
            "sl_no": "I",
            "time": d.diary_entry_time or "12:00 hrs",
            "place": d.place_of_entry or "",
            "synopsis": d.action_taken,
            "particulars": d.investigation_summary,
        }
    ]
    return {
        "diary_id": str(d.diary_id),
        "case_id": str(d.case_id),
        "cd_number_int": cd_int,
        "cd_number_roman": cd_rom,
        "cd_type": d.cd_type or "SUBSEQUENT_CD",
        "entry_date": d.entry_date.isoformat() if d.entry_date else "",
        "place_of_entry": d.place_of_entry or "",
        "sections_snapshot": d.sections_snapshot or [],
        "arrested_accused": d.arrested_accused or "NIL",
        "bailed_accused": d.bailed_accused or "NIL",
        "at_large_accused": d.at_large_accused or "NIL",
        "entries": entries,
        "investigation_summary": d.investigation_summary,
        "action_taken": d.action_taken,
        "tech_artifacts_obtained": d.tech_artifacts_obtained or {},
        "attachments": d.attachments or [],
        "agent_trace": d.agent_trace or {},
        "entry_hash": d.entry_hash,
        "prev_hash": d.prev_hash or "GENESIS",
        "is_locked": d.is_locked,
        "is_trained": d.is_trained,
    }


async def _save_diary(case: Case, draft: Dict[str, Any], db: AsyncSession) -> CaseDiary:
    prev_cd = (
        await db.execute(
            select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.desc())
        )
    ).scalars().first()
    prev_hash = prev_cd.entry_hash if prev_cd else "GENESIS"
    entry_hash = calculate_sha256(
        f"{case.case_id}:{draft['cd_number_int']}:{draft['investigation_summary']}:{draft['action_taken']}:{prev_hash}"
    )
    diary = CaseDiary(
        case_id=case.case_id,
        cd_number_int=draft["cd_number_int"],
        cd_number_roman=draft["cd_number_roman"],
        cd_type=draft["cd_type"],
        entry_date=draft["entry_date"],
        place_of_entry=draft["place_of_entry"],
        sections_snapshot=draft["sections_snapshot"],
        arrested_accused=draft["arrested_accused"],
        bailed_accused=draft["bailed_accused"],
        at_large_accused=draft["at_large_accused"],
        entries=draft["entries"],
        investigation_summary=draft["investigation_summary"],
        action_taken=draft["action_taken"],
        tech_artifacts_obtained=draft.get("tech_artifacts_obtained") or {},
        attachments=draft.get("attachments") or [],
        agent_trace=draft.get("agent_trace") or {},
        entry_hash=entry_hash,
        prev_hash=prev_hash,
    )
    db.add(diary)
    await db.commit()
    await db.refresh(diary)
    return diary


@agent_workspace_router.get("/system/version")
async def system_version():
    return {
        "app_version": settings.APP_VERSION,
        "rule_pack_version": settings.RULE_PACK_VERSION,
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
        "cloud_ai_blocked": settings.DEPLOYMENT_MODE.upper() == "STATION_OFFLINE",
    }


@agent_workspace_router.get("/dashboard/stats")
async def dashboard_stats(
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    q = select(Case).order_by(Case.created_at.desc())
    if owner_id:
        q = q.where(Case.owner_id == owner_id)
    cases = (await db.execute(q)).scalars().all()
    case_ids = [c.case_id for c in cases]

    diary_map, seizure_map, stmt_map = {}, {}, {}
    if case_ids:
        diary_map = dict((await db.execute(select(CaseDiary.case_id, func.count(CaseDiary.diary_id)).where(CaseDiary.case_id.in_(case_ids)).group_by(CaseDiary.case_id))).all())
        seizure_map = dict((await db.execute(select(SeizureRecord.case_id, func.count(SeizureRecord.seizure_id)).where(SeizureRecord.case_id.in_(case_ids)).group_by(SeizureRecord.case_id))).all())
        stmt_map = dict((await db.execute(select(StatementRecord.case_id, func.count(StatementRecord.statement_id)).where(StatementRecord.case_id.in_(case_ids)).group_by(StatementRecord.case_id))).all())

    training = await get_training_overview(db, owner_id=owner_id)
    cfg = await get_runtime_settings(db)
    ollama = await ollama_client.check_health(cfg["ollama_host"])
    lic = await get_active_station_license(db)

    enriched = []
    for c in cases:
        enriched.append({
            "case_id": str(c.case_id),
            "crime_number": c.crime_number,
            "fir_number": c.fir_number,
            "fir_date": format_indian_date(c.complaint_date) if c.complaint_date else "",
            "police_station": c.police_station or "",
            "complainant_name": c.complainant_name,
            "offense_sections": (c.offense_sections or []) + (c.added_sections or []),
            "case_status": c.case_status,
            "legal_code": c.legal_code or "BNSS_2023",
            "io_name": c.io_name or "",
            "diary_count": diary_map.get(c.case_id, 0),
            "seizure_count": seizure_map.get(c.case_id, 0),
            "statement_count": stmt_map.get(c.case_id, 0),
            "has_chargesheet": bool(c.compiled_chargesheet),
        })

    return {
        "total_cases": len(cases),
        "active_cases": sum(1 for c in cases if c.case_status == "ACTIVE"),
        "chargesheeted_cases": sum(1 for c in cases if c.case_status == "CHARGESHEETED" or c.compiled_chargesheet),
        "total_diaries": sum(diary_map.values()),
        "total_seizures": sum(seizure_map.values()),
        "total_statements": sum(stmt_map.values()),
        "training_overview": training,
        "ollama_status": ollama,
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
        "station_license": {
            "active": bool(lic),
            "station_name": lic.station_name if lic else None,
            "plan_tier": lic.plan_tier if lic else None,
            "expires_at": lic.expires_at.isoformat() if lic else None,
        },
        "cases": enriched,
    }


@agent_workspace_router.post("/cases/scan-fir")
async def scan_fir_agent(
    file: Optional[UploadFile] = File(None),
    raw_text: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    cfg = await get_runtime_settings(db)
    text_data = (raw_text or "").strip()
    filename = "pasted_fir.txt"
    image_b64 = None
    parse_notes: List[str] = []

    if file is not None:
        filename = file.filename or "fir_upload"
        content = await file.read()
        parsed = await extract_text_from_upload(
            filename=filename,
            content_bytes=content,
            ollama_client=ollama_client,
            ollama_host=cfg["ollama_host"],
            vision_model=cfg["ollama_vision_model"],
        )
        if parsed["text"]:
            text_data = parsed["text"]
        image_b64 = parsed.get("image_base64")
        parse_notes = parsed.get("notes", [])

    result = await case_diary_agent.analyze_fir(
        db=db,
        raw_text=text_data,
        filename=filename,
        image_b64=image_b64,
        station_name=user.get("station"),
        owner_id=extract_owner_id(user),
    )
    result["parse_notes"] = parse_notes
    return result


@agent_workspace_router.post("/cases")
async def create_case_agent(
    body: AgentCaseCreate,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    existing = (await db.execute(select(Case).where(Case.crime_number == body.crime_number))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail="Crime number already exists.")

    fin = dict(body.financial_artifacts or {})
    if body.fir_particulars:
        fin["_fir_particulars"] = body.fir_particulars

    new_case = Case(
        owner_id=owner_id,
        crime_number=body.crime_number,
        fir_number=normalize_fir_number(body.fir_number),
        fir_reg_no=body.fir_reg_no,
        complaint_date=_parse_date(body.fir_date) or date.today(),
        fir_time=body.fir_time,
        police_station=body.police_station or user.get("station") or "CYBER CRIME P.S",
        district=body.district,
        legal_code=body.legal_code,
        gde_reference=body.gde_reference,
        place_of_occurrence=body.place_of_occurrence,
        complainant_name=body.complainant_name,
        complainant_father=body.complainant_father,
        complainant_phone=body.complainant_phone,
        complainant_address=body.complainant_address,
        offense_sections=body.offense_sections,
        added_sections=body.added_sections,
        accused_profiles=body.accused_profiles,
        witness_registry=body.witness_registry,
        financial_artifacts=fin,
        stolen_property_value=fin.get("defrauded_amount"),
        complaint_summary=body.complaint_summary,
        io_name=body.io_name or user.get("name") or "SI Investigation Officer",
        oc_name=body.oc_name,
    )
    db.add(new_case)
    await db.commit()
    await db.refresh(new_case)

    first_cd = None
    if body.auto_draft_first_cd:
        draft = await case_diary_agent.draft_first_cd(db=db, case=new_case, owner_id=owner_id)
        first_cd = await _save_diary(new_case, draft, db)

    return {
        "status": "Case lodged successfully",
        "case": _serialize_case(new_case),
        "first_cd": str(first_cd.diary_id) if first_cd else None,
        "first_cd_roman": first_cd.cd_number_roman if first_cd else None,
    }


@agent_workspace_router.get("/cases/{case_id}")
async def get_case_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    return _serialize_case(c)


@agent_workspace_router.patch("/cases/{case_id}")
async def update_case_agent(
    case_id: str,
    body: AgentCaseUpdate,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    await db.commit()
    await db.refresh(c)
    return _serialize_case(c)


@agent_workspace_router.get("/cases/{case_id}/diaries")
async def list_diaries_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    res = await db.execute(select(CaseDiary).where(CaseDiary.case_id == c.case_id).order_by(CaseDiary.cd_number_int.asc(), CaseDiary.entry_timestamp.asc()))
    return [_serialize_diary(d, i + 1) for i, d in enumerate(res.scalars().all())]


@agent_workspace_router.post("/cases/{case_id}/diaries/generate-first")
async def gen_first_cd(
    case_id: str,
    body: FirstCDRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    draft = await case_diary_agent.draft_first_cd(
        db=db, case=c, extra_notes=body.extra_notes, entry_date=body.entry_date, place_of_entry=body.place_of_entry, owner_id=owner_id
    )
    saved = await _save_diary(c, draft, db)
    return _serialize_diary(saved)


@agent_workspace_router.post("/cases/{case_id}/diaries/generate-next")
async def gen_next_cd(
    case_id: str,
    raw_notes: str = Form(""),
    entry_date: Optional[str] = Form(None),
    entry_time: Optional[str] = Form(None),
    closing_time: Optional[str] = Form(None),
    place_of_entry: Optional[str] = Form(None),
    target_mode: str = Form("auto"),
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    cfg = await get_runtime_settings(db)

    upload_pairs: list[tuple[str, bytes]] = []
    for up in ([file] if file is not None else []) + (files or []):
        if up is not None:
            content = await up.read()
            if content:
                upload_pairs.append((up.filename or "investigation_doc", content))

    parsed_docs = (
        await extract_documents_from_uploads(
            files=upload_pairs,
            ollama_client=ollama_client,
            ollama_host=cfg["ollama_host"],
            vision_model=cfg["ollama_vision_model"],
        )
        if upload_pairs
        else []
    )

    draft = await case_diary_agent.draft_subsequent_cd_batch(
        db=db,
        case=c,
        documents=parsed_docs,
        raw_notes=raw_notes,
        entry_date=_parse_date(entry_date),
        entry_time=entry_time,
        closing_time=closing_time,
        place_of_entry=place_of_entry,
        target_mode=target_mode,
        owner_id=owner_id,
    )

    if draft.get("append_to_diary_id"):
        target_diary = await db.get(CaseDiary, uuid.UUID(draft["append_to_diary_id"]))
        if not target_diary or target_diary.case_id != c.case_id:
            raise HTTPException(status_code=404, detail="Target diary not found.")
        target_diary.entries = draft["entries"]
        target_diary.attachments = draft["attachments"]
        target_diary.sections_snapshot = draft["sections_snapshot"]
        target_diary.investigation_summary = f"{target_diary.investigation_summary}\n\n{draft['investigation_summary']}".strip()[:8000]
        target_diary.action_taken = draft["action_taken"][:1000]
        target_diary.tech_artifacts_obtained = {**(target_diary.tech_artifacts_obtained or {}), **(draft.get("tech_artifacts_obtained") or {})}
        target_diary.agent_trace = draft.get("agent_trace") or target_diary.agent_trace
        target_diary.entry_hash = calculate_sha256(
            f"{target_diary.case_id}:{target_diary.cd_number_int}:{target_diary.investigation_summary}:{target_diary.action_taken}:{target_diary.prev_hash}"
        )
        await db.commit()
        await db.refresh(target_diary)
        return {
            **_serialize_diary(target_diary),
            "merge_action": "appended_same_day",
            "docs_processed": draft.get("docs_processed", len(parsed_docs)),
        }

    saved = await _save_diary(c, draft, db)
    return {
        **_serialize_diary(saved),
        "merge_action": "created_new_cd",
        "docs_processed": draft.get("docs_processed", len(parsed_docs)),
    }


@agent_workspace_router.post("/cases/{case_id}/diaries/manual")
async def create_manual_diary(
    case_id: str,
    body: ManualDiaryRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    if not body.entries:
        raise HTTPException(status_code=400, detail="Provide at least one manual diary entry.")

    draft = await case_diary_agent.build_manual_cd_draft(
        db=db,
        case=c,
        manual_entries=[e.model_dump() for e in body.entries],
        mode=body.mode,
        target_diary_id=body.target_diary_id,
        entry_date=body.entry_date,
        place_of_entry=body.place_of_entry,
        closing_time=body.closing_time,
    )

    if draft.get("append_to_diary_id"):
        target_diary = await db.get(CaseDiary, uuid.UUID(draft["append_to_diary_id"]))
        if not target_diary or target_diary.case_id != c.case_id:
            raise HTTPException(status_code=404, detail="Target diary not found.")
        target_diary.entries = draft["entries"]
        target_diary.attachments = draft["attachments"]
        target_diary.investigation_summary = f"{target_diary.investigation_summary}\n\n{draft['investigation_summary']}".strip()[:8000]
        target_diary.action_taken = draft["action_taken"][:1000]
        target_diary.entry_hash = calculate_sha256(
            f"{target_diary.case_id}:{target_diary.cd_number_int}:{target_diary.investigation_summary}:{target_diary.action_taken}:{target_diary.prev_hash}"
        )
        await db.commit()
        await db.refresh(target_diary)
        return {**_serialize_diary(target_diary), "merge_action": "appended_same_day"}

    saved = await _save_diary(c, draft, db)
    return {**_serialize_diary(saved), "merge_action": "created_new_cd"}


@agent_workspace_router.post("/cases/{case_id}/diaries/generate-nil")
async def gen_nil_cd(
    case_id: str,
    body: NilCDRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    draft = await case_diary_agent.draft_nil_progress_cd(
        db=db,
        case=c,
        nil_scenario=body.nil_scenario,
        custom_details=body.custom_details,
        entry_date=body.entry_date,
        place_of_entry=body.place_of_entry,
        owner_id=owner_id,
    )
    saved = await _save_diary(c, draft, db)
    return _serialize_diary(saved)


@agent_workspace_router.patch("/cases/{case_id}/diaries/{diary_id}")
async def update_diary_agent(
    case_id: str,
    diary_id: str,
    body: DiaryUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    diary = await db.get(CaseDiary, uuid.UUID(diary_id))
    if not diary or diary.case_id != c.case_id:
        raise HTTPException(status_code=404, detail="Case diary not found.")
    if diary.is_locked and body.is_locked is not False:
        raise HTTPException(status_code=400, detail="Diary is locked. Unlock first.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(diary, k, v)
    diary.entry_hash = calculate_sha256(
        f"{diary.case_id}:{diary.cd_number_int}:{diary.investigation_summary}:{diary.action_taken}:{diary.prev_hash}"
    )
    await db.commit()
    await db.refresh(diary)
    return _serialize_diary(diary)


@agent_workspace_router.get("/cases/{case_id}/diaries/export-all")
async def export_all_diaries_agent(
    case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    diaries = (await db.execute(select(CaseDiary).where(CaseDiary.case_id == c.case_id).order_by(CaseDiary.cd_number_int.asc()))).scalars().all()
    if not diaries:
        raise HTTPException(status_code=400, detail="No diaries to export.")
    path = build_case_diary_docx(c, list(diaries))
    return FileResponse(path=path, filename=f"Case_Diary_Book_{c.fir_number.replace('/', '_')}.docx", media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@agent_workspace_router.get("/cases/{case_id}/diaries/{diary_id}/export")
async def export_single_diary_agent(
    case_id: str, diary_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    diary = await db.get(CaseDiary, uuid.UUID(diary_id))
    if not diary or diary.case_id != c.case_id:
        raise HTTPException(status_code=404, detail="Diary not found.")
    path = build_case_diary_docx(c, [diary])
    return FileResponse(path=path, filename=f"CD_{diary.cd_number_roman or 'I'}_{c.fir_number.replace('/', '_')}.docx", media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@agent_workspace_router.get("/cases/{case_id}/seizures")
async def list_seizures_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    rows = (await db.execute(select(SeizureRecord).where(SeizureRecord.case_id == c.case_id).order_by(SeizureRecord.created_at.desc()))).scalars().all()
    return [
        {
            "seizure_id": str(s.seizure_id),
            "case_id": str(s.case_id),
            "seizure_date": s.seizure_date,
            "seizure_time": s.seizure_time,
            "place_of_seizure": s.place_of_seizure,
            "seized_from_name": s.seized_from_name,
            "pr_reg_no": s.pr_reg_no,
            "items": s.items,
            "witnesses": s.witnesses,
            "videography_ref": s.videography_ref,
        }
        for s in rows
    ]


@agent_workspace_router.post("/cases/{case_id}/seizures/generate")
async def generate_seizure_agent(
    case_id: str,
    body: SeizureGenerateRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    res = await case_diary_agent.draft_seizure_and_cd(db=db, case=c, req_data=body.model_dump(), owner_id=owner_id)
    linked_diary = None
    if body.also_draft_cd:
        linked_diary = await _save_diary(c, res["cd_payload"], db)

    sz = SeizureRecord(
        case_id=c.case_id,
        linked_diary_id=str(linked_diary.diary_id) if linked_diary else None,
        seizure_date=body.seizure_date or format_indian_date(date.today()),
        seizure_time=body.seizure_time,
        place_of_seizure=body.place_of_seizure,
        seized_from_name=body.seized_from_name,
        seized_from_details=body.seized_from_details,
        pr_reg_no=body.pr_reg_no,
        items=[i.model_dump() for i in body.items],
        witnesses=[w.model_dump() for w in body.witnesses],
        seizing_officer=body.seizing_officer or c.io_name or "SI Investigation Officer",
        videography_ref=body.videography_ref,
    )
    db.add(sz)
    await db.commit()
    await db.refresh(sz)
    return {
        "seizure": {"seizure_id": str(sz.seizure_id), "pr_reg_no": sz.pr_reg_no},
        "linked_cd_roman": linked_diary.cd_number_roman if linked_diary else None,
        "agent_trace": res["agent_trace"],
    }


@agent_workspace_router.get("/cases/{case_id}/seizures/{seizure_id}/export")
async def export_seizure_agent(
    case_id: str, seizure_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    sz = await db.get(SeizureRecord, uuid.UUID(seizure_id))
    if not sz or sz.case_id != c.case_id:
        raise HTTPException(status_code=404, detail="Seizure not found.")
    path = build_seizure_list_docx(c, sz)
    return FileResponse(path=path, filename=f"Seizure_{c.fir_number.replace('/', '_')}.docx", media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@agent_workspace_router.get("/cases/{case_id}/statements")
async def list_statements_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    rows = (await db.execute(select(StatementRecord).where(StatementRecord.case_id == c.case_id).order_by(StatementRecord.created_at.desc()))).scalars().all()
    return [
        {
            "statement_id": str(s.statement_id),
            "person_name": s.person_name,
            "person_role": s.person_role,
            "language": s.language,
            "statement_date": s.statement_date,
            "camp_location": s.camp_location,
            "legal_section": s.legal_section,
            "statement_text": s.statement_text,
        }
        for s in rows
    ]


@agent_workspace_router.post("/cases/{case_id}/statements/generate")
async def generate_statement_agent(
    case_id: str,
    body: StatementGenerateRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    res = await case_diary_agent.draft_statement_and_cd(db=db, case=c, req_data=body.model_dump(), owner_id=owner_id)
    linked_diary = None
    if body.also_draft_cd:
        linked_diary = await _save_diary(c, res["cd_payload"], db)
    stmt = StatementRecord(
        case_id=c.case_id,
        linked_diary_id=str(linked_diary.diary_id) if linked_diary else None,
        **res["statement_payload"],
    )
    db.add(stmt)
    await db.commit()
    await db.refresh(stmt)
    return {
        "statement": {"statement_id": str(stmt.statement_id), "person_name": stmt.person_name},
        "linked_cd_roman": linked_diary.cd_number_roman if linked_diary else None,
        "agent_trace": res["agent_trace"],
    }


@agent_workspace_router.get("/cases/{case_id}/statements/{statement_id}/export")
async def export_statement_agent(
    case_id: str, statement_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    st = await db.get(StatementRecord, uuid.UUID(statement_id))
    if not st or st.case_id != c.case_id:
        raise HTTPException(status_code=404, detail="Statement not found.")
    path = build_statement_docx(c, st)
    return FileResponse(path=path, filename=f"Statement_{st.person_name.replace(' ', '_')}.docx", media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@agent_workspace_router.get("/cases/{case_id}/chargesheet/readiness")
async def chargesheet_readiness_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    diaries = (await db.execute(select(CaseDiary).where(CaseDiary.case_id == c.case_id))).scalars().all()
    seizures = (await db.execute(select(SeizureRecord).where(SeizureRecord.case_id == c.case_id))).scalars().all()
    statements = (await db.execute(select(StatementRecord).where(StatementRecord.case_id == c.case_id))).scalars().all()
    checks = [
        {"label": "FIR & Sections Recorded", "ok": bool(c.fir_number and c.offense_sections)},
        {"label": "Case Diary No. I Lodged", "ok": any((d.cd_number_int or 1) == 1 for d in diaries)},
        {"label": f"Investigation Diaries ({len(diaries)} CDs)", "ok": len(diaries) >= 1},
        {"label": f"Seizure Memos ({len(seizures)})", "ok": len(seizures) >= 1},
        {"label": f"Recorded Statements ({len(statements)})", "ok": len(statements) >= 1},
        {"label": "Accused Status Tracked", "ok": any((a.get("status") or "").upper() != "AT_LARGE" for a in (c.accused_profiles or []))},
        {"label": "Compiled Draft Saved", "ok": bool(c.compiled_chargesheet)},
    ]
    return {"checks": checks, "readiness_pct": int(round((sum(1 for x in checks if x["ok"]) / len(checks)) * 100))}


@agent_workspace_router.post("/cases/{case_id}/chargesheet/compile")
async def compile_chargesheet_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    return await case_diary_agent.compile_chargesheet(db=db, case=c, owner_id=owner_id)


@agent_workspace_router.put("/cases/{case_id}/chargesheet")
async def save_chargesheet_agent(
    case_id: str, payload: Dict[str, Any], db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    c = await _owned_case(case_id, db, extract_owner_id(user))
    c.compiled_chargesheet = payload
    await db.commit()
    return {"saved": True, "chargesheet": c.compiled_chargesheet}


@agent_workspace_router.get("/cases/{case_id}/chargesheet/export")
async def export_chargesheet_agent(case_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    owner_id = extract_owner_id(user)
    c = await _owned_case(case_id, db, owner_id)
    cs_data = c.compiled_chargesheet
    if not cs_data:
        cs_data = (await case_diary_agent.compile_chargesheet(db=db, case=c, owner_id=owner_id))["chargesheet"]
    path = build_wbp39_chargesheet_docx(c, cs_data)
    return FileResponse(path=path, filename=f"Chargesheet_WBP39_{c.fir_number.replace('/', '_')}.docx", media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@agent_workspace_router.get("/settings")
async def get_settings_agent(db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    return await get_runtime_settings(db)


@agent_workspace_router.put("/settings")
async def update_settings_agent(
    body: SettingsUpdateRequest, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None:
            continue
        row = await db.get(AppSetting, k)
        if row:
            row.value = str(v)
        else:
            db.add(AppSetting(key=k, value=str(v)))
    await db.commit()
    return await get_runtime_settings(db)


@agent_workspace_router.get("/ollama/status")
async def ollama_status_agent(
    force: bool = True,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    cfg = await get_runtime_settings(db)
    status = await ollama_client.check_health(cfg["ollama_host"], force=force)
    return {
        **status,
        "configured_model": cfg["ollama_model"],
        "configured_vision_model": cfg["ollama_vision_model"],
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
    }
