import uuid
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from controllers.controller import extract_owner_id
from models.models import LearnedRule, TrainingExample
from services.agent_engine import case_diary_agent
from services.seed_knowledge import SKILL_CATALOG
from services.telemetry_service import record_agent_event
from services.training_engine import (
    build_ollama_modelfile,
    export_training_jsonl,
    get_training_overview,
    learn_from_approved_draft,
    learn_from_document,
    retrieve_skill_context,
)
from utils.db import get_db
from utils.security import get_current_user


training_router = APIRouter(prefix="/api/training", tags=["Agent Training Studio"])
VALID_SKILLS = {s["key"] for s in SKILL_CATALOG}


class RuleCreateIn(BaseModel):
    skill_key: str
    category: str = "FORMAT"
    rule_text: str
    priority: int = 10


class RuleUpdateIn(BaseModel):
    rule_text: Optional[str] = None
    category: Optional[str] = None
    priority: Optional[int] = None
    is_active: Optional[bool] = None


class LearnFromDraftIn(BaseModel):
    skill_key: str
    title: str
    input_summary: str
    approved_output: str
    diary_id: Optional[str] = None


class TestSkillIn(BaseModel):
    skill_key: str
    test_input: str


@training_router.get("/overview")
async def training_overview(db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    return await get_training_overview(db, owner_id=extract_owner_id(user))


@training_router.post("/upload")
async def upload_training_sample(
    skill_key: str = Form(...),
    title: str = Form("Case Sample"),
    raw_text: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if skill_key not in VALID_SKILLS:
        raise HTTPException(status_code=400, detail="Invalid skill_key.")
    content_bytes = await file.read() if file is not None else None
    filename = file.filename if file is not None else None
    if not content_bytes and not (raw_text or "").strip():
        raise HTTPException(status_code=400, detail="Please upload a file or paste sample text.")

    res = await learn_from_document(
        db=db,
        skill_key=skill_key,
        title=title,
        filename=filename,
        content_bytes=content_bytes,
        raw_text=raw_text,
        owner_id=extract_owner_id(user),
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to process sample."))
    return res


@training_router.post("/learn-from-draft")
async def learn_from_draft(
    body: LearnFromDraftIn, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    if body.skill_key not in VALID_SKILLS:
        raise HTTPException(status_code=400, detail="Invalid skill_key.")
    res = await learn_from_approved_draft(
        db=db,
        skill_key=body.skill_key,
        title=body.title,
        input_summary=body.input_summary,
        approved_output=body.approved_output,
        diary_id=body.diary_id,
        owner_id=extract_owner_id(user),
    )
    await record_agent_event(
        db,
        station_name=user.get("station"),
        skill_key=body.skill_key,
        ai_provider="officer_feedback",
        model_used="training-feedback",
        latency_ms=0,
        officer_approved_for_training=True,
    )
    return res


@training_router.get("/rules")
async def list_rules(
    skill_key: Optional[str] = None, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    owner_id = extract_owner_id(user)
    q = select(LearnedRule)
    if skill_key:
        q = q.where(LearnedRule.skill_key == skill_key)
    if owner_id:
        q = q.where(or_(LearnedRule.owner_id == None, LearnedRule.owner_id == owner_id))
    rows = (await db.execute(q.order_by(LearnedRule.skill_key, LearnedRule.priority, LearnedRule.created_at.desc()))).scalars().all()
    return [
        {
            "rule_id": str(r.rule_id),
            "skill_key": r.skill_key,
            "category": r.category,
            "rule_text": r.rule_text,
            "priority": r.priority,
            "is_active": r.is_active,
        }
        for r in rows
    ]


@training_router.post("/rules")
async def create_rule(body: RuleCreateIn, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    if body.skill_key not in VALID_SKILLS:
        raise HTTPException(status_code=400, detail="Invalid skill_key.")
    rule = LearnedRule(**body.model_dump(), owner_id=extract_owner_id(user), is_active=True)
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return {"rule_id": str(rule.rule_id), "skill_key": rule.skill_key, "category": rule.category, "rule_text": rule.rule_text, "is_active": rule.is_active}


@training_router.patch("/rules/{rule_id}")
async def update_rule(rule_id: str, body: RuleUpdateIn, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    rule = await db.get(LearnedRule, uuid.UUID(rule_id))
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    await db.commit()
    return {"rule_id": str(rule.rule_id), "is_active": rule.is_active, "rule_text": rule.rule_text}


@training_router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    rule = await db.get(LearnedRule, uuid.UUID(rule_id))
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    await db.delete(rule)
    await db.commit()
    return {"deleted": True}


@training_router.get("/examples")
async def list_examples(
    skill_key: Optional[str] = None, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    owner_id = extract_owner_id(user)
    q = select(TrainingExample)
    if skill_key:
        q = q.where(TrainingExample.skill_key == skill_key)
    if owner_id:
        q = q.where(or_(TrainingExample.owner_id == None, TrainingExample.owner_id == owner_id))
    rows = (await db.execute(q.order_by(TrainingExample.is_seed.asc(), TrainingExample.created_at.desc()))).scalars().all()
    return [
        {
            "example_id": str(e.example_id),
            "skill_key": e.skill_key,
            "title": e.title,
            "raw_input": e.raw_input,
            "ideal_output": e.ideal_output,
            "is_seed": e.is_seed,
        }
        for e in rows
    ]


@training_router.delete("/examples/{example_id}")
async def delete_example(example_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    ex = await db.get(TrainingExample, uuid.UUID(example_id))
    if not ex:
        raise HTTPException(status_code=404, detail="Example not found.")
    await db.delete(ex)
    await db.commit()
    return {"deleted": True}


@training_router.post("/test-skill")
async def test_skill(body: TestSkillIn, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)):
    if body.skill_key not in VALID_SKILLS:
        raise HTTPException(status_code=400, detail="Invalid skill_key.")
    owner_id = extract_owner_id(user)
    ctx = await retrieve_skill_context(db, body.skill_key, body.test_input, top_k=2, owner_id=owner_id)
    if body.skill_key == "fir_analysis":
        res = await case_diary_agent.analyze_fir(
            db=db, raw_text=body.test_input, filename="test_bench", station_name=user.get("station"), owner_id=owner_id
        )
        return {"context_recalled": ctx, "output": res}
    return {
        "context_recalled": ctx,
        "output": {
            "preview_note": f"Recalled {len(ctx['rules'])} active rule(s) and {len(ctx['examples'])} exemplar(s) for '{body.skill_key}'.",
            "applied_rules": [r["rule_text"] for r in ctx["rules"]],
            "top_exemplar_titles": [e["title"] for e in ctx["examples"]],
        },
    }


@training_router.get("/export-jsonl")
async def download_jsonl(
    skill_key: Optional[str] = None, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    jsonl = await export_training_jsonl(db, skill_key=skill_key, owner_id=extract_owner_id(user))
    return PlainTextResponse(
        content=jsonl,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": "attachment; filename=case_diary_training.jsonl"},
    )


@training_router.get("/export-modelfile")
async def download_modelfile(
    base_model: Optional[str] = None, db: AsyncSession = Depends(get_db), user: dict = Depends(get_current_user)
):
    modelfile = await build_ollama_modelfile(db, base_model=base_model)
    return PlainTextResponse(
        content=modelfile,
        media_type="text/plain",
        headers={"Content-Disposition": "attachment; filename=Modelfile"},
    )
