import json
import re
from collections import Counter
from typing import Any, Dict, List, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import LearnedRule, TrainingExample, CaseDiary, AppSetting
from services.document_parser import extract_text_from_upload
from services.ollama_client import ollama_client
from services.seed_knowledge import SKILL_CATALOG
from utils.settings import settings


def _tokenize(text: str) -> Counter:
    tokens = re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower())
    return Counter(tokens)


def _similarity_score(query_tokens: Counter, doc_text: str) -> float:
    if not query_tokens or not doc_text:
        return 0.0
    doc_tokens = _tokenize(doc_text)
    if not doc_tokens:
        return 0.0
    overlap = sum((query_tokens & doc_tokens).values())
    norm = (sum(query_tokens.values()) * sum(doc_tokens.values())) ** 0.5
    return overlap / norm if norm > 0 else 0.0


async def get_runtime_settings(db: AsyncSession) -> Dict[str, str]:
    res = await db.execute(select(AppSetting))
    rows = res.scalars().all()
    cfg = {
        "ollama_host": settings.OLLAMA_HOST,
        "ollama_model": settings.OLLAMA_MODEL,
        "ollama_vision_model": settings.OLLAMA_VISION_MODEL,
        "default_legal_code": settings.DEFAULT_LEGAL_CODE,
        "default_police_station": "CYBER CRIME P.S",
        "default_district": "JHARGRAM P D",
        "default_io_name": "SI Investigation Officer",
        "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
        "app_version": settings.APP_VERSION,
        "rule_pack_version": settings.RULE_PACK_VERSION,
    }
    for row in rows:
        cfg[row.key] = row.value
    cfg["deployment_mode"] = settings.DEPLOYMENT_MODE.upper()
    return cfg


async def retrieve_skill_context(
    db: AsyncSession,
    skill_key: str,
    query_text: str = "",
    top_k: int = 2,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Recall active learned rules (global + officer-trained) and top-K matching exemplars."""
    rule_q = select(LearnedRule).where(LearnedRule.skill_key == skill_key, LearnedRule.is_active == True)
    if owner_id:
        rule_q = rule_q.where(or_(LearnedRule.owner_id == None, LearnedRule.owner_id == owner_id))
    rules = (
        await db.execute(rule_q.order_by(LearnedRule.priority.asc(), LearnedRule.created_at.desc()))
    ).scalars().all()

    ex_q = select(TrainingExample).where(TrainingExample.skill_key == skill_key, TrainingExample.is_active == True)
    if owner_id:
        ex_q = ex_q.where(or_(TrainingExample.owner_id == None, TrainingExample.owner_id == owner_id))
    examples = (
        await db.execute(ex_q.order_by(TrainingExample.is_seed.asc(), TrainingExample.created_at.desc()))
    ).scalars().all()

    q_tokens = _tokenize(query_text)
    ranked = sorted(
        examples,
        key=lambda e: (
            _similarity_score(q_tokens, f"{e.title} {e.raw_input} {e.ideal_output}"),
            0 if e.is_seed else 1,
        ),
        reverse=True,
    )
    top_examples = ranked[:top_k]

    return {
        "rules": [{"rule_id": str(r.rule_id), "category": r.category, "rule_text": r.rule_text} for r in rules],
        "examples": [
            {
                "example_id": str(e.example_id),
                "title": e.title,
                "raw_input": e.raw_input[:1200],
                "ideal_output": e.ideal_output[:2000],
                "is_seed": e.is_seed,
            }
            for e in top_examples
        ],
        "total_rules": len(rules),
        "total_examples": len(examples),
    }


def _heuristic_distill_patterns(skill_key: str, text: str) -> Dict[str, Any]:
    lower = text.lower()
    detected_rules: List[Dict[str, str]] = []
    markers = []

    if "prb form no. 43" in lower or "192 b.n.s.s" in lower or "192 bnss" in lower:
        markers.append("PRB Form No. 43 u/s 192 BNSS header")
        detected_rules.append({
            "category": "FORMAT",
            "rule_text": "Use PRB Form No. 43 (Rule 239) u/s 192 BNSS table header with Arrested / Bail / At Large status columns.",
        })
    if "duly submitted by me" in lower or "resume further investigation" in lower:
        markers.append("Mandatory RI opening clause")
        detected_rules.append({
            "category": "PHRASING",
            "rule_text": "Begin Sl No. I ('RI') with: 'In this Case CD No -[PREV] dtd-[DATE] duly submitted by me. By this time resume further investigation of this case.'",
        })
    if "by this time" in lower or "at the side noted time" in lower:
        markers.append("Standard IO time-anchor phrasing")
        detected_rules.append({
            "category": "PHRASING",
            "rule_text": "Anchor each action paragraph with 'By this time...' or 'At the side noted time...'.",
        })
    if "attached herewith this cd" in lower:
        markers.append("Attachment reference suffix")
        detected_rules.append({
            "category": "CHECKPOINT",
            "rule_text": "Explicitly state 'Copy of the [document/statement/notice] is attached herewith this CD.' whenever a record is enclosed.",
        })
    if "180 bnss" in lower or "161 crpc" in lower:
        markers.append("Statement u/s 180 BNSS / 161 CrPC signature block")
        detected_rules.append({
            "category": "FORMAT",
            "rule_text": "Format statements with 'Statement of ... recorded u/s 180 BNSS in C/W- ...' header and 'Recorded by me / Camp at ... / Date: ...' footer.",
        })
    if "w.b.p form no. 39" in lower or "193 b.n.s.s" in lower or "charge sheet" in lower:
        markers.append("W.B.P Form No. 39 17-column chargesheet")
        detected_rules.append({
            "category": "FORMAT",
            "rule_text": "Maintain W.B.P Form No. 39 columns 1-17 including seized property table (Col 11), accused profiles (Col 12), witness table (Col 14), and accused-wise evidence (Col 17).",
        })
    if "94 bnss" in lower or "63(4)(c)" in lower or "bankers' books" in lower:
        markers.append("Statutory digital/bank notice citations")
        detected_rules.append({
            "category": "LEGAL",
            "rule_text": "Cite Sec. 94 BNSS for bank/telecom requisitions along with Sec. 63(4)(C) BSA 2023 and Sec. 2A Bankers' Books Evidence Act certifications.",
        })
    if "imei" in lower or "seizure" in lower or "pr" in lower:
        markers.append("Detailed exhibit & IMEI seizure specification")
        detected_rules.append({
            "category": "CHECKPOINT",
            "rule_text": "Record make, color, IMEI, SIM ICCID/number, account number, and PS Property Regd No. for every seized item.",
        })

    if not detected_rules:
        detected_rules.append({
            "category": "FORMAT",
            "rule_text": f"Follow uploaded sample structure and tone ({len(text)} chars analyzed) for {skill_key}.",
        })

    return {
        "summary": f"Distilled {len(detected_rules)} structural rule(s) via deterministic pattern analyzer.",
        "markers": markers,
        "suggested_rules": detected_rules[:4],
    }


async def learn_from_document(
    db: AsyncSession,
    skill_key: str,
    title: str,
    filename: Optional[str],
    content_bytes: Optional[bytes] = None,
    raw_text: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = await get_runtime_settings(db)
    extracted_text = (raw_text or "").strip()
    parse_notes: List[str] = []

    if content_bytes:
        parsed = await extract_text_from_upload(
            filename=filename or "sample.txt",
            content_bytes=content_bytes,
            ollama_client=ollama_client,
            ollama_host=cfg["ollama_host"],
            vision_model=cfg["ollama_vision_model"],
        )
        if parsed["text"]:
            extracted_text = parsed["text"]
        parse_notes = parsed.get("notes", [])

    if not extracted_text:
        return {
            "success": False,
            "error": "No readable text found in the uploaded document.",
            "notes": parse_notes,
        }

    execution_mode = "rule_engine"
    distilled = None
    prompt = f"""You are a Police Case Diary Training Analyst.
Analyze this sample document for the skill '{skill_key}' and extract 2 to 4 concrete, reusable formatting, phrasing, legal-citation, or checklist rules that an AI agent must follow when drafting future documents of this type.
Do NOT include personal victim/accused PII in the rules—extract only structural/stylistic/statutory patterns.

DOCUMENT TITLE: {title}
DOCUMENT TEXT (excerpt):
{extracted_text[:6000]}

Respond ONLY with JSON:
{{
  "summary": "short 1-sentence summary of what was learned",
  "markers": ["list", "of", "detected", "sections_or_phrases"],
  "suggested_rules": [
    {{"category": "FORMAT|PHRASING|CHECKPOINT|LEGAL", "rule_text": "..."}}
  ],
  "compact_exemplar": "condensed clean template/excerpt (max 1800 chars)"
}}"""

    # Strictly use local Ollama in STATION_OFFLINE; allow Ollama-first in DEMO_CLOUD too
    ollama_res = await ollama_client.chat_json(
        messages=[{"role": "user", "content": prompt}],
        model=cfg["ollama_model"],
        host=cfg["ollama_host"],
    )
    if ollama_res and isinstance(ollama_res.get("suggested_rules"), list):
        distilled = ollama_res
        execution_mode = "ollama"
    elif settings.DEPLOYMENT_MODE.upper() == "DEMO_CLOUD" and (settings.GEMINI_API_KEY or settings.OPENAI_API_KEY):
        try:
            from services.ai_provider import generate_text_sync_with_fallback
            from fastapi.concurrency import run_in_threadpool

            def _gem_call() -> str:
                from google import genai
                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                resp = client.models.generate_content(
                    model=settings.GEMINI_MODEL,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
                return resp.text or "{}"

            raw_ai, used_prov = await run_in_threadpool(generate_text_sync_with_fallback, _gem_call, prompt)
            parsed_ai = json.loads(raw_ai)
            if isinstance(parsed_ai.get("suggested_rules"), list):
                distilled = parsed_ai
                execution_mode = used_prov
        except Exception:
            distilled = None

    if not distilled:
        distilled = _heuristic_distill_patterns(skill_key, extracted_text)

    ideal_out = distilled.get("compact_exemplar") or extracted_text[:3000]
    example = TrainingExample(
        skill_key=skill_key,
        owner_id=owner_id,
        title=title or (filename or "Uploaded Sample"),
        source_filename=filename,
        raw_input=f"Trained from document: {filename or title}\n\n{extracted_text[:1800]}",
        ideal_output=ideal_out[:4000],
        extracted_patterns={"markers": distilled.get("markers", []), "mode": execution_mode},
        is_active=True,
        is_seed=False,
    )
    db.add(example)
    await db.flush()

    existing_rules_res = await db.execute(
        select(LearnedRule.rule_text).where(LearnedRule.skill_key == skill_key)
    )
    existing_texts = {r.strip().lower() for r in existing_rules_res.scalars().all()}

    added_rules = []
    for item in distilled.get("suggested_rules", []):
        r_text = (item.get("rule_text") or "").strip()
        if not r_text or r_text.lower() in existing_texts:
            continue
        cat = (item.get("category") or "FORMAT").upper()
        if cat not in ("FORMAT", "PHRASING", "CHECKPOINT", "LEGAL"):
            cat = "FORMAT"
        rule = LearnedRule(
            skill_key=skill_key,
            owner_id=owner_id,
            category=cat,
            rule_text=r_text,
            priority=5,
            source_example_id=str(example.example_id),
            is_active=True,
        )
        db.add(rule)
        existing_texts.add(r_text.lower())
        added_rules.append({"category": cat, "rule_text": r_text})

    await db.commit()
    await db.refresh(example)

    return {
        "success": True,
        "execution_mode": execution_mode,
        "example_id": str(example.example_id),
        "summary": distilled.get("summary", "Sample added to agent memory."),
        "markers": distilled.get("markers", []),
        "added_rules": added_rules,
        "notes": parse_notes,
    }


async def learn_from_approved_draft(
    db: AsyncSession,
    skill_key: str,
    title: str,
    input_summary: str,
    approved_output: str,
    diary_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    example = TrainingExample(
        skill_key=skill_key,
        owner_id=owner_id,
        title=title,
        source_filename="approved_case_draft",
        raw_input=input_summary[:2500],
        ideal_output=approved_output[:4500],
        extracted_patterns={"source": "officer_approved_feedback"},
        is_active=True,
        is_seed=False,
    )
    db.add(example)
    if diary_id:
        import uuid
        try:
            d_uuid = uuid.UUID(str(diary_id))
            diary = await db.get(CaseDiary, d_uuid)
            if diary:
                diary.is_trained = True
        except ValueError:
            pass
    await db.commit()
    await db.refresh(example)
    return {"success": True, "example_id": str(example.example_id), "title": example.title}


async def get_training_overview(db: AsyncSession, owner_id: Optional[str] = None) -> Dict[str, Any]:
    rule_q = select(LearnedRule)
    ex_q = select(TrainingExample)
    if owner_id:
        rule_q = rule_q.where(or_(LearnedRule.owner_id == None, LearnedRule.owner_id == owner_id))
        ex_q = ex_q.where(or_(TrainingExample.owner_id == None, TrainingExample.owner_id == owner_id))

    rules = (await db.execute(rule_q)).scalars().all()
    examples = (await db.execute(ex_q)).scalars().all()

    skills_summary = []
    for meta in SKILL_CATALOG:
        sk = meta["key"]
        sk_rules = [r for r in rules if r.skill_key == sk]
        active_rules = [r for r in sk_rules if r.is_active]
        sk_examples = [e for e in examples if e.skill_key == sk and e.is_active]
        custom_examples = [e for e in sk_examples if not e.is_seed]
        readiness = min(100, 45 + len(active_rules) * 7 + len(custom_examples) * 10 + (10 if sk_examples else 0))
        skills_summary.append({
            **meta,
            "active_rules_count": len(active_rules),
            "total_rules_count": len(sk_rules),
            "examples_count": len(sk_examples),
            "custom_examples_count": len(custom_examples),
            "readiness_pct": readiness,
        })

    return {
        "skills": skills_summary,
        "total_rules": len(rules),
        "total_examples": len(examples),
        "custom_examples": sum(1 for e in examples if not e.is_seed),
    }


async def export_training_jsonl(
    db: AsyncSession,
    skill_key: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> str:
    q = select(TrainingExample).where(TrainingExample.is_active == True)
    if skill_key:
        q = q.where(TrainingExample.skill_key == skill_key)
    if owner_id:
        q = q.where(or_(TrainingExample.owner_id == None, TrainingExample.owner_id == owner_id))
    examples = (await db.execute(q.order_by(TrainingExample.created_at.asc()))).scalars().all()
    rules = (await db.execute(select(LearnedRule).where(LearnedRule.is_active == True))).scalars().all()

    lines = []
    for ex in examples:
        sk_rules = [f"- [{r.category}] {r.rule_text}" for r in rules if r.skill_key == ex.skill_key]
        sys_prompt = (
            f"You are an Indian Police Case Diary & Chargesheet Agent trained on skill '{ex.skill_key}'. "
            f"Follow these learned rules:\n" + "\n".join(sk_rules)
        )
        record = {
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": ex.raw_input},
                {"role": "assistant", "content": ex.ideal_output},
            ]
        }
        lines.append(json.dumps(record, ensure_ascii=False))
    return "\n".join(lines)


async def build_ollama_modelfile(db: AsyncSession, base_model: Optional[str] = None) -> str:
    cfg = await get_runtime_settings(db)
    base = base_model or cfg["ollama_model"]
    rules = (
        await db.execute(
            select(LearnedRule)
            .where(LearnedRule.is_active == True)
            .order_by(LearnedRule.skill_key, LearnedRule.priority)
        )
    ).scalars().all()

    grouped: Dict[str, List[str]] = {}
    for r in rules:
        grouped.setdefault(r.skill_key, []).append(f"[{r.category}] {r.rule_text}")

    rule_block = []
    for sk, items in grouped.items():
        rule_block.append(f"### SKILL: {sk}")
        for it in items:
            rule_block.append(f"- {it}")

    system_text = (
        "You are the Cyber Helper Case Diary Agent for Indian Law Enforcement (BNSS 2023 / BNS & CrPC / IPC).\n"
        "Strictly adhere to all learned formatting, numbering, legal citation, and continuity rules below:\n\n"
        + "\n".join(rule_block)
    ).replace('"""', "'")

    return (
        f"FROM {base}\n"
        f"PARAMETER temperature 0.15\n"
        f"PARAMETER num_ctx 8192\n"
        f'SYSTEM """\n{system_text}\n"""\n'
    )
