"""Chargesheet structured extraction using local Ollama with deterministic fallback."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

import httpx

from schemas.dtos import CSAccused, CSSeizure, CSSection, CSWitness, ChargesheetStructuredData
from services.ollama_client import ollama_client
from utils.settings import settings

PROMPT = """You are drafting structured data for an official Indian police Final Report / Charge Sheet
(W.B.P Form No. 39, under Section 193 BNSS) for the case supplied below.

STRICT RULES:
- Use ONLY facts present in CASE DETAILS, CASE DIARY ENTRIES, and CASE FILES below.
- NEVER invent names, ages, addresses, dates, account numbers, mobile numbers, IMEIs, PR numbers, or sections.
- Dates must be written dd.mm.yyyy.
- Write formal, factual Indian police-report English, past tense, third person.
- Return valid JSON matching keys: final_report_type, original_or_supplementary, complainant_informed_date,
  seizures, accused, witnesses, lab_result, brief_facts, investigation_sections, continuation_sections, concluding_opinion.

CASE DETAILS:
{case}

CASE DIARY ENTRIES:
{diaries}

CASE FILES AND EVIDENCE:
{case_files}
"""


def _deterministic_chargesheet_data(
    case_info: Dict[str, Any], diary_entries: List[Dict[str, Any]], case_files: List[Dict[str, Any]]
) -> ChargesheetStructuredData:
    brief_facts: List[str] = []
    if case_info.get("complaint_summary"):
        brief_facts.append(
            f"Complainant {case_info.get('complainant_name', 'Informant')} lodged complaint registered as "
            f"{case_info.get('police_station', 'P.S')} Case No. {case_info.get('crime_number', 'N/A')} "
            f"(FIR No. {case_info.get('fir_number', 'N/A')}): {case_info.get('complaint_summary')}"
        )
    else:
        brief_facts.append(
            f"Case registered as {case_info.get('crime_number', 'N/A')} (FIR No. {case_info.get('fir_number', 'N/A')}) "
            f"u/s {', '.join(case_info.get('offense_sections') or ['BNS/BNSS'])}."
        )

    timeline_points: List[str] = []
    seizures: List[CSSeizure] = []
    for idx, d in enumerate(diary_entries, start=1):
        edate = d.get("entry_date") or ""
        summ = (d.get("investigation_summary") or "").strip()
        act = (d.get("action_taken") or "").strip()
        if summ or act:
            timeline_points.append(f"CD #{idx} ({edate}): {summ} Action taken: {act}".strip())
        artifacts = d.get("tech_artifacts") or {}
        if isinstance(artifacts, dict) and isinstance(artifacts.get("seizure_items"), list):
            for item in artifacts["seizure_items"]:
                if isinstance(item, dict) and item.get("description"):
                    seizures.append(
                        CSSeizure(
                            description=str(item.get("description") or ""),
                            pr_no=str(item.get("pr_number") or ""),
                            seized_from=str(item.get("seized_from") or ""),
                        )
                    )

    for cf in case_files:
        details = cf.get("details") if isinstance(cf, dict) else {}
        if isinstance(details, dict) and isinstance(details.get("seizure_items"), list):
            for item in details["seizure_items"]:
                if isinstance(item, dict) and item.get("description"):
                    seizures.append(
                        CSSeizure(
                            description=str(item.get("description") or ""),
                            pr_no=str(item.get("pr_number") or ""),
                            seized_from=str(item.get("seized_from") or ""),
                        )
                    )

    sections_str = ", ".join(case_info.get("offense_sections") or [])
    witnesses = [
        CSWitness(
            name=str(case_info.get("complainant_name") or "Complainant"),
            father_name=str(case_info.get("complainant_father") or ""),
            address=str(case_info.get("complainant_address") or ""),
            evidence_type="Complainant / Informant",
        )
    ]

    return ChargesheetStructuredData(
        final_report_type="Charge Sheet",
        original_or_supplementary="Original",
        seizures=seizures,
        accused=[],
        witnesses=witnesses,
        brief_facts=brief_facts,
        investigation_sections=[
            CSSection(
                heading="Investigation Chronology",
                points=timeline_points[:20] or ["Investigation conducted as per recorded Case Diaries."],
            )
        ],
        continuation_sections=[],
        concluding_opinion=(
            f"Based on the recorded Case Diaries and documentary evidence on record under {sections_str or 'relevant sections'}, "
            f"the Final Report / Charge Sheet (W.B.P Form No. 39) is submitted for kind perusal of the Ld. Court."
        ),
    )


def generate_chargesheet_data(
    case_info: dict, diary_entries: list, case_files: list | None = None
) -> ChargesheetStructuredData:
    files_list = case_files or []
    host = settings.OLLAMA_HOST.rstrip("/")
    reachable, _ = ollama_client._is_tcp_reachable(host, timeout=0.4, use_cache=True)
    if reachable:
        prompt = PROMPT.format(
            case=json.dumps(case_info, default=str, ensure_ascii=False)[:4000],
            diaries=json.dumps(diary_entries, default=str, ensure_ascii=False)[:6000],
            case_files=json.dumps(files_list, default=str, ensure_ascii=False)[:4000],
        )
        payload = {
            "model": settings.OLLAMA_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
            "format": "json",
            "options": {"temperature": 0.1, "num_predict": 1400},
        }
        try:
            with httpx.Client(timeout=httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=2.5)) as client:
                resp = client.post(f"{host}/api/chat", json=payload)
                if resp.status_code == 200:
                    raw = (resp.json().get("message", {}).get("content") or "").strip()
                    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
                    return ChargesheetStructuredData.model_validate_json(raw)
        except Exception:
            pass

    return _deterministic_chargesheet_data(case_info, diary_entries, files_list)
