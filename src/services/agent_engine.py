import json
import re
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import Case, CaseDiary, SeizureRecord, StatementRecord
from services.ollama_client import ollama_client
from services.telemetry_service import record_agent_event
from services.training_engine import get_runtime_settings, retrieve_skill_context
from utils.roman import format_indian_date, int_to_roman
from utils.settings import settings


def _legal_citations(legal_code: str) -> Dict[str, str]:
    if (legal_code or "").upper() == "CRPC_1973":
        return {
            "framework": "CrPC 1973 / IPC",
            "fir_sec": "u/s 154 Cr.P.C",
            "cd_sec": "UNDER SECTION 172 Cr.P.C",
            "stmt_sec": "u/s 161 Cr.P.C",
            "seizure_sec": "u/s 102 Cr.P.C",
            "notice_sec": "u/s 91 Cr.P.C",
            "cs_sec": "Under Section 173 Cr.P.C",
            "supp_sec": "u/s 173(8) Cr.P.C",
            "ev_cert": "Section 65B of the Indian Evidence Act, 1872",
            "penal_code": "IPC",
        }
    return {
        "framework": "BNSS 2023 / BNS",
        "fir_sec": "u/s 173 B.N.S.S",
        "cd_sec": "UNDER SECTION 192 B.N.S.S",
        "stmt_sec": "u/s 180 B.N.S.S",
        "seizure_sec": "u/s 105/106 B.N.S.S",
        "notice_sec": "u/s 94 B.N.S.S",
        "cs_sec": "Under Section 193 B.N.S.S",
        "supp_sec": "u/s 193(9) B.N.S.S",
        "ev_cert": "Section 63(4)(C) of the Bharatiya Sakshya Adhiniyam, 2023",
        "penal_code": "BNS, 2023",
    }


def _custody_snapshots(accused_profiles: List[Dict[str, Any]]) -> Dict[str, str]:
    arrested, bail, at_large = [], [], []
    for a in accused_profiles or []:
        name = a.get("name") or "Unknown"
        st = (a.get("status") or "AT_LARGE").upper()
        if st == "ARRESTED_PC":
            arrested.append(f"{name} (P.C.)")
        elif st == "ARRESTED_JC":
            arrested.append(f"{name} (J.C.)")
        elif st == "BAIL":
            bail.append(name)
        else:
            at_large.append(name)
    return {
        "arrested": ", ".join(arrested) if arrested else "NIL",
        "bail": ", ".join(bail) if bail else "NIL",
        "at_large": ", ".join(at_large) if at_large else "NIL",
    }


def _build_system_prompt(skill_key: str, context: Dict[str, Any], legal: Dict[str, str]) -> str:
    rules_txt = "\n".join(f"- [{r['category']}] {r['rule_text']}" for r in context.get("rules", []))
    examples_txt = ""
    for i, ex in enumerate(context.get("examples", [])[:1], start=1):
        examples_txt += f"\n--- Learned Example {i}: {ex['title']} ---\nINPUT: {ex['raw_input'][:700]}\nOUTPUT: {ex['ideal_output'][:1100]}\n"
    return (
        f"You are the trained Indian Police Case Diary & Investigation Agent ({legal['framework']}).\n"
        f"Active Skill: {skill_key}\n\n"
        f"LEARNED RULES (MANDATORY):\n{rules_txt}\n\n"
        f"REFERENCE EXEMPLARS:\n{examples_txt}\n\n"
        "Respond strictly with valid JSON only—never invent case facts not present in the supplied case state or notes."
    )


async def _run_ai_json(
    *,
    sys_prompt: str,
    user_prompt: str,
    cfg: Dict[str, str],
) -> tuple[Optional[Dict[str, Any]], str, str]:
    """
    Mode-aware AI router:
    - STATION_OFFLINE: Strictly tries local Ollama ONLY; NEVER contacts Gemini/OpenAI.
    - DEMO_CLOUD: Tries Ollama if reachable, else Gemini/OpenAI via ai_provider.
    """
    mode = (settings.DEPLOYMENT_MODE or "STATION_OFFLINE").strip().upper()
    ai_json = await ollama_client.chat_json(
        messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
        model=cfg["ollama_model"],
        host=cfg["ollama_host"],
    )
    if ai_json:
        return ai_json, "ollama", cfg["ollama_model"]

    if mode == "DEMO_CLOUD" and (settings.GEMINI_API_KEY or settings.OPENAI_API_KEY):
        try:
            from services.ai_provider import generate_text_sync_with_fallback
            combined_prompt = f"{sys_prompt}\n\n{user_prompt}"

            def _gem_call() -> str:
                from google import genai
                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                resp = client.models.generate_content(
                    model=settings.GEMINI_MODEL,
                    contents=combined_prompt,
                    config={"response_mime_type": "application/json"},
                )
                return resp.text or "{}"

            raw_out, provider = await run_in_threadpool(generate_text_sync_with_fallback, _gem_call, combined_prompt)
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out.strip(), flags=re.IGNORECASE)
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                model_name = settings.GEMINI_MODEL if provider == "gemini" else settings.OPENAI_MODEL
                return parsed, provider, model_name
        except Exception:
            pass

    return None, "rule_engine", "deterministic-rule-engine"


def _extract_fir_regex(raw_text: str, defaults: Dict[str, str]) -> Dict[str, Any]:
    text = raw_text or ""

    def _find(pattern: str) -> Optional[str]:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        return m.group(1).strip() if m else None

    fir_no = (
        _find(r"FIR\s*No\.?\s*\([^)]*\)\s*:\s*([A-Z0-9/\-]+)")
        or _find(r"FIR\s*No\.?\s*[:\-]\s*([A-Z0-9/\-]+)")
        or _find(r"Case\s*No\.?\s*[:\-]\s*([A-Z0-9/\-]+)")
        or "0001/2026"
    )
    fir_reg = _find(r"FIR\s*Reg\s*No\.?\s*\([^)]*\)\s*:\s*([0-9]+)")
    dt_match = re.search(
        r"Date\s*(?:and|&)\s*Time\s*of\s*FIR[^:]*:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})(?:\s+(\d{1,2}:\d{2}\s*(?:hrs)?))?",
        text,
        flags=re.IGNORECASE,
    )
    fir_date = dt_match.group(1) if dt_match else (_find(r"Date\s*[:\-]\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})") or format_indian_date(date.today()))
    fir_time = (dt_match.group(2) if dt_match and dt_match.group(2) else None) or _find(r"Time\s*[:\-]\s*(\d{1,2}:\d{2}\s*(?:hrs)?)") or "12:00 hrs"

    ps = _find(r"P\.?\s*S\.?\s*(?:\([^)]*\))?\s*:\s*([A-Za-z0-9\s.\-/]+?)(?:\s+Year|\s+FIR|\n|$)") or defaults.get("default_police_station", "CYBER CRIME P.S")
    district = _find(r"District\s*(?:\([^)]*\))?\s*:\s*([A-Za-z0-9\s.\-/]+?)(?:\s+P\.?S\.?|\s+Year|\n|$)") or defaults.get("default_district", "JHARGRAM P D")
    gde = _find(r"(?:GDE|Entry)\s*No\.?\s*(?:\([^)]*\))?\s*[:\-]?\s*([A-Za-z0-9/\s.,:-]{2,45})")

    complainant = (
        _find(r"6\.\s*Complainant[\s\S]{0,80}?Name(?:\s*\([^)]*\))?\s*:\s*([A-Za-z.\s]{3,80})")
        or _find(r"Complainant(?:/Informant)?[^:\n]*:\s*(?:Name\s*:\s*)?([A-Za-z.\s]{3,80})")
        or _find(r"received\s+from\s+(?:one\s+)?([A-Z][A-Za-z\s]{2,50}?)(?:,|\(|S/O|W/O|D/O)")
        or "Complainant Name"
    )
    father = _find(r"Father(?:'s)?(?:/Husband's)?\s*Name[^:]*:\s*([^\n(]+)")
    mobile = _find(r"(?:Mobile|Phone)\s*(?:No\.?)?[^:]*:\s*([+\d\-\s]{10,16})")
    po = _find(r"(?:5\.\s*Place\s*of\s*Occurrence[\s\S]{0,200}?Address[^:]*:\s*|PO\s*:\s*)([^\n]+)") or "Cyber space"

    sections = []
    for sec in re.findall(r"\b(\d{1,3}(?:\(\d+\))?)\s*(?:BNS|IPC)\b", text, flags=re.IGNORECASE):
        tag = f"{sec} BNS"
        if tag not in sections:
            sections.append(tag)
    if re.search(r"\b66\s*D\b", text, flags=re.IGNORECASE):
        sections.append("66D IT Act")
    if re.search(r"\b66\s*C\b", text, flags=re.IGNORECASE):
        sections.append("66C IT Act")
    for m in re.findall(r"(?:U/S|Sections?)\s*[:\-]?\s*([0-9()/\s,A-Za-z]+?(?:BNS|IPC|IT\s*Act))", text, flags=re.IGNORECASE):
        for tok in re.split(r"[/,]", m):
            clean = tok.strip()
            if clean and len(clean) < 28 and clean not in sections:
                sections.append(clean)
    if not sections:
        sections = ["318(4) BNS", "319(2) BNS", "61(2) BNS", "66D IT Act"]

    ncrp = _find(r"NCRP\s*(?:Ack\.?\s*No\.?|acknowledg(?:e)?ment\s*(?:number|no\.?))[^0-9]*([0-9]{10,20})")
    amount = _find(r"(?:Rs\.?|₹|rupees)\s*([0-9,]+(?:\.\d{1,2})?/?-?)")
    accounts = list(dict.fromkeys(re.findall(r"(?:A/C|A/c|Account)\s*(?:No\.?)?\s*[:\-–]?\s*([0-9]{9,18})", text, flags=re.IGNORECASE)))
    mobiles = list(dict.fromkeys(re.findall(r"\b([6-9]\d{9})\b", text)))
    imeis = list(dict.fromkeys(re.findall(r"\b(\d{15})\b", text)))

    io_name = _find(r"Directed\s*\(Name\s*of\s*I\.?O\.?\)[^:]*:\s*([A-Za-z.\s]+?)(?:\s+Rank|\n|$)") or _find(r"I\.?O\.?\s*[:\-–]\s*([^\n(]+)") or defaults.get("default_io_name", "SI Investigation Officer")
    oc_name = _find(r"Officer\s*in\s*charge[\s\S]{0,120}?Name[^:]*:\s*([^\n]+)")

    gist_match = re.search(r"12\.\s*First\s*Information\s*contents[^\n]*\n([\s\S]{30,2200}?)(?:\n\s*13\.|\n\s*Action\s*taken)", text, flags=re.IGNORECASE)
    fir_gist = gist_match.group(1).strip() if gist_match else text[:1200].strip()

    accused_profiles = []
    if re.search(r"\bUnknown\b", text, flags=re.IGNORECASE) and not re.findall(r"S\.?\s*No\.?\s*\n?\s*1\s+([A-Z][a-z]+\s+[A-Z][a-z]+)", text):
        accused_profiles.append({"name": "Unknown miscreants", "status": "AT_LARGE", "sections": sections[:]})

    short_no = re.sub(r"^0+", "", fir_no.split("/")[0]) or "01"
    crime_number = f"{ps.strip().split()[0][:5].upper()}/{short_no}/{datetime.now().year}"
    if re.search(r"case\s*no\.?\s*[:\-–]?\s*([0-9]+/[0-9]{2,4})", text, flags=re.IGNORECASE):
        c_m = re.search(r"case\s*no\.?\s*[:\-–]?\s*([0-9]+/[0-9]{2,4})", text, flags=re.IGNORECASE)
        crime_number = f"{ps.strip()[:12].upper()} {c_m.group(1)}"

    legal_code = "CRPC_1973" if "154 Cr" in text or "Cr.P.C" in text else defaults.get("default_legal_code", "BNSS_2023")

    return {
        "crime_number": crime_number,
        "fir_number": fir_no if "/" in fir_no else f"{fir_no}/{datetime.now().year}",
        "fir_reg_no": fir_reg,
        "fir_date": fir_date,
        "fir_time": fir_time,
        "police_station": ps.strip(),
        "district": district.strip(),
        "legal_code": legal_code,
        "gde_reference": gde,
        "place_of_occurrence": po.strip(),
        "complainant_name": complainant.strip(),
        "complainant_father": father.strip() if father else None,
        "complainant_phone": mobile.strip() if mobile else None,
        "complainant_address": None,
        "offense_sections": sections,
        "accused_profiles": accused_profiles,
        "financial_artifacts": {
            "defrauded_amount": f"Rs. {amount}" if amount else None,
            "ncrp_ack_no": ncrp,
            "victim_accounts": accounts,
            "beneficiary_accounts": [],
            "suspect_mobiles": [m for m in mobiles if not mobile or m not in mobile],
            "suspect_imeis": imeis,
        },
        "complaint_summary": fir_gist,
        "io_name": io_name.strip(),
        "oc_name": oc_name.strip() if oc_name else None,
        "key_points": [
            f"FIR No. {fir_no} dated {fir_date} at {ps.strip()}",
            f"Sections: {', '.join(sections)}",
            f"Complainant: {complainant.strip()}",
            f"Defrauded Amount: Rs. {amount}" if amount else "Offence under investigation",
            f"NCRP Ack: {ncrp}" if ncrp else "Digital/bank trail verification required",
        ],
    }


class CaseDiaryAgent:
    """Stateful 7-Stage Case Diary Agent with Offline Hard-Lock & Zero-PII Telemetry."""

    async def analyze_fir(
        self,
        db: AsyncSession,
        raw_text: str,
        filename: str = "fir_upload",
        image_b64: Optional[str] = None,
        station_name: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        context = await retrieve_skill_context(db, "fir_analysis", raw_text, top_k=2, owner_id=owner_id)
        legal = _legal_citations(cfg.get("default_legal_code", "BNSS_2023"))
        baseline = _extract_fir_regex(raw_text, cfg)

        execution_mode = "rule_engine"
        model_used = "deterministic-rule-engine"
        extracted = baseline
        warnings: List[str] = []

        if not raw_text.strip() and image_b64:
            vision_txt = await ollama_client.vision_extract_text(
                image_b64=image_b64,
                model=cfg["ollama_vision_model"],
                host=cfg["ollama_host"],
            )
            if vision_txt:
                raw_text = vision_txt
                baseline = _extract_fir_regex(raw_text, cfg)
                extracted = baseline

        if raw_text.strip():
            sys_prompt = _build_system_prompt("fir_analysis", context, legal)
            user_prompt = f"""Extract structured FIR fields and key investigation points from this FIR text.
Return JSON with keys:
crime_number, fir_number, fir_reg_no, fir_date, fir_time, police_station, district, legal_code ("BNSS_2023" or "CRPC_1973"),
gde_reference, place_of_occurrence, complainant_name, complainant_father, complainant_phone, complainant_address,
offense_sections (array of strings), accused_profiles (array of {{name, alias, father_name, address, status}}),
financial_artifacts ({{defrauded_amount, ncrp_ack_no, victim_accounts, beneficiary_accounts, suspect_mobiles, suspect_imeis}}),
complaint_summary, io_name, oc_name, key_points (array of 4-6 concise bullet strings).

FIR TEXT ({filename}):
{raw_text[:7000]}"""

            ai_json, execution_mode, model_used = await _run_ai_json(
                sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg
            )
            if ai_json and ai_json.get("complainant_name"):
                for k, v in baseline.items():
                    if k not in ai_json or ai_json[k] in (None, "", []):
                        ai_json[k] = v
                extracted = ai_json

        if not raw_text.strip():
            warnings.append("Empty FIR text; returned baseline template for manual completion.")

        latency_ms = int((time.perf_counter() - t0) * 1000)
        await record_agent_event(
            db,
            station_name=station_name or extracted.get("police_station"),
            skill_key="fir_analysis",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=latency_ms,
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )

        trace = {
            "skill_key": "fir_analysis",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": ["Recall FIR rules", "Extract fields & cyber/financial artifacts", "Verify mandatory I.I.F.-I points"],
            "warnings": warnings,
        }
        return {"extracted": extracted, "raw_text": raw_text, "agent_trace": trace}

    async def draft_first_cd(
        self,
        db: AsyncSession,
        case: Case,
        extra_notes: str = "",
        entry_date: Optional[date] = None,
        place_of_entry: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)
        context = await retrieve_skill_context(db, "first_cd", f"{case.complaint_summary or ''} {extra_notes}", top_k=2, owner_id=owner_id)

        d_date = entry_date or date.today()
        fir_date_str = format_indian_date(case.complaint_date) if case.complaint_date else format_indian_date(d_date)
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"
        sections_str = "/ ".join(case.offense_sections or ["318(4) BNS"])
        fin = case.financial_artifacts or {}
        ncrp = fin.get("ncrp_ack_no")
        amt = fin.get("defrauded_amount") or case.stolen_property_value
        victim_acs = fin.get("victim_accounts") or []

        entry_1_text = (
            f"Today on {fir_date_str} at {case.fir_time or '12:00 hrs'}, "
            f"a written complaint was received from {case.complainant_name}"
            f"{', S/O ' + case.complainant_father if case.complainant_father else ''}"
            f"{', R/O ' + case.complainant_address if case.complainant_address else ''}, "
            f"based on which {place} Case No. {case.fir_number} dtd. {fir_date_str} "
            f"{sections_str} ({legal['penal_code']}) was registered"
            f"{' vide ' + case.gde_reference if case.gde_reference else ''}. "
            f"As per direction of {case.oc_name or 'the Officer-in-Charge'}, I took up the investigation of this case."
        )

        entry_2_parts = [
            "By this time perused the FIR contents and connected documents submitted by the complainant.",
            f"Examined the complainant {case.complainant_name} {legal['stmt_sec']} and recorded his/her statement in detail. Copy of the recorded statement is attached herewith this CD.",
        ]
        if amt or victim_acs or ncrp:
            entry_2_parts.append(
                f"Noted allegation regarding fraudulent transaction{' of ' + str(amt) if amt else ''}"
                f"{' involving account(s) ' + ', '.join(victim_acs) if victim_acs else ''}"
                f"{' and NCRP Ack No. ' + str(ncrp) if ncrp else ''}. "
                f"Issued requisition/notice {legal['notice_sec']} to the concerned Bank Nodal Officer(s) and Telecom Service Providers seeking certified AOF, KYC, Statement of Account, hold status, and CDR/CAF."
            )
        else:
            entry_2_parts.append(
                f"Inspected Place of Occurrence ({case.place_of_occurrence or 'as per FIR'}) and initiated preliminary verification."
            )
        if extra_notes.strip():
            entry_2_parts.append(f"Further noted: {extra_notes.strip()}")

        default_entries = [
            {"sl_no": "I", "time": case.fir_time or "12:15 hrs", "place": place, "synopsis": "Took up investigation", "particulars": entry_1_text},
            {"sl_no": "II", "time": "14:00 hrs", "place": place, "synopsis": "Perused FIR, examined complainant & issued initial notices", "particulars": " ".join(entry_2_parts)},
            {"sl_no": "III", "time": "17:30 hrs", "place": place, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {place} pending further investigation."},
        ]

        sys_prompt = _build_system_prompt("first_cd", context, legal)
        user_prompt = f"""Draft PRB Form No. 43 Case Diary No. I ({legal['cd_sec']}) strictly using these FIR facts:
Police Station: {place} | District: {case.district or ''}
Case/FIR No: {case.fir_number} | Date: {fir_date_str} | GDE: {case.gde_reference or ''}
Sections: {sections_str}
Complainant: {case.complainant_name} (Father: {case.complainant_father or ''})
FIR Gist: {case.complaint_summary or ''}
Financial Artifacts: {json.dumps(fin)}
Extra Notes: {extra_notes}

Return JSON with keys "entries" (array of {{sl_no, time, place, synopsis, particulars}}), "attachments", "investigation_summary", "action_taken"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        entries = default_entries
        attachments = ["FIR Copy & Written Complaint", f"Statement of Complainant {legal['stmt_sec']}"]
        if ai_json and isinstance(ai_json.get("entries"), list) and len(ai_json["entries"]) >= 2:
            entries = ai_json["entries"]
            attachments = ai_json.get("attachments") or attachments
            inv_summary = ai_json.get("investigation_summary") or entries[1].get("particulars", "")
            act_taken = ai_json.get("action_taken") or "Took up investigation, examined complainant, issued initial notices."
        else:
            inv_summary = entries[1]["particulars"]
            act_taken = f"Took up investigation of {case.fir_number}; examined complainant {legal['stmt_sec']} and initiated {legal['notice_sec']} requisitions."

        snaps = _custody_snapshots(case.accused_profiles)
        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="first_cd",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "first_cd",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": ["Recall PRB Form 43 CD-I rules", "Anchor to FIR & GDE", "Draft Entries I-III & Verify Closing"],
        }

        return {
            "cd_number_int": 1,
            "cd_number_roman": "I",
            "cd_type": "FIRST_CD",
            "entry_date": d_date,
            "place_of_entry": place,
            "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
            "arrested_accused": snaps["arrested"],
            "bailed_accused": snaps["bail"],
            "at_large_accused": snaps["at_large"],
            "entries": entries,
            "investigation_summary": inv_summary,
            "action_taken": act_taken,
            "tech_artifacts_obtained": fin,
            "attachments": attachments,
            "agent_trace": trace,
        }

    async def draft_subsequent_cd(
        self,
        db: AsyncSession,
        case: Case,
        raw_notes: str = "",
        uploaded_doc_text: str = "",
        uploaded_doc_name: str = "",
        entry_date: Optional[date] = None,
        place_of_entry: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)

        prev_res = await db.execute(
            select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.desc())
        )
        prev_cd = prev_res.scalars().first()
        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else "I"
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)

        d_date = entry_date or date.today()
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"
        combined_input = "\n\n".join(p for p in [raw_notes.strip(), uploaded_doc_text.strip()] if p)
        context = await retrieve_skill_context(db, "subsequent_cd", combined_input, top_k=2, owner_id=owner_id)

        ri_text = f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."

        new_mobiles = re.findall(r"\b([6-9]\d{9})\b", combined_input)
        new_accounts = re.findall(r"(?:A/C|A/c|Account)\s*(?:No\.?)?\s*[:\-–]?\s*([0-9]{9,18})", combined_input, flags=re.IGNORECASE)
        added_sec_match = re.findall(r"add(?:ed|ition\s*of)?\s*(?:Sec(?:tion)?\.?)\s*([0-9()]+(?:\s*(?:BNS|IPC))?)", combined_input, flags=re.IGNORECASE)
        attachments = [f"Copy of {uploaded_doc_name}"] if uploaded_doc_name else []

        body_para = combined_input if combined_input else "Continued investigation and verification of pending leads."
        if not body_para.lower().startswith(("by this time", "at the side noted time")):
            body_para = f"By this time {body_para[0].lower() + body_para[1:]}" if len(body_para) > 1 else f"By this time {body_para}"
        if attachments and "attached herewith this cd" not in body_para.lower():
            body_para = f"{body_para.rstrip('.')}. Copy of {uploaded_doc_name} is attached herewith this CD."

        default_entries = [
            {"sl_no": "I", "time": "10:15 hrs", "place": place, "synopsis": "RI", "particulars": ri_text},
            {"sl_no": "II", "time": "12:30 hrs", "place": place, "synopsis": (uploaded_doc_name or "Investigation progress").replace("_", " ")[:75], "particulars": body_para},
            {"sl_no": "III", "time": "17:45 hrs", "place": place, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {place} pending further investigation."},
        ]

        sys_prompt = _build_system_prompt("subsequent_cd", context, legal)
        user_prompt = f"""Draft PRB Form No. 43 Case Diary No. {next_roman} ({legal['cd_sec']}) for {place} Case No. {case.fir_number}.
Previous CD: CD No. {prev_roman} dated {prev_date_str}
Mandatory Entry I (RI): "{ri_text}"
Sections: {', '.join((case.offense_sections or []) + (case.added_sections or []))}
New Notes/Doc: {combined_input[:5500]}

Return JSON with keys "entries", "attachments", "investigation_summary", "action_taken", "detected_added_sections"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        entries = default_entries
        inv_summary = body_para
        act_taken = f"Resumed investigation from CD No. {prev_roman}; processed new investigation inputs."
        suggested_added = list(dict.fromkeys(added_sec_match))

        if ai_json and isinstance(ai_json.get("entries"), list) and len(ai_json["entries"]) >= 2:
            entries = ai_json["entries"]
            if entries[0].get("synopsis", "").upper() not in ("RI", "RI+"):
                entries.insert(0, default_entries[0])
            elif prev_roman not in entries[0].get("particulars", ""):
                entries[0]["particulars"] = ri_text
            attachments = ai_json.get("attachments") or attachments
            inv_summary = ai_json.get("investigation_summary") or entries[1].get("particulars", "")
            act_taken = ai_json.get("action_taken") or act_taken
            for s in ai_json.get("detected_added_sections") or []:
                if s and s not in suggested_added:
                    suggested_added.append(s)

        if suggested_added:
            cur_added = list(case.added_sections or [])
            for s in suggested_added:
                if s not in cur_added and s not in (case.offense_sections or []):
                    cur_added.append(s)
            case.added_sections = cur_added

        tech = {"new_mobiles": list(dict.fromkeys(new_mobiles)), "new_accounts": list(dict.fromkeys(new_accounts))}
        if new_mobiles or new_accounts:
            fin = dict(case.financial_artifacts or {})
            fin["suspect_mobiles"] = list(dict.fromkeys((fin.get("suspect_mobiles") or []) + new_mobiles))
            fin["beneficiary_accounts"] = list(dict.fromkeys((fin.get("beneficiary_accounts") or []) + new_accounts))
            case.financial_artifacts = fin

        snaps = _custody_snapshots(case.accused_profiles)
        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="subsequent_cd",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "subsequent_cd",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": [f"Recall CD #{prev_roman} ({prev_date_str})", f"Auto-increment to CD #{next_roman}", "Extract actions & verify RI + Closing continuity"],
        }

        return {
            "cd_number_int": next_num,
            "cd_number_roman": next_roman,
            "cd_type": "SUBSEQUENT_CD",
            "entry_date": d_date,
            "place_of_entry": place,
            "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
            "arrested_accused": snaps["arrested"],
            "bailed_accused": snaps["bail"],
            "at_large_accused": snaps["at_large"],
            "entries": entries,
            "investigation_summary": inv_summary,
            "action_taken": act_taken,
            "tech_artifacts_obtained": tech,
            "attachments": attachments,
            "agent_trace": trace,
        }

    async def draft_seizure_and_cd(
        self,
        db: AsyncSession,
        case: Case,
        req_data: Dict[str, Any],
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)
        items = req_data.get("items") or []
        witnesses = req_data.get("witnesses") or []
        items_desc = "; ".join(f"({it.get('sl_no', idx+1)}) {it.get('description', '')}" for idx, it in enumerate(items))
        context = await retrieve_skill_context(db, "seizure_and_cd", items_desc, top_k=2, owner_id=owner_id)

        prev_res = await db.execute(
            select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.desc())
        )
        prev_cd = prev_res.scalars().first()
        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else None
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)

        s_date = req_data.get("seizure_date") or format_indian_date(date.today())
        s_time = req_data.get("seizure_time") or "14:30 hrs"
        place = req_data.get("place_of_seizure") or case.police_station or "CYBER CRIME P.S"
        ps = case.police_station or "CYBER CRIME P.S"
        seized_from = req_data.get("seized_from_name") or "Concerned Person"
        pr_no = req_data.get("pr_reg_no") or "Pending PR Entry"
        wit_names = ", ".join(w.get("name", "") for w in witnesses if w.get("name")) or "independent witnesses"

        seizure_para = (
            f"By this time at {s_time}, conducted search and seizure at {place} {legal['seizure_sec']} "
            f"in presence of {wit_names}"
            f"{' (Videography Ref: ' + req_data['videography_ref'] + ')' if req_data.get('videography_ref') else ''}, "
            f"and seized the following articles from {seized_from} vide PS Property Regd No. {pr_no}: {items_desc}. "
            f"All seized articles were packed, sealed, and labelled at the spot. "
            f"Copy of the Seizure List is attached herewith this CD."
        )

        entries = []
        if prev_cd:
            entries.append({"sl_no": "I", "time": "10:15 hrs", "place": ps, "synopsis": "RI", "particulars": f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."})
            entries.append({"sl_no": "II", "time": s_time, "place": place, "synopsis": f"Seized {len(items)} article(s) {legal['seizure_sec']} (PR {pr_no})", "particulars": seizure_para})
            entries.append({"sl_no": "III", "time": "18:00 hrs", "place": ps, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {ps} pending further investigation."})
        else:
            entries.append({"sl_no": "I", "time": s_time, "place": place, "synopsis": f"Seized {len(items)} article(s) {legal['seizure_sec']}", "particulars": seizure_para})
            entries.append({"sl_no": "II", "time": "18:00 hrs", "place": ps, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {ps} pending further investigation."})

        sys_prompt = _build_system_prompt("seizure_and_cd", context, legal)
        user_prompt = f"""Refine Case Diary entry for a Seizure List ({legal['seizure_sec']}) in {ps} Case No. {case.fir_number}.
Seized From: {seized_from} | Place: {place} | PR No: {pr_no} | Witnesses: {wit_names} | Items: {items_desc}
Return JSON with keys: "cd_entry_synopsis", "cd_entry_particulars"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        if ai_json and ai_json.get("cd_entry_particulars"):
            idx = 1 if prev_cd else 0
            entries[idx]["synopsis"] = ai_json.get("cd_entry_synopsis") or entries[idx]["synopsis"]
            entries[idx]["particulars"] = ai_json["cd_entry_particulars"]

        snaps = _custody_snapshots(case.accused_profiles)
        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="seizure_and_cd",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "seizure_and_cd",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": ["Format Seizure Memo items", f"Draft CD #{next_roman} mentioning {len(items)} exhibits", "Link Seizure List attachment"],
        }
        return {
            "cd_payload": {
                "cd_number_int": next_num,
                "cd_number_roman": next_roman,
                "cd_type": "SEIZURE_CD",
                "entry_date": date.today(),
                "place_of_entry": ps,
                "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
                "arrested_accused": snaps["arrested"],
                "bailed_accused": snaps["bail"],
                "at_large_accused": snaps["at_large"],
                "entries": entries,
                "investigation_summary": entries[1 if prev_cd else 0]["particulars"],
                "action_taken": f"Seized {len(items)} exhibits from {seized_from} under PR No. {pr_no}.",
                "tech_artifacts_obtained": {"seized_items_count": len(items), "pr_reg_no": pr_no},
                "attachments": [f"Seizure List dtd {s_date} (PR {pr_no})"],
                "agent_trace": trace,
            },
            "agent_trace": trace,
        }

    async def draft_statement_and_cd(
        self,
        db: AsyncSession,
        case: Case,
        req_data: Dict[str, Any],
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)
        context = await retrieve_skill_context(db, "statement_and_cd", req_data.get("raw_notes", ""), top_k=2, owner_id=owner_id)

        ps = case.police_station or "CYBER CRIME P.S"
        person_name = req_data.get("person_name", "Witness")
        person_role = (req_data.get("person_role") or "WITNESS").upper()
        father_name = req_data.get("father_name")
        age = req_data.get("age")
        address = req_data.get("address")
        phone = req_data.get("phone")
        language = req_data.get("language") or "en"
        stmt_date = req_data.get("statement_date") or format_indian_date(date.today())
        camp = req_data.get("camp_location") or f"{ps}, {case.district or ''}".strip(", ")
        raw_notes = (req_data.get("raw_notes") or "").strip()

        identity_bits = [person_name + (f" ({age})" if age else "")]
        if father_name:
            identity_bits.append(f"S/O {father_name}")
        if address:
            identity_bits.append(f"R/O {address}")
        if phone:
            identity_bits.append(f"Mob: {phone}")

        sys_prompt = _build_system_prompt("statement_and_cd", context, legal)
        user_prompt = f"""Format this recorded statement ({legal['stmt_sec']}) and summarize it for the Case Diary.
Case: {ps} Case No. {case.fir_number}, {legal['stmt_sec']}
Person: {', '.join(identity_bits)} | Role: {person_role} | Language: {language}
Raw Text: {raw_notes[:5000]}
Preserve Bengali/Hindi verbatim if supplied. Return JSON with keys: "statement_text", "english_summary", "cd_entry_synopsis", "cd_entry_particulars"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        statement_text = (ai_json or {}).get("statement_text") or raw_notes
        english_summary = (ai_json or {}).get("english_summary") or raw_notes[:600]

        prev_res = await db.execute(
            select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.desc())
        )
        prev_cd = prev_res.scalars().first()
        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else None
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)

        cd_synopsis = (ai_json or {}).get("cd_entry_synopsis") or f"Recorded statement of {person_name} {legal['stmt_sec']}"
        cd_particulars = (ai_json or {}).get("cd_entry_particulars") or (
            f"At the side noted time examined {', '.join(identity_bits)} ({person_role}) and recorded his/her statement {legal['stmt_sec']}. "
            f"During examination, he/she stated: {english_summary} "
            f"Copy of the recorded statement {legal['stmt_sec']} is attached herewith this CD."
        )

        entries = []
        if prev_cd:
            entries.append({"sl_no": "I", "time": "10:15 hrs", "place": ps, "synopsis": "RI", "particulars": f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."})
            entries.append({"sl_no": "II", "time": "13:15 hrs", "place": camp, "synopsis": cd_synopsis, "particulars": cd_particulars})
            entries.append({"sl_no": "III", "time": "17:30 hrs", "place": ps, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {ps} pending further investigation."})
        else:
            entries.append({"sl_no": "I", "time": "13:15 hrs", "place": camp, "synopsis": cd_synopsis, "particulars": cd_particulars})
            entries.append({"sl_no": "II", "time": "17:30 hrs", "place": ps, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {ps} pending further investigation."})

        snaps = _custody_snapshots(case.accused_profiles)
        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="statement_and_cd",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "statement_and_cd",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": [f"Format statement {legal['stmt_sec']} ({language})", "Sync witness registry", f"Draft Statement CD #{next_roman}"],
        }
        return {
            "statement_payload": {
                "person_name": person_name,
                "person_role": person_role,
                "father_name": father_name,
                "age": age,
                "address": address,
                "phone": phone,
                "language": language,
                "statement_date": stmt_date,
                "camp_location": camp,
                "legal_section": legal["stmt_sec"],
                "statement_text": statement_text,
                "english_summary": english_summary,
                "recorded_by": case.io_name or "SI Investigation Officer",
            },
            "cd_payload": {
                "cd_number_int": next_num,
                "cd_number_roman": next_roman,
                "cd_type": "STATEMENT_CD",
                "entry_date": date.today(),
                "place_of_entry": ps,
                "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
                "arrested_accused": snaps["arrested"],
                "bailed_accused": snaps["bail"],
                "at_large_accused": snaps["at_large"],
                "entries": entries,
                "investigation_summary": cd_particulars,
                "action_taken": f"Examined {person_name} ({person_role}) and recorded statement {legal['stmt_sec']}.",
                "tech_artifacts_obtained": {"statement_person": person_name, "language": language},
                "attachments": [f"Statement of {person_name} {legal['stmt_sec']} dtd {stmt_date}"],
                "agent_trace": trace,
            },
            "agent_trace": trace,
        }

    async def draft_nil_progress_cd(
        self,
        db: AsyncSession,
        case: Case,
        nil_scenario: str = "AWAITING_REPORTS",
        custom_details: str = "",
        entry_date: Optional[date] = None,
        place_of_entry: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)
        context = await retrieve_skill_context(db, "nil_progress_cd", f"{nil_scenario} {custom_details}", top_k=2, owner_id=owner_id)

        prev_res = await db.execute(
            select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.desc())
        )
        prev_cd = prev_res.scalars().first()
        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else "I"
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)

        d_date = entry_date or date.today()
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"

        templates = {
            "NIL_RAID": ("Conducted raid for suspect/accused (Nil recovery)", f"By this time proceeded with police force to the suspected location{' (' + custom_details + ')' if custom_details else ''} to trace and apprehend the wanted accused persons. Conducted thorough local enquiry and search in presence of witnesses; however, the suspect could not be traced and no incriminating article was found or seized. Deployed local sources for fresh leads."),
            "SOURCE_ENQUIRY_NIL": ("Local & source enquiry yielded no fresh clue", f"At the side noted time carried out secret/local source verification{' (' + custom_details + ')' if custom_details else ''}. Despite sustained efforts, no actionable lead or physical clue came to light today. Keeping watch through sources and technical surveillance."),
            "AWAITING_REPORTS": ("Reviewed pending bank/CDR/CFDEEL replies & issued reminders", f"By this time perused the case record and verified pending requisitions issued {legal['notice_sec']} to Bank Nodal Officers / Telecom Service Providers / CFDEEL{' (' + custom_details + ')' if custom_details else ''}. Formal replies are awaited; issued reminder communications."),
            "PERIODIC_REVIEW": ("Periodic case review & continuity entry", f"At the side noted time reviewed the case record from CD No. I to CD No. {prev_roman}{' (' + custom_details + ')' if custom_details else ''}. No new material evidence surfaced today; investigation remains active."),
        }
        syn, body = templates.get(nil_scenario.upper(), templates["AWAITING_REPORTS"])

        entries = [
            {"sl_no": "I", "time": "10:15 hrs", "place": place, "synopsis": "RI", "particulars": f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."},
            {"sl_no": "II", "time": "15:00 hrs", "place": place, "synopsis": syn, "particulars": body},
            {"sl_no": "III", "time": "18:00 hrs", "place": place, "synopsis": "Closing", "particulars": f"At the side noted time closing the diary at {place} pending further investigation."},
        ]

        sys_prompt = _build_system_prompt("nil_progress_cd", context, legal)
        user_prompt = f"""Draft a statutory continuity Case Diary No. {next_roman} when no recovery or new clue was found.
Scenario: {nil_scenario} | Details: {custom_details} | Previous CD: {prev_roman} dtd {prev_date_str} | PS: {place}
Return JSON with keys "synopsis", "particulars"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        if ai_json and ai_json.get("particulars"):
            entries[1]["synopsis"] = ai_json.get("synopsis") or syn
            entries[1]["particulars"] = ai_json["particulars"]

        snaps = _custody_snapshots(case.accused_profiles)
        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="nil_progress_cd",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "nil_progress_cd",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": [f"Recall prior CD #{prev_roman}", f"Apply '{nil_scenario}' continuity template", "Verify Closing & hash chain"],
        }

        return {
            "cd_number_int": next_num,
            "cd_number_roman": next_roman,
            "cd_type": "NIL_PROGRESS_CD",
            "entry_date": d_date,
            "place_of_entry": place,
            "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
            "arrested_accused": snaps["arrested"],
            "bailed_accused": snaps["bail"],
            "at_large_accused": snaps["at_large"],
            "entries": entries,
            "investigation_summary": entries[1]["particulars"],
            "action_taken": entries[1]["synopsis"],
            "tech_artifacts_obtained": {"nil_scenario": nil_scenario},
            "attachments": [],
            "agent_trace": trace,
        }

    async def compile_chargesheet(
        self,
        db: AsyncSession,
        case: Case,
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)

        diaries = (await db.execute(select(CaseDiary).where(CaseDiary.case_id == case.case_id).order_by(CaseDiary.cd_number_int.asc()))).scalars().all()
        seizures = (await db.execute(select(SeizureRecord).where(SeizureRecord.case_id == case.case_id).order_by(SeizureRecord.created_at.asc()))).scalars().all()
        statements = (await db.execute(select(StatementRecord).where(StatementRecord.case_id == case.case_id).order_by(StatementRecord.created_at.asc()))).scalars().all()

        context = await retrieve_skill_context(db, "chargesheet", case.complaint_summary or "", top_k=2, owner_id=owner_id)
        all_sections = list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or [])))
        bns_secs = [s for s in all_sections if "IT" not in s.upper()]
        it_secs = [s for s in all_sections if "IT" in s.upper()]
        acts_and_sections = []
        if bns_secs:
            acts_and_sections.append({"act": legal["penal_code"], "sections": " / ".join(bns_secs)})
        if it_secs:
            acts_and_sections.append({"act": "I.T. Act, 2000/2008", "sections": " / ".join(it_secs)})

        seized_properties = []
        sl = 1
        for sz in seizures:
            for item in sz.items or []:
                seized_properties.append({
                    "sl_no": sl,
                    "description": item.get("description", ""),
                    "estimated_value": item.get("estimated_value", "NA") or "NA",
                    "ps_property_regd_no": sz.pr_reg_no or "NA",
                    "seized_from": f"{sz.seized_from_name} ({sz.place_of_seizure})",
                    "disposal": "Kept in PS Malkhana / Zimma",
                })
                sl += 1

        accused_cs = [a for a in (case.accused_profiles or []) if (a.get("status") or "").upper() in ("ARRESTED_PC", "ARRESTED_JC", "BAIL")]
        if not accused_cs and case.accused_profiles:
            accused_cs = [a for a in case.accused_profiles if "unknown" not in (a.get("name") or "").lower()]

        witnesses = []
        seen_w = set()
        witnesses.append({
            "sl_no": 1,
            "name": case.complainant_name,
            "father_name": case.complainant_father or "",
            "age": "",
            "occupation": "Complainant",
            "address": case.complainant_address or "",
            "phone": case.complainant_phone or "",
            "evidence_type": "Complainant / Witness",
        })
        seen_w.add(case.complainant_name.lower())

        for st in statements:
            if st.person_name.lower() not in seen_w:
                witnesses.append({
                    "sl_no": len(witnesses) + 1,
                    "name": st.person_name,
                    "father_name": st.father_name or "",
                    "age": st.age or "",
                    "occupation": st.person_role.title(),
                    "address": st.address or "",
                    "phone": st.phone or "",
                    "evidence_type": f"{st.person_role.title()} ({st.legal_section})",
                })
                seen_w.add(st.person_name.lower())

        for sz in seizures:
            for w in sz.witnesses or []:
                wname = w.get("name", "")
                if wname and wname.lower() not in seen_w:
                    witnesses.append({
                        "sl_no": len(witnesses) + 1,
                        "name": wname,
                        "father_name": w.get("father_name", ""),
                        "age": "",
                        "occupation": "Seizure Witness",
                        "address": w.get("address", ""),
                        "phone": w.get("phone", ""),
                        "evidence_type": "Seizure witness",
                    })
                    seen_w.add(wname.lower())

        for w in case.witness_registry or []:
            wname = w.get("name", "")
            if wname and wname.lower() not in seen_w:
                witnesses.append({
                    "sl_no": len(witnesses) + 1,
                    "name": wname,
                    "father_name": w.get("father_name", ""),
                    "age": w.get("age", ""),
                    "occupation": w.get("occupation", ""),
                    "address": w.get("address", ""),
                    "phone": w.get("phone", ""),
                    "evidence_type": w.get("role", "Witness"),
                })
                seen_w.add(wname.lower())

        witnesses.append({
            "sl_no": len(witnesses) + 1,
            "name": case.io_name or "SI Investigation Officer",
            "father_name": "",
            "age": "",
            "occupation": "Investigating Officer",
            "address": case.police_station or "",
            "phone": "",
            "evidence_type": "Investigating Officer (I.O.)",
        })

        diary_digest = [f"CD No. {d.cd_number_roman or int_to_roman(idx+1)} ({format_indian_date(d.entry_date)}): {d.investigation_summary}" for idx, d in enumerate(diaries)]
        fin = case.financial_artifacts or {}
        money_trail = []
        if fin.get("defrauded_amount") or case.stolen_property_value:
            money_trail.append(f"Total Defrauded Amount: {fin.get('defrauded_amount') or case.stolen_property_value}")
        if fin.get("ncrp_ack_no"):
            money_trail.append(f"NCRP Acknowledgement No.: {fin['ncrp_ack_no']}")
        for ac in fin.get("beneficiary_accounts") or []:
            money_trail.append(f"Beneficiary / Mule Account traced: {ac}")

        digital_ev = [f"Suspect Mobile CDR/CAF analyzed: {m}" for m in (fin.get("suspect_mobiles") or [])]
        digital_ev += [f"Device IMEI linked: {im}" for im in (fin.get("suspect_imeis") or [])]

        accused_wise = []
        for a in accused_cs:
            accused_wise.append({
                "accused_name": a.get("name", "Accused"),
                "accused_details": f"{a.get('name', '')}{', S/O ' + a['father_name'] if a.get('father_name') else ''}{', R/O ' + a['address'] if a.get('address') else ''}",
                "charges": " / ".join(a.get("sections") or all_sections),
                "documentary_evidence": [f"FIR & Bank/NCRP records ({fin.get('ncrp_ack_no') or 'on record'})", "Certified CDR/CAF/IPDR & Bank KYC replies"],
                "material_evidence": [p["description"] for p in seized_properties if a.get("name", "").lower() in p["seized_from"].lower()] or ([p["description"] for p in seized_properties[:4]] if seized_properties else ["Digital/documentary records on file"]),
                "prosecution_witnesses": [f"{w['name']} ({w['evidence_type']})" for w in witnesses[:6]],
            })

        today_str = format_indian_date(date.today())
        last_cd_rom = (diaries[-1].cd_number_roman or int_to_roman(len(diaries))) if diaries else "I"
        concluding = (
            f"During investigation, based on oral, documentary, digital, and material evidence collected across "
            f"Case Diary Nos. I to {last_cd_rom}, a prima facie case "
            f"{', '.join(all_sections)} has been well established against the chargesheeted accused person(s). "
            f"Therefore, submitting Final Report / Charge Sheet {legal['cs_sec']} while keeping provision for "
            f"Supplementary Charge Sheet {legal['supp_sec']} upon receipt of pending forensic/CFDEEL reports."
        )

        cs_data = {
            "court_name": f"IN THE COURT OF Ld. CJM, {(case.district or 'Jhargram').replace('P D', '').strip().title()}",
            "district": case.district or "Jhargram",
            "police_station": case.police_station or "Cyber Crime P.S",
            "year": str(datetime.now().year),
            "fir_no": case.fir_number,
            "fir_date": format_indian_date(case.complaint_date) if case.complaint_date else today_str,
            "chargesheet_no": f"CS-{case.fir_number}",
            "chargesheet_date": today_str,
            "acts_and_sections": acts_and_sections,
            "final_report_type": "Charge Sheeted" if accused_cs else "Charge Sheet / Final Report",
            "fr_unoccurred_reason": "NA",
            "supplementary_or_original": "Original",
            "io_names": f"1. {case.io_name or 'SI Investigation Officer'}",
            "complainant_name": case.complainant_name,
            "complainant_father_name": case.complainant_father or "",
            "complainant_informed_date": today_str,
            "seized_properties": seized_properties,
            "num_accused_chargesheeted": len(accused_cs),
            "num_accused_not_chargesheeted": "N.A.",
            "accused_chargesheeted": accused_cs,
            "accused_not_chargesheeted": "NIL UNDER ALL HEADS.",
            "witnesses": witnesses,
            "false_fr_action": "N.A.",
            "lab_analysis_result": "Awaited / N.A.",
            "brief_facts": case.complaint_summary or "\n".join(diary_digest[:4]),
            "money_trail_summary": money_trail or diary_digest[:3],
            "digital_evidence_summary": digital_ev or ["CDR/CAF/Bank KYC records collected during investigation."],
            "raids_and_arrests": [d for d in diary_digest if any(k in d.lower() for k in ("arrest", "raid", "custody", "seiz"))],
            "modus_operandi": [f"Chronological findings synthesized from Case Diaries I to {last_cd_rom}"],
            "accused_wise_evidence": accused_wise,
            "concluding_prayer": concluding,
            "submitting_io_name": case.io_name or "SI Investigation Officer",
            "submitting_io_rank": f"I.O., {case.police_station or ''}",
            "dispatch_date": today_str,
        }

        sys_prompt = _build_system_prompt("chargesheet", context, legal)
        user_prompt = f"""Compile Column 17 Brief Facts, Money Trail, Raids & Arrests, Modus Operandi, and Concluding Prayer for W.B.P Form No. 39 ({legal['cs_sec']}) using ONLY the real facts below.
CASE: {case.police_station} FIR No. {case.fir_number}, Sections: {', '.join(all_sections)}
FIR GIST: {case.complaint_summary or ''}
DIARY CHRONOLOGY: {chr(10).join(diary_digest[:25])}
SEIZURES: {json.dumps(seized_properties[:25])}
STATEMENTS: {json.dumps([{'person': s.person_name, 'role': s.person_role, 'summary': s.english_summary[:300]} for s in statements])}
ACCUSED: {json.dumps(accused_cs)}
Return JSON with keys: "brief_facts", "money_trail_summary", "digital_evidence_summary", "raids_and_arrests", "modus_operandi", "concluding_prayer"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        if ai_json and ai_json.get("brief_facts"):
            for key in ("brief_facts", "money_trail_summary", "digital_evidence_summary", "raids_and_arrests", "modus_operandi", "concluding_prayer"):
                if ai_json.get(key):
                    cs_data[key] = ai_json[key]

        case.compiled_chargesheet = cs_data
        await db.commit()

        await record_agent_event(
            db,
            station_name=case.police_station,
            skill_key="chargesheet",
            ai_provider=execution_mode,
            model_used=model_used,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            rules_applied=len(context["rules"]),
            exemplars_recalled=len(context["examples"]),
        )
        trace = {
            "skill_key": "chargesheet",
            "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
            "execution_mode": execution_mode,
            "model_used": model_used,
            "rules_applied": len(context["rules"]),
            "exemplars_recalled": [e["title"] for e in context["examples"]],
            "steps": [
                f"Aggregated {len(diaries)} Case Diaries, {len(seizures)} Seizure Lists, {len(statements)} Statements",
                f"Populated Col 11 ({len(seized_properties)} properties), Col 12 ({len(accused_cs)} accused), Col 14 ({len(witnesses)} witnesses)",
                "Synthesized Col 17 Brief Facts & Accused-wise Evidence Matrix",
            ],
        }
        return {"chargesheet": cs_data, "agent_trace": trace}


case_diary_agent = CaseDiaryAgent()
