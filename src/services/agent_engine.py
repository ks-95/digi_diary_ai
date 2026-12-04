import json
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import Case, CaseDiary, SeizureRecord, StatementRecord
from services.ollama_client import ollama_client
from services.telemetry_service import record_agent_event
from services.training_engine import get_runtime_settings, retrieve_skill_context
from utils.roman import (
    format_indian_date,
    format_minutes_hrs,
    int_to_roman,
    normalize_fir_number,
    parse_time_to_minutes,
)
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
    100% Ollama + Deterministic Rule Engine router (zero 3rd-party cloud AI).
    Tries configured Ollama host/model first and fails over immediately to the
    offline deterministic rule engine if Ollama is not running.
    """
    ai_json = await ollama_client.chat_json(
        messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
        model=cfg["ollama_model"],
        host=cfg["ollama_host"],
    )
    if ai_json:
        return ai_json, "ollama", cfg["ollama_model"]

    return None, "rule_engine", "deterministic-rule-engine"


def _normalize_rank_name(raw_name: Optional[str], raw_rank: Optional[str] = None) -> str:
    name = re.sub(r"\s+", " ", (raw_name or "")).strip(" :-,\t\r\n")
    rank = re.sub(r"\s+", " ", (raw_rank or "")).strip(" :-,\t\r\n")
    if not name:
        return ""
    up_name = name.upper()
    if any(up_name.startswith(p) for p in ("SI ", "S.I", "ASI ", "A.S.I", "INSP", "I.C.", "O.C.")):
        return name
    if rank:
        r_low = rank.lower()
        if "sub-inspector" in r_low or r_low.startswith("si"):
            return f"SI {name}"
        if "assistant sub" in r_low or r_low.startswith("asi"):
            return f"ASI {name}"
        if "inspector" in r_low or r_low == "i":
            return f"Inspector {name}"
        return f"{rank} {name}"
    return name


def _extract_fir_regex(raw_text: str, defaults: Dict[str, str]) -> Dict[str, Any]:
    text = raw_text or ""

    def _find(pattern: str) -> Optional[str]:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        return m.group(1).strip() if m else None

    year = _find(r"Year\s*(?:\([^)]*\))?\s*:\s*(\d{4})")
    raw_fir_no = (
        _find(r"FIR\s*No\.?\s*\([^)]*\)\s*:\s*([A-Z0-9/\-]+)")
        or _find(r"FIR\s*No\.?\s*[:\-]\s*([A-Z0-9/\-]+)")
        or _find(r"Case\s*No\.?\s*[:\-]\s*([A-Z0-9/\-]+)")
        or "01"
    )
    fir_reg = _find(r"FIR\s*Reg\s*No\.?\s*\([^)]*\)\s*:\s*([0-9]+)")
    dt_match = re.search(
        r"Date\s*(?:and|&)\s*Time\s*of\s*FIR[^:]*:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})(?:\s+(\d{1,2}[:.]\d{2}\s*(?:hrs)?))?",
        text,
        flags=re.IGNORECASE,
    )
    fir_date = dt_match.group(1) if dt_match else (_find(r"Date\s*[:\-]\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})") or format_indian_date(date.today()))
    if not year:
        ym = re.search(r"(\d{4})", fir_date)
        year = ym.group(1) if ym else str(date.today().year)
    fir_no = normalize_fir_number(raw_fir_no, year)
    fir_time = (dt_match.group(2) if dt_match and dt_match.group(2) else None) or _find(r"Time\s*(?:\([^)]*\))?\s*:\s*(\d{1,2}[:.]\d{2}\s*(?:hrs)?)") or "12:00 hrs"

    ps = _find(r"P\.?\s*S\.?\s*(?:\([^)]*\))?\s*:\s*([A-Za-z0-9\s.\-/]+?)(?:\s+Year|\s+FIR|\n|$)") or defaults.get("default_police_station", "CYBER CRIME P.S")
    ps_clean = ps.strip().rstrip(".")
    if "cyber crime" in ps_clean.lower() and "p.s" not in ps_clean.lower() and "police station" not in ps_clean.lower():
        ps_display = f"{ps_clean.title()} Police Station"
    else:
        ps_display = ps_clean

    district = _find(r"District\s*(?:\([^)]*\))?\s*:\s*([A-Za-z0-9\s.\-/]+?)(?:\s+P\.?S\.?|\s+Year|\n|$)") or defaults.get("default_district", "JHARGRAM P D")
    gde_entry = _find(r"General\s*Diary\s*Reference[\s\S]{0,120}?Entry\s*No\.?\s*(?:\([^)]*\))?\s*:\s*([A-Z0-9/\-]+)") or _find(r"(?:GDE|Entry)\s*No\.?\s*(?:\([^)]*\))?\s*[:\-]?\s*([A-Za-z0-9/\s.,:-]{2,45})")

    # Five mandatory opening particulars (P.O., D.O., D.R., R.O., I.O.)
    po_dir = _find(r"Direction\s*and\s*distance\s*from\s*P\.?S\.?[^:]*:\s*([^\n]+)")
    po_addr = _find(r"5\.\s*Place\s*of\s*Occurrence[\s\S]{0,260}?Address\s*(?:\([^)]*\))?\s*:\s*([^\n,]+)") or _find(r"(?:Address\s*\([^)]*\)|PO)\s*[:\-]\s*([^\n,]+)")
    if po_addr and po_dir:
        po = f"{po_addr.strip().rstrip(',')} ({po_dir.strip().title()} from PS)"
    else:
        po = (po_addr or po_dir or "As per FIR").strip().rstrip(",")

    do_from = _find(r"Date\s*from\s*(?:\([^)]*\))?\s*:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})")
    do_to = _find(r"Date\s*To\s*(?:\([^)]*\))?\s*:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})")
    if do_from and do_to:
        date_of_occurrence = f"{format_indian_date(do_from)} to {format_indian_date(do_to)}"
    elif do_from:
        date_of_occurrence = format_indian_date(do_from)
    else:
        date_of_occurrence = format_indian_date(fir_date)

    dr_m = re.search(
        r"Information\s*received\s*at\s*P\.?S\.?[\s\S]{0,90}?Date\s*(?:\([^)]*\))?\s*:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})[\s\S]{0,50}?Time\s*(?:\([^)]*\))?\s*:\s*(\d{1,2}[:.]\d{2}\s*(?:hrs)?)",
        text,
        flags=re.IGNORECASE,
    )
    if dr_m:
        date_of_report = f"{format_indian_date(dr_m.group(1))} at {dr_m.group(2).strip()}"
    else:
        date_of_report = f"{format_indian_date(fir_date)} at {fir_time}"

    complainant = (
        _find(r"6\.\s*Complainant[\s\S]{0,90}?Name(?:\s*\([^)]*\))?\s*:\s*([A-Za-z.\s]{3,80})")
        or _find(r"Complainant(?:/Informant)?[^:\n]*:\s*(?:Name\s*:\s*)?([A-Za-z.\s]{3,80})")
        or _find(r"received\s+(?:a\s+written\s+)?complaint\s+from\s+(?:one\s+)?([A-Za-z.\s]{3,60}?)(?:,|\(|S/O|W/O|D/O|\s+of\s+)")
        or "Complainant Name"
    )
    complainant = re.sub(r"\s+", " ", complainant).strip()
    father = _find(r"Father(?:'s)?(?:/Husband's)?\s*Name[^:]*:\s*([^\n(]+)")
    mobile = _find(r"(?:Mobile|Phone)\s*(?:No\.?)?[^:]*:\s*([+\d\-\s]{10,16})")

    # Item 2 NCRB I.I.F.-I section extraction (handles multi-line table rows & inline BNS/IPC/IT Act)
    sections: List[str] = []

    def _add_sec(tag: str) -> None:
        clean_tag = re.sub(r"\s+", " ", tag).strip()
        if clean_tag and clean_tag not in sections:
            sections.append(clean_tag)

    sec_block_m = re.search(r"2\.\s*S\.?No\.?[\s\S]{0,1200}?(?=FIRST\s+INFORMATION\s+REPORT|3\.\s*\(a\))", text, flags=re.IGNORECASE)
    if sec_block_m:
        sb = sec_block_m.group(0)
        lines = [ln.strip() for ln in sb.splitlines() if ln.strip()]
        cur_act = "BNS"
        for ln in lines:
            low_ln = ln.lower()
            if "information technology" in low_ln or "it act" in low_ln:
                cur_act = "IT Act"
            elif "bharatiya nyaya" in low_ln or "(bns)" in low_ln:
                cur_act = "BNS"
            elif "indian penal" in low_ln or "(ipc)" in low_ln:
                cur_act = "IPC"
            elif "arms act" in low_ln:
                cur_act = "Arms Act"
            elif "ndps" in low_ln:
                cur_act = "NDPS Act"
            elif re.fullmatch(r"\d{1,3}[A-Z]?(?:\(\d+\))?", ln, flags=re.IGNORECASE):
                _add_sec(f"{ln} {cur_act}")

    for sec in re.findall(r"\b(\d{1,3}[A-Z]?(?:\(\d+\))?)\s*(?:of\s+)?(?:BNS|IPC)\b", text, flags=re.IGNORECASE):
        code_law = "IPC" if "IPC" in text.upper() and "BNS" not in text.upper() else "BNS"
        _add_sec(f"{sec} {code_law}")
    if re.search(r"\b66\s*D\b", text, flags=re.IGNORECASE):
        _add_sec("66D IT Act")
    if re.search(r"\b66\s*C\b", text, flags=re.IGNORECASE):
        _add_sec("66C IT Act")
    if re.search(r"\b66\s*F\b", text, flags=re.IGNORECASE):
        _add_sec("66F IT Act")
    for m in re.findall(r"U/S\s*[-:]?\s*([0-9()/\s,A-Za-z]+?(?:BNS|IPC))", text, flags=re.IGNORECASE):
        law_lbl = "IPC" if "IPC" in m.upper() else "BNS"
        body = re.sub(r"\b(?:BNS|IPC|of)\b", "", m, flags=re.IGNORECASE)
        for tok in re.split(r"[/,\s]+(?:and\s+)?", body):
            tok_c = tok.strip()
            if re.fullmatch(r"\d{1,3}[A-Z]?(?:\(\d+\))?", tok_c):
                _add_sec(f"{tok_c} {law_lbl}")
    if not sections:
        sections = ["318(4) BNS", "319(2) BNS", "61(2) BNS"]

    ncrp_list = list(dict.fromkeys(re.findall(r"\b([23]\d{13})\b", text)))
    ncrp = _find(r"NCRP\s*(?:Ack\.?\s*No\.?|acknowledg(?:e)?ment\s*(?:number|no\.?))[^0-9]*([0-9]{10,20})") or (ncrp_list[0] if ncrp_list else None)
    amount = _find(r"(?:Rs\.?|₹|rupees)\s*([0-9,]+(?:\.\d{1,2})?/?-?)")
    accounts = list(dict.fromkeys(re.findall(r"(?:A/C|A/c|a/c|Account)\s*(?:No\.?|no\.?)?\s*[-:–]?\s*([0-9]{9,18})", text, flags=re.IGNORECASE)))
    mobiles = list(dict.fromkeys(re.findall(r"\b([6-9]\d{9})\b", text)))
    imeis = list(dict.fromkeys(re.findall(r"\b(\d{15})\b", text)))

    # Reporting Officer (O.C.) & Investigating Officer (I.O.)
    oc_m = re.search(
        r"Signature\s*of\s*Officer\s*in\s*charge[\s\S]{0,160}?Name\s*(?:\([^)]*\))?\s*:\s*([^\n]+?)(?:\n\s*Rank\s*(?:\([^)]*\))?\s*:\s*([^\n]+))?(?:\n|$)",
        text,
        flags=re.IGNORECASE,
    )
    oc_name_raw = oc_m.group(1).strip() if oc_m else None
    oc_rank_raw = oc_m.group(2).strip() if oc_m and oc_m.group(2) else None
    ro_display = _normalize_rank_name(oc_name_raw, None) if oc_name_raw else defaults.get("default_oc_name", "Officer-in-Charge")

    dir_io_m = re.search(
        r"Directed\s*\(Name\s*of\s*I\.?O\.?\)[^:]*:\s*([A-Za-z.\s]{3,60}?)\s*Rank[^:]*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    reg_io_m = re.search(
        r"Registered\s+the\s+case\s+and\s+took\s+up\s+the\s+investigation[^:]*:\s*([A-Za-z.\s]{3,60}?)\s*(?:\(([^)\n]+)\))?(?:/\s*or|\n|$)",
        text,
        flags=re.IGNORECASE,
    )
    item12_io = _find(r"I\.?O\.?\s*[–\-:]\s*([^\n]+)")
    if dir_io_m and dir_io_m.group(1).strip():
        io_name = _normalize_rank_name(dir_io_m.group(1), dir_io_m.group(2))
    elif item12_io:
        io_name = item12_io.strip().rstrip(".")
    elif reg_io_m and reg_io_m.group(1).strip():
        io_name = _normalize_rank_name(reg_io_m.group(1), reg_io_m.group(2) if reg_io_m.lastindex and reg_io_m.lastindex >= 2 else None)
    else:
        io_name = defaults.get("default_io_name", "SI Investigation Officer")

    gist_match = re.search(
        r"12\.\s*First\s*Information\s*contents[^\n]*\n([\s\S]{30,3000}?)(?:\n\s*(?:13\.|Action\s*taken|Place\s*of\s*Issue|\(h\)\s*Occupation))",
        text,
        flags=re.IGNORECASE,
    )
    fir_gist = re.sub(r"-\s*\n\s*", "", gist_match.group(1)).strip() if gist_match else text[:1400].strip()
    fir_gist = re.sub(r"\n+", " ", fir_gist)
    fir_gist = re.sub(r"\s{2,}", " ", fir_gist)

    is_suo_moto = bool(
        re.search(r"suo[\s\-]?moto", text, flags=re.IGNORECASE)
        or (re.search(r"POLICE\s+OFFICER", text, flags=re.IGNORECASE) and re.search(r"^(?:SI|ASI|INSP)", complainant.strip(), flags=re.IGNORECASE))
    )

    accused_profiles = []
    if re.search(r"\bUnknown\b", text, flags=re.IGNORECASE) and not re.findall(r"S\.?\s*No\.?\s*\n?\s*1\s+([A-Z][a-z]+\s+[A-Z][a-z]+)", text):
        accused_profiles.append({"name": "Unknown miscreants", "status": "AT_LARGE", "sections": sections[:]})

    crime_number = f"{ps_clean.split()[0].upper()}-{fir_no}" if ps_clean else f"CASE-{fir_no}"
    legal_code = "CRPC_1973" if ("154 Cr" in text or "Cr.P.C" in text) and "BNSS" not in text.upper() else defaults.get("default_legal_code", "BNSS_2023")

    return {
        "crime_number": crime_number,
        "fir_number": fir_no,
        "fir_reg_no": fir_reg,
        "fir_date": format_indian_date(fir_date),
        "fir_time": fir_time,
        "police_station": ps_display,
        "district": district.strip(),
        "legal_code": legal_code,
        "gde_reference": f"GDE No. {gde_entry}" if gde_entry and "gde" not in gde_entry.lower() else gde_entry,
        "place_of_occurrence": po,
        "complainant_name": complainant,
        "complainant_father": father.strip() if father else None,
        "complainant_phone": mobile.strip() if mobile else None,
        "complainant_address": None,
        "offense_sections": sections,
        "accused_profiles": accused_profiles,
        "fir_particulars": {
            "date_of_occurrence": date_of_occurrence,
            "date_of_report": date_of_report,
            "reporting_officer": ro_display,
            "is_suo_moto": is_suo_moto,
        },
        "financial_artifacts": {
            "defrauded_amount": f"Rs. {amount}" if amount else None,
            "ncrp_ack_no": ncrp,
            "victim_accounts": accounts,
            "beneficiary_accounts": [],
            "suspect_mobiles": [m for m in mobiles if not mobile or m not in mobile],
            "suspect_imeis": imeis,
        },
        "complaint_summary": fir_gist,
        "io_name": io_name,
        "oc_name": ro_display,
        "key_points": [
            f"FIR No. {fir_no} dated {format_indian_date(fir_date)} ({'Suo-Moto FIR' if is_suo_moto else 'Written Complaint'})",
            f"P.O.: {po} | D.O.: {date_of_occurrence}",
            f"Sections: {'/'.join(sections)}",
            f"Complainant: {complainant} | I.O.: {io_name}",
            f"Defrauded Amount: Rs. {amount}" if amount else f"NCRP Ack: {ncrp}" if ncrp else "Facts & leads extracted from Item 12",
        ],
    }


_BANK_SHORT_NAMES = {
    "axis bank": "Axis Bank",
    "bandhan bank": "Bandhan Bank",
    "uco bank": "UCO Bank",
    "state bank of india": "SBI",
    "punjab national bank": "PNB",
    "idbi bank": "IDBI Bank",
    "icici bank": "ICICI Bank",
    "hdfc bank": "HDFC Bank",
    "central bank of india": "Central Bank of India",
    "canara bank": "Canara Bank",
    "bank of maharashtra": "Bank of Maharashtra",
    "bank of maharastra": "Bank of Maharashtra",
    "bank of india": "Bank of India",
    "bank of baroda": "Bank of Baroda",
    "union bank of india": "UBI",
    "indian overseas bank": "Indian Overseas Bank",
    "yes bank": "Yes Bank",
    "indusind bank": "IndusInd Bank",
    "au small finance": "AU Bank",
    "ratnakar bank": "RBL Bank",
}


def _parse_doc_datetime(doc_text: str) -> tuple[Optional[date], Optional[str]]:
    """Extract document/email date and 24-hr 'HH:MM hrs' timestamp if present."""
    text = doc_text or ""
    parsed_date: Optional[date] = None
    parsed_time: Optional[str] = None

    # Email header timestamp e.g. "Thu, 20 Aug 2026 8:49:29 PM +0530" or "20 Aug 2026 20:49:00"
    email_m = re.search(
        r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\s+(\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM)?)",
        text,
        flags=re.IGNORECASE,
    )
    if email_m:
        for dfmt in ("%d %b %Y", "%d %B %Y"):
            try:
                parsed_date = datetime.strptime(email_m.group(1).strip(), dfmt).date()
                break
            except ValueError:
                continue
        mins = parse_time_to_minutes(email_m.group(2))
        if mins is not None:
            parsed_time = format_minutes_hrs(mins)

    if not parsed_date:
        dm = re.search(r"(?:Date|Dated|dtd\.?)\s*[:\-–]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", text, flags=re.IGNORECASE)
        if dm:
            ds = dm.group(1).strip()
            for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%y", "%d/%m/%y"):
                try:
                    parsed_date = datetime.strptime(ds, fmt).date()
                    break
                except ValueError:
                    continue

    if not parsed_time:
        tm = re.search(r"\b(\d{1,2}[:.]\d{2})\s*hrs\b", text, flags=re.IGNORECASE)
        if tm:
            mins = parse_time_to_minutes(tm.group(1))
            if mins is not None:
                parsed_time = format_minutes_hrs(mins)

    return parsed_date, parsed_time


def _extract_clean_body_excerpt(text: str, max_len: int = 550) -> str:
    """Strip noisy office headers/subjects to get a concise, readable factual summary."""
    lines = []
    for raw in (text or "").splitlines():
        ln = raw.strip()
        if not ln:
            continue
        low = ln.lower()
        if any(
            low.startswith(pref)
            for pref in (
                "office of the",
                "to,",
                "case reference:",
                "memo no",
                "dr no",
                "ref no",
                "date:",
                "respected ",
                "sir,",
                "madam,",
            )
        ):
            continue
        lines.append(ln)
    joined = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if len(joined) > max_len:
        joined = joined[:max_len].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
    return joined


def _parse_investigation_document_deterministic(
    *,
    case: Case,
    doc_text: str,
    doc_name: str,
    place: str,
    legal: Dict[str, str],
    fallback_time: str = "12:00 hrs",
) -> Dict[str, Any]:
    """
    Generic, non-hardcoded offline fallback parser when Ollama is unavailable.
    Reads structural fields (To, Subject, Memo/DR No., Date, Time, Legal Section,
    and optional ATM/Account/Mobile entities only when present) for ANY police case.
    """
    text = (doc_text or "").strip()
    lower = text.lower()
    fn_lower = (doc_name or "").lower()
    doc_date, doc_time = _parse_doc_datetime(text)
    entry_time = doc_time or fallback_time

    dr_match = re.search(
        r"(?:DR|Memo|Ref)\s*No\.?\s*[:\-–]?\s*([A-Z0-9/\-]+)(?:\s+(?:Date|dated|dt\.?)[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}))?",
        text,
        flags=re.IGNORECASE,
    )
    dr_no = dr_match.group(1).strip() if dr_match else None
    dr_date = (
        format_indian_date(dr_match.group(2))
        if (dr_match and dr_match.group(2))
        else (format_indian_date(doc_date) if doc_date else None)
    )

    raw_emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    recipient_emails = [
        em for em in dict.fromkeys(raw_emails)
        if not any(x in em.lower() for x in ("policewb", "cybercrimeps", "ps-"))
    ]
    ncrps = list(dict.fromkeys(re.findall(r"\b([23]\d{13})\b", text)))
    mobiles = list(dict.fromkeys(re.findall(r"\b([6-9]\d{9})\b", text)))
    accounts = list(dict.fromkeys(re.findall(r"(?:A/C|A/c|Account)\s*(?:No\.?)?\s*[:\-–]?\s*([0-9]{9,18})", text, flags=re.IGNORECASE)))
    added_secs = list(
        dict.fromkeys(
            re.findall(
                r"add(?:ed|ition\s*of)?\s*(?:Sec(?:tion)?\.?)\s*([0-9]+[A-Z]?(?:\(\d+\))?(?:\s*(?:BNS|IPC))?)",
                text,
                flags=re.IGNORECASE,
            )
        )
    )

    sec_m = re.search(r"(?:Notice|Requisition)?\s*(?:U/S|u/s|under\s+section)\s*[-:]?\s*(\d+(?:\(\d+\))?\s*(?:BNSS|B\.N\.S\.S|Cr\.?P\.?C))", text, flags=re.IGNORECASE)
    cited_section = f"u/s {sec_m.group(1).strip()}" if sec_m else legal["notice_sec"]

    subj_m = re.search(r"(?:Subject|Sub\.?)\s*[:\-]\s*([^\n]+)", text, flags=re.IGNORECASE)
    subject_line = subj_m.group(1).strip().rstrip(".") if subj_m else ""

    to_block_m = re.search(r"(?:^|\n)To\s*,?\s*\n+([\s\S]{3,180}?)(?:\n\s*(?:Subject|Sub\.|Ref|Sir|Madam|Respected)|\n\n)", text, flags=re.IGNORECASE)
    raw_to_lines = [ln.strip(" ,.") for ln in (to_block_m.group(1).splitlines() if to_block_m else []) if ln.strip()]

    # 1. Any Notice / Requisition (Bank, Telecom, Hospital, RTO, Municipal, Employer, Witness u/s 179/35(3), etc.)
    is_notice_like = bool(
        "notice" in lower
        or "requisition" in lower
        or "nodal officer" in lower
        or "authorised officer" in lower
        or ("subject:" in lower and raw_to_lines)
        or "notice" in fn_lower
    ) and not ("superintendent of police" in lower and any(k in lower for k in ("cdr", "sdr", "caf", "imei")))

    if is_notice_like:
        recipient = ""
        # Prefer bank/telecom entity name when recipient block is "The Nodal Officer,\nAXIS BANK"
        if len(raw_to_lines) >= 2 and any(k in raw_to_lines[0].lower() for k in ("nodal officer", "authorised officer", "branch manager")):
            recipient = raw_to_lines[1]
        elif raw_to_lines:
            recipient = ", ".join(raw_to_lines[:2])

        if not recipient or len(recipient) > 85:
            for k_bank, clean_bank in _BANK_SHORT_NAMES.items():
                if k_bank in lower or k_bank in fn_lower:
                    recipient = clean_bank
                    break
        if not recipient:
            recipient = "Concerned Authority"

        short_recipient = _BANK_SHORT_NAMES.get(
            recipient.lower(),
            recipient.title() if recipient.isupper() and len(recipient) > 4 else recipient,
        )
        dr_clause = f" vide DR/Memo No. {dr_no}" + (f" dated {dr_date}" if dr_date else "") if dr_no else ""
        via_email = bool(recipient_emails or "email" in lower)
        email_clause = f" via official email ({', '.join(recipient_emails[:3])})" if recipient_emails else (" via official email" if via_email else "")

        # ATM/CCTV specialized summary ONLY when an ATM withdrawal table is actually in the text
        if "atm" in lower and ("cctv" in lower or "withdrawal" in lower or "atm id" in lower):
            atm_ids: List[str] = []
            tx_dates: List[str] = []
            tx_amounts: List[str] = []
            for m_tx in re.finditer(r"\b([A-Z0-9]{6,14})\s+[A-Z\s&.]{3,35}\s+[\s\S]{0,140}?(\d{2}\.\d{2}\.\d{4})\s+\d{2}:\d{2}:\d{2}\s+(\d+(?:\.\d{1,2})?)\s+([23]\d{13})\b", text):
                atm_ids.append(m_tx.group(1))
                tx_dates.append(m_tx.group(2))
                tx_amounts.append(m_tx.group(3))
            uniq_atms = list(dict.fromkeys(atm_ids))
            uniq_tx_dates = list(dict.fromkeys(tx_dates))
            tx_count = len(tx_dates) or len(ncrps) or len(uniq_atms)
            particulars = (
                f"At the side noted time I issued a notice {cited_section} to the Nodal Officer / Authorised Officer, "
                f"{recipient.title() if recipient.isupper() and len(recipient) > 4 else recipient}{dr_clause}{email_clause}. "
                f"In the said notice, requested production of ATM withdrawal transaction details, complete card particulars, "
                f"account holder KYC details, ATM Electronic Journal (EJ) logs, and CCTV footage"
                f"{f' pertaining to {tx_count} suspected transactions' if tx_count else ''}"
                f"{' at ATM ID(s) ' + ', '.join(uniq_atms[:8]) if uniq_atms else ''}"
                f"{' on ' + ', '.join(uniq_tx_dates[:4]) if uniq_tx_dates else ''}"
                f"{' (amounts including ' + ', '.join('Rs. ' + a for a in tx_amounts[:4]) + ')' if tx_amounts else ''}"
                f"{' linked to NCRP Acknowledgement No(s). ' + ', '.join(ncrps[:5]) if ncrps else ''}. "
                f"Copy of the {'emailed notice' if via_email else 'notice'} is attached herewith this CD."
            )
        elif any(k in lower for k in ("airtel", "jio", "vodafone", "bsnl", "ipdr", "cdr", "caf")):
            particulars = (
                f"By this time I issued a notice {cited_section} to {short_recipient}{dr_clause}{email_clause} "
                f"seeking certified hard copies of CAF, CDR, IPDR, and connected electronic records"
                f"{' for mobile(s) ' + ', '.join(mobiles[:6]) if mobiles else ''} along with mandatory certificate under {legal['ev_cert']}. "
                f"Copy of the notice is attached herewith this CD."
            )
        else:
            # Generic notice for ANY entity: Hospital, RTO, Employer, Bank Account, Witness 179 BNSS, etc.
            body_desc = subject_line or _extract_clean_body_excerpt(text, 400) or "production of relevant documents/information"
            acct_part = f" (A/C No(s): {', '.join(accounts[:5])})" if accounts else ""
            particulars = (
                f"At the side noted time I issued a notice/requisition {cited_section} to {short_recipient}{dr_clause}{email_clause} "
                f"regarding {body_desc}{acct_part}. "
                f"Copy of the {'emailed notice' if via_email else 'notice'} is attached herewith this CD."
            )

        return {
            "doc_type": "notice",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": f"Issued notice {cited_section} to {short_recipient}"[:85],
                "particulars": particulars,
            },
            "attachment": f"Notice {cited_section} to {short_recipient}" + (f" (DR {dr_no})" if dr_no else f" ({doc_name})"),
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 2. Prayer to Superintendent of Police for SDR / CDR / CAF / IMEI
    if ("superintendent of police" in lower or "sp " in lower or "sp," in lower) and any(k in lower for k in ("cdr", "sdr", "caf", "imei")):
        dr_clause = f" vide DR No. {dr_no}" + (f" dated {dr_date}" if dr_date else "") if dr_no else ""
        has_imei = "imei" in lower
        mob_count = len(mobiles)
        particulars = (
            f"At the side noted time submitted a prayer to the Superintendent of Police through proper channel "
            f"requesting SDR, CDR, CAF{', and IMEI search data' if has_imei else ''} "
            f"{f'in respect of {mob_count} suspected mobile number(s) ({chr(44).join(mobiles[:8])}...)' if mob_count > 6 else (f'for mobile number(s) {chr(44).join(mobiles)}' if mobiles else '')}"
            f"{dr_clause} for investigation and tracing of accused persons. Copy of the prayer is attached herewith this CD."
        )
        return {
            "doc_type": "sp_prayer_cdr",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": "Submitted prayer to SP for IMEI / CDR" if has_imei and not mobiles else "Submitted prayer to SP for CDR / CAF",
                "particulars": re.sub(r"\s{2,}", " ", particulars).strip(),
            },
            "attachment": f"SP CDR/IMEI Prayer ({doc_name})",
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 3. Return Report of Police Custody / Court Forwarding
    if "return report" in lower or ("forward" in lower and "custody" in lower):
        summary_excerpt = _extract_clean_body_excerpt(text, 550) or re.sub(r"\s+", " ", text[:550]).strip()
        return {
            "doc_type": "pc_return_report",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": "Submitted PC Return Report before Ld. Court",
                "particulars": (
                    f"By this time prepared and submitted Return Report before the Ld. Court. "
                    f"Particulars: {summary_excerpt}. Copy of the Return Report is attached herewith this CD."
                ),
            },
            "attachment": f"PC Return Report ({doc_name})",
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 4. Court Order (Interim Bail, Further PC, Section Addition, Warrant)
    if ("court order" in lower or "ld. court" in lower or "chief judicial magistrate" in lower or "judicial magistrate" in lower) and ("order" in lower or "granted" in lower or "allowed" in lower or "bail" in lower):
        sec_note = f" Added section(s): {', '.join(added_secs)}." if added_secs else ""
        excerpt = _extract_clean_body_excerpt(text, 550) or re.sub(r"\s+", " ", text[:550]).strip()
        return {
            "doc_type": "court_order",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": f"Received Court Order{' adding ' + ', '.join(added_secs) if added_secs else ''}"[:85],
                "particulars": (
                    f"At the side noted time received copy of the order passed by the Ld. Court and perused the same. "
                    f"{excerpt}.{sec_note} Copy of the court order is attached herewith this CD."
                ),
            },
            "attachment": f"Court Order ({doc_name})",
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 5. Court Prayer / Petition (Section addition, Further PC, Search Warrant, NBW)
    if "prayer" in lower or "petition" in lower:
        excerpt = _extract_clean_body_excerpt(text, 550) or re.sub(r"\s+", " ", text[:550]).strip()
        return {
            "doc_type": "court_prayer",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": subject_line[:80] if subject_line else f"Submitted prayer before Ld. Court ({Path(doc_name).stem[:35]})",
                "particulars": f"At the side noted time submitted formal prayer before the Ld. Court: {excerpt}. Copy of the prayer is attached herewith this CD.",
            },
            "attachment": f"Court Prayer ({doc_name})",
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 6. Statement u/s 180 BNSS / 161 CrPC
    if "180 bnss" in lower or "180 b.n.s.s" in lower or "161 cr" in lower or fn_lower.startswith("statement"):
        person_m = re.search(r"Statement\s+of\s+([A-Za-z.\s]{3,60}?)(?:,|\(|S/O|W/O|D/O|recorded)", text, flags=re.IGNORECASE)
        person = person_m.group(1).strip() if person_m else "Witness"
        excerpt = _extract_clean_body_excerpt(text, 550) or re.sub(r"\s+", " ", text[:550]).strip()
        return {
            "doc_type": "statement",
            "doc_date": doc_date,
            "entry": {
                "time": entry_time,
                "place": place,
                "synopsis": f"Recorded statement of {person}"[:85],
                "particulars": (
                    f"By this time examined {person} and recorded statement {legal['stmt_sec']}. "
                    f"Summary: {excerpt}. Copy of the recorded statement is attached herewith this CD."
                ),
            },
            "attachment": f"Statement of {person} ({doc_name})",
            "mobiles": mobiles,
            "accounts": accounts,
            "added_sections": added_secs,
        }

    # 7. Arrest Memo / Seizure List / Forensic / Injury / Verification / Any General Document
    clean_excerpt = _extract_clean_body_excerpt(text, 550) or re.sub(r"\s+", " ", text[:550]).strip() or f"Processed uploaded investigation document '{doc_name}'."
    clean_title = subject_line or Path(doc_name).stem.replace("_", " ").replace("-", " ").strip()[:65] or "Investigation action"
    if "arrest memo" in lower or "memo of arrest" in lower:
        synopsis = "Prepared Arrest Memo & personal search"
    elif "injury report" in lower or "medical report" in lower or "post-mortem" in lower or "post mortem" in lower:
        synopsis = "Received Medical / Post-Mortem Report"
    elif "cfdeel" in lower or "fsl" in lower or "eraf" in lower:
        synopsis = "Received exhibit acknowledgement from CFDEEL / FSL"
    elif "inspection memo" in lower:
        synopsis = "Prepared Inspection Memo"
    elif "character antecedent" in lower or "address verification" in lower:
        synopsis = "Issued CA & address verification requests"
    else:
        synopsis = clean_title

    return {
        "doc_type": "general_doc",
        "doc_date": doc_date,
        "entry": {
            "time": entry_time,
            "place": place,
            "synopsis": synopsis[:85],
            "particulars": f"By this time perused/processed {doc_name}. {clean_excerpt} Copy of {doc_name} is attached herewith this CD.",
        },
        "attachment": f"Copy of {doc_name}",
        "mobiles": mobiles,
        "accounts": accounts,
        "added_sections": added_secs,
    }


async def _analyze_doc_with_ai_first(
    *,
    case: Case,
    doc_text: str,
    doc_name: str,
    place: str,
    legal: Dict[str, str],
    cfg: Dict[str, str],
    context: Dict[str, Any],
    fallback_time: str,
    use_ai: bool,
) -> tuple[Dict[str, Any], str, str]:
    """
    AI-FIRST document analyzer:
    - Extracts exact dates/times & entities cleanly, then asks local Ollama to
      understand ANY uploaded document (notices, medical/RTO/hospital/bank/court
      reports, arrest memos, general BNS/IPC investigation records) in light of
      this specific Case & learned rules.
    - Falls back to the generic deterministic extractor only when Ollama is offline
      or unavailable.
    """
    det = _parse_investigation_document_deterministic(
        case=case,
        doc_text=doc_text,
        doc_name=doc_name,
        place=place,
        legal=legal,
        fallback_time=fallback_time,
    )
    if not use_ai or not (doc_text or "").strip():
        return det, "rule_engine", "deterministic-rule-engine"

    sys_prompt = _build_system_prompt("subsequent_cd", context, legal)
    detected_date_str = format_indian_date(det["doc_date"]) if det.get("doc_date") else "Same CD Date"
    suggested_time = det["entry"]["time"]
    sections_str = "/".join((case.offense_sections or []) + (case.added_sections or []))
    user_prompt = (
        f"You are assisting the Investigating Officer in {place} Case No. {case.fir_number} "
        f"(Sections: {sections_str}, Complainant: {case.complainant_name}).\n"
        f"CASE GIST: {(case.complaint_summary or '')[:600]}\n\n"
        f"Understand the uploaded document below and convert it into ONE authentic PRB Form No. 43 Case Diary entry row.\n"
        f"Work purely from the facts inside this document (whether it is a notice u/s 94/179/35(3) BNSS, RTO/Hospital/Bank/Telecom requisition, "
        f"court prayer, court order, medical/FSL report, statement, arrest memo, or general criminal record).\n"
        f"Do NOT assume bank/cyber facts if this document is non-cyber.\n\n"
        f"FILENAME: {doc_name}\n"
        f"DETECTED DATE: {detected_date_str} | DETECTED TIME: {suggested_time}\n"
        f"DOCUMENT TEXT:\n{doc_text[:4500]}\n\n"
        "Respond STRICTLY with JSON having keys:\n"
        '- "time": string ("HH:MM hrs", preserve detected time if valid)\n'
        '- "synopsis": concise 4-10 word PRB Form 43 synopsis specific to this document\n'
        '- "particulars": formal police prose starting "At the side noted time..." or "By this time..." citing exact memo/DR no., recipient/authority, key facts, and ending "Copy of the ... is attached herewith this CD."\n'
        '- "attachment": short attachment label\n'
        '- "detected_added_sections": array of strings (only if a court order adds a section, else [])'
    )

    ai_json, mode, model = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
    if ai_json and ai_json.get("synopsis") and ai_json.get("particulars"):
        det["entry"] = {
            "time": str(ai_json.get("time") or suggested_time).strip(),
            "place": place,
            "synopsis": str(ai_json["synopsis"]).strip()[:95],
            "particulars": str(ai_json["particulars"]).strip(),
        }
        if ai_json.get("attachment"):
            det["attachment"] = str(ai_json["attachment"]).strip()[:140]
        for s in ai_json.get("detected_added_sections") or []:
            if s and s not in det["added_sections"]:
                det["added_sections"].append(str(s).strip())
        return det, mode, model

    return det, "rule_engine", "deterministic-rule-engine"


def merge_entries_into_diary(
    existing_entries: List[Dict[str, Any]],
    new_entries: List[Dict[str, Any]],
    place: str,
    closing_time: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Merge additional same-day entries into an existing Case Diary BEFORE 'Closing',
    preserve Entry I ('Opening...' or 'RI'), sort middle rows chronologically by
    hours of entry, update Closing time (+30 min after latest entry), and
    re-number every row cleanly in Roman numerals (I, II, III...).
    """
    if not existing_entries:
        base_rows = list(new_entries)
        closing_row = None
        first_anchor = None
    else:
        first_syn = (existing_entries[0].get("synopsis") or "").strip().lower()
        is_anchor = first_syn.startswith("ri") or first_syn.startswith("opening") or first_syn.startswith("took up")
        first_anchor = dict(existing_entries[0]) if is_anchor else None
        remaining = existing_entries[1:] if is_anchor else list(existing_entries)
        closing_row = None
        middle_existing: List[Dict[str, Any]] = []
        for row in remaining:
            if (row.get("synopsis") or "").strip().lower() == "closing":
                closing_row = dict(row)
            else:
                middle_existing.append(dict(row))
        base_rows = middle_existing + [dict(r) for r in new_entries if (r.get("synopsis") or "").strip().lower() != "closing"]

    indexed = list(enumerate(base_rows))
    indexed.sort(key=lambda pair: (parse_time_to_minutes(pair[1].get("time")) or (900 + pair[0]), pair[0]))
    sorted_middle = [r for _, r in indexed]

    final_rows: List[Dict[str, Any]] = []
    if first_anchor is not None:
        final_rows.append(first_anchor)
    final_rows.extend(sorted_middle)

    last_mins = max([m for m in (parse_time_to_minutes(r.get("time")) for r in final_rows) if m is not None] or [1020])
    existing_close_mins = parse_time_to_minutes(closing_row.get("time")) if closing_row else None
    if closing_time and closing_time.strip():
        close_time_str = closing_time.strip()
    elif existing_close_mins is not None and existing_close_mins > last_mins:
        close_time_str = format_minutes_hrs(existing_close_mins)
    else:
        close_time_str = format_minutes_hrs(min(23 * 60 + 45, last_mins + 30))

    final_rows.append(
        {
            "sl_no": "I",
            "time": close_time_str,
            "place": place,
            "synopsis": "Closing",
            "particulars": f"At the side noted time closing the diary at {place} pending further investigation.",
        }
    )

    for idx, row in enumerate(final_rows, start=1):
        row["sl_no"] = int_to_roman(idx)
    return final_rows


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

        d_date = entry_date or case.complaint_date or date.today()
        fir_date_str = format_indian_date(case.complaint_date) if case.complaint_date else format_indian_date(d_date)
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"
        sections_str = "/".join(case.offense_sections or ["318(4) BNS"])
        fin = dict(case.financial_artifacts or {})
        fpart = fin.get("_fir_particulars") if isinstance(fin.get("_fir_particulars"), dict) else {}

        po_val = case.place_of_occurrence or "As per FIR"
        do_val = fpart.get("date_of_occurrence") or fir_date_str
        dr_val = fpart.get("date_of_report") or f"{fir_date_str} at {case.fir_time or '10:00 hrs'}"
        ro_val = fpart.get("reporting_officer") or case.oc_name or "Officer-in-Charge"
        io_val = case.io_name or cfg.get("default_io_name", "SI Investigation Officer")
        is_suo = bool(fpart.get("is_suo_moto"))

        gist_raw = (case.complaint_summary or "").strip()
        if gist_raw:
            gist_body = gist_raw[0].lower() + gist_raw[1:] if len(gist_raw) > 1 and not gist_raw.startswith(("SI ", "ASI ", "Insp", "One ")) else gist_raw
        else:
            gist_body = (
                f"the complainant {case.complainant_name}"
                f"{' (Mob: ' + case.complainant_phone + ')' if case.complainant_phone else ''} "
                f"lodged a {'suo-moto ' if is_suo else 'written '}complaint regarding commission of the alleged offence(s)."
            )

        reg_line = (
            f"Based on the said {'suo-moto ' if is_suo else ''}written complaint, "
            f"{place} has registered case No- {case.fir_number} dt- {fir_date_str} U/S- {sections_str}."
        )
        opening_text = (
            "This time opening the C.D. for the purpose of investigation.\n"
            "Perused the formal FIR and after perusal the particulars of the offence stand as below-\n"
            f"P.O.- {po_val}\n"
            f"D.O. - {do_val}\n"
            f"D.R. - {dr_val}\n"
            f"R.O.- {ro_val}\n"
            f"I.O. – {io_val}\n"
            f"At the side noted time, after careful perusal of the FIR, the gist of the case stands as {gist_body.rstrip('.')}.\n"
            f"{reg_line}"
        )

        fir_mins = parse_time_to_minutes(case.fir_time) or 645
        close_time = format_minutes_hrs(min(23 * 60 + 45, fir_mins + 90))

        default_entries: List[Dict[str, Any]] = [
            {
                "sl_no": "I",
                "time": case.fir_time or "10:45 hrs",
                "place": place,
                "synopsis": "Opening + Perusal of FIR + Gist of the Case",
                "particulars": opening_text,
            }
        ]
        if extra_notes.strip():
            default_entries.append(
                {
                    "sl_no": "II",
                    "time": format_minutes_hrs(min(23 * 60 + 30, fir_mins + 45)),
                    "place": place,
                    "synopsis": "Initial investigation action",
                    "particulars": (
                        f"By this time {extra_notes.strip()}"
                        if not extra_notes.strip().lower().startswith(("by this time", "at the side noted time"))
                        else extra_notes.strip()
                    ),
                }
            )
        default_entries.append(
            {
                "sl_no": int_to_roman(len(default_entries) + 1),
                "time": close_time,
                "place": place,
                "synopsis": "Closing",
                "particulars": f"At the side noted time closing the diary at {place} pending further investigation.",
            }
        )

        sys_prompt = _build_system_prompt("first_cd", context, legal)
        user_prompt = f"""Draft PRB Form No. 43 Case Diary No. I ({legal['cd_sec']}) strictly using these FIR facts.
Keep Entry I Synopsis EXACTLY "Opening + Perusal of FIR + Gist of the Case" and preserve P.O.- / D.O. - / D.R. - / R.O.- / I.O. – plus gist and closing.
Do NOT invent unperformed steps.
PS: {place} | District: {case.district or ''}
FIR No: {case.fir_number} | Date: {fir_date_str} | Time: {case.fir_time or '10:45 hrs'} | GDE: {case.gde_reference or ''}
P.O.: {po_val} | D.O.: {do_val} | D.R.: {dr_val} | R.O.: {ro_val} | I.O.: {io_val}
Sections: {sections_str}
Complainant: {case.complainant_name} ({'Suo-Moto' if is_suo else 'Private'})
FIR Gist: {case.complaint_summary or ''}
Extra Notes: {extra_notes}

Return JSON with keys "entries" (array of {{sl_no, time, place, synopsis, particulars}}), "attachments", "investigation_summary", "action_taken"."""

        ai_json, execution_mode, model_used = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
        entries = default_entries
        attachments = ["FIR Copy & Written Complaint"]
        if ai_json and isinstance(ai_json.get("entries"), list) and len(ai_json["entries"]) >= 2:
            ai_entries = ai_json["entries"]
            # Always anchor authentic Opening + Closing format
            ai_entries[0]["synopsis"] = "Opening + Perusal of FIR + Gist of the Case"
            if "P.O.-" not in ai_entries[0].get("particulars", ""):
                ai_entries[0]["particulars"] = opening_text
            entries = merge_entries_into_diary(ai_entries[:1], ai_entries[1:-1], place, closing_time=close_time)
            attachments = ai_json.get("attachments") or attachments
            inv_summary = ai_json.get("investigation_summary") or entries[0].get("particulars", "")
            act_taken = ai_json.get("action_taken") or f"Opened CD No. I & took up investigation of Case No. {case.fir_number}."
        else:
            inv_summary = entries[0]["particulars"]
            act_taken = f"Opened CD No. I for {place} Case No. {case.fir_number} dt- {fir_date_str} ({'Suo-Moto' if is_suo else 'Complaint'})."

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
            "steps": [
                "Recall PRB Form 43 CD-I rules",
                "Populate 5-point FIR particulars (P.O./D.O./D.R./R.O./I.O.)",
                "Draft Opening + Perusal + Gist & Closing",
            ],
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

    async def draft_subsequent_cd_batch(
        self,
        db: AsyncSession,
        case: Case,
        documents: Optional[List[Dict[str, Any]]] = None,
        raw_notes: str = "",
        entry_date: Optional[date] = None,
        entry_time: Optional[str] = None,
        closing_time: Optional[str] = None,
        place_of_entry: Optional[str] = None,
        target_mode: str = "auto",
        owner_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Process single notes OR bulk/ZIP uploaded documents (notices, court orders,
        prayers, statements, general case files) with exact same-day vs. new-day progression.
        """
        t0 = time.perf_counter()
        cfg = await get_runtime_settings(db)
        legal = _legal_citations(case.legal_code)
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"
        docs = [d for d in (documents or []) if (d.get("text") or "").strip() or d.get("filename")]

        # 1. Extract structured chronological entries for every uploaded document
        doc_entries: List[Dict[str, Any]] = []
        attachments: List[str] = []
        detected_dates: List[date] = []
        new_mobiles: List[str] = []
        new_accounts: List[str] = []
        suggested_added: List[str] = []

        context_query = (raw_notes or "") + "\n" + "\n".join((d.get("text") or "")[:400] for d in docs[:4])
        context = await retrieve_skill_context(db, "subsequent_cd", context_query, top_k=2, owner_id=owner_id)

        ok_tcp, _ = ollama_client._is_tcp_reachable(cfg["ollama_host"])
        execution_mode = "rule_engine"
        model_used = "deterministic-rule-engine"

        for idx, doc in enumerate(docs):
            fallback_t = entry_time or format_minutes_hrs(min(23 * 60, 615 + idx * 15))
            parsed, doc_mode, doc_model = await _analyze_doc_with_ai_first(
                case=case,
                doc_text=doc.get("text") or "",
                doc_name=doc.get("filename") or f"Document_{idx + 1}",
                place=place,
                legal=legal,
                cfg=cfg,
                context=context,
                fallback_time=fallback_t,
                use_ai=ok_tcp,
            )
            if doc_mode != "rule_engine":
                execution_mode = doc_mode
                model_used = doc_model
            if parsed.get("doc_date"):
                detected_dates.append(parsed["doc_date"])
            row_entry = parsed["entry"]
            if entry_time and len(docs) == 1:
                row_entry["time"] = entry_time.strip()
            doc_entries.append(row_entry)
            if parsed.get("attachment"):
                attachments.append(parsed["attachment"])
            new_mobiles.extend(parsed.get("mobiles") or [])
            new_accounts.extend(parsed.get("accounts") or [])
            suggested_added.extend(parsed.get("added_sections") or [])

        if raw_notes.strip():
            note_txt = raw_notes.strip()
            new_mobiles.extend(re.findall(r"\b([6-9]\d{9})\b", note_txt))
            new_accounts.extend(re.findall(r"(?:A/C|A/c|Account)\s*(?:No\.?)?\s*[:\-–]?\s*([0-9]{9,18})", note_txt, flags=re.IGNORECASE))
            suggested_added.extend(re.findall(r"add(?:ed|ition\s*of)?\s*(?:Sec(?:tion)?\.?)\s*([0-9()]+(?:\s*(?:BNS|IPC))?)", note_txt, flags=re.IGNORECASE))
            note_time = entry_time or format_minutes_hrs(min(23 * 60, 630 + len(doc_entries) * 15))
            body_para = (
                note_txt
                if note_txt.lower().startswith(("by this time", "at the side noted time", "this time"))
                else f"By this time {note_txt[0].lower() + note_txt[1:] if len(note_txt) > 1 else note_txt}"
            )
            note_syn = re.sub(r"\s+", " ", note_txt.splitlines()[0]).strip().rstrip(".")[:70] or "Investigation progress"
            if ok_tcp:
                sys_prompt = _build_system_prompt("subsequent_cd", context, legal)
                user_prompt = (
                    f"You are drafting an entry for {place} Case No. {case.fir_number} (Sections: {'/'.join((case.offense_sections or []) + (case.added_sections or []))}).\n"
                    f"Convert the Investigating Officer's raw note below into one authentic PRB Form No. 43 row using ONLY facts present.\n"
                    f"OFFICER NOTE: {note_txt[:4000]}\n"
                    'Return strictly JSON with keys: "synopsis" (4-10 words), "particulars" (formal police prose starting "By this time..." or "At the side noted time...").'
                )
                ai_note, n_mode, n_model = await _run_ai_json(sys_prompt=sys_prompt, user_prompt=user_prompt, cfg=cfg)
                if ai_note and ai_note.get("synopsis") and ai_note.get("particulars"):
                    note_syn = str(ai_note["synopsis"]).strip()[:95]
                    body_para = str(ai_note["particulars"]).strip()
                    execution_mode = n_mode
                    model_used = n_model

            doc_entries.append(
                {
                    "time": note_time,
                    "place": place,
                    "synopsis": note_syn,
                    "particulars": body_para,
                }
            )

        if not doc_entries:
            doc_entries.append(
                {
                    "time": entry_time or "12:00 hrs",
                    "place": place,
                    "synopsis": "Investigation progress",
                    "particulars": "By this time continued investigation and verified pending leads.",
                }
            )

        d_date = entry_date or (detected_dates[0] if detected_dates else date.today())

        # 2. Decide Same-Day Append vs. New-Day CD
        all_diaries = (
            await db.execute(
                select(CaseDiary)
                .where(CaseDiary.case_id == case.case_id)
                .order_by(CaseDiary.cd_number_int.asc(), CaseDiary.entry_timestamp.asc())
            )
        ).scalars().all()
        prev_cd = all_diaries[-1] if all_diaries else None

        target_append_cd: Optional[CaseDiary] = None
        mode_norm = (target_mode or "auto").strip().lower()
        if mode_norm == "same_day_append":
            same_day = [d for d in all_diaries if d.entry_date == d_date and not d.is_locked]
            if same_day:
                target_append_cd = same_day[-1]
            elif prev_cd and not prev_cd.is_locked:
                target_append_cd = prev_cd
        elif mode_norm == "auto":
            same_day = [d for d in all_diaries if d.entry_date == d_date and not d.is_locked]
            if same_day:
                target_append_cd = same_day[-1]

        # Update case-level sections and artifacts
        suggested_added = list(dict.fromkeys(suggested_added))
        if suggested_added:
            cur_added = list(case.added_sections or [])
            for s in suggested_added:
                if s not in cur_added and s not in (case.offense_sections or []):
                    cur_added.append(s)
            case.added_sections = cur_added

        new_mobiles = list(dict.fromkeys(new_mobiles))
        new_accounts = list(dict.fromkeys(new_accounts))
        tech = {"new_mobiles": new_mobiles, "new_accounts": new_accounts}
        if new_mobiles or new_accounts:
            fin = dict(case.financial_artifacts or {})
            fin["suspect_mobiles"] = list(dict.fromkeys((fin.get("suspect_mobiles") or []) + new_mobiles))
            fin["beneficiary_accounts"] = list(dict.fromkeys((fin.get("beneficiary_accounts") or []) + new_accounts))
            case.financial_artifacts = fin

        if target_append_cd is not None:
            merged_rows = merge_entries_into_diary(
                target_append_cd.entries or [],
                doc_entries,
                place=target_append_cd.place_of_entry or place,
                closing_time=closing_time,
            )
            combined_att = list(dict.fromkeys((target_append_cd.attachments or []) + attachments))
            action_summary = "; ".join(r["synopsis"] for r in doc_entries[:4])
            if len(doc_entries) > 4:
                action_summary += f" (+{len(doc_entries) - 4} more)"
            inv_summary = "\n\n".join(r["particulars"] for r in doc_entries[:4])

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
                "steps": [
                    f"Matched same-day CD #{target_append_cd.cd_number_roman} ({format_indian_date(target_append_cd.entry_date)})",
                    f"Appended {len(doc_entries)} chronological Sl No. entries before Closing",
                ],
            }
            return {
                "append_to_diary_id": str(target_append_cd.diary_id),
                "merge_action": "appended_same_day",
                "docs_processed": len(docs),
                "cd_number_int": target_append_cd.cd_number_int,
                "cd_number_roman": target_append_cd.cd_number_roman,
                "cd_type": target_append_cd.cd_type,
                "entry_date": target_append_cd.entry_date,
                "place_of_entry": target_append_cd.place_of_entry or place,
                "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
                "entries": merged_rows,
                "investigation_summary": inv_summary,
                "action_taken": action_summary,
                "tech_artifacts_obtained": tech,
                "attachments": combined_att,
                "agent_trace": trace,
            }

        # Create NEW CD (reset Sl No. to I with RI)
        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else "I"
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)
        ri_text = f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."

        first_doc_mins = min([m for m in (parse_time_to_minutes(r.get("time")) for r in doc_entries) if m is not None] or [630])
        ri_time = format_minutes_hrs(max(0, first_doc_mins - 30))
        ri_row = {"sl_no": "I", "time": ri_time, "place": place, "synopsis": "RI", "particulars": ri_text}
        entries = merge_entries_into_diary([ri_row], doc_entries, place=place, closing_time=closing_time)

        action_summary = "; ".join(r["synopsis"] for r in doc_entries[:4])
        if len(doc_entries) > 4:
            action_summary += f" (+{len(doc_entries) - 4} more)"
        inv_summary = "\n\n".join(r["particulars"] for r in doc_entries[:4])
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
            "steps": [
                f"Recall CD #{prev_roman} ({prev_date_str})",
                f"Auto-increment to CD #{next_roman} (Sl No. reset to I: RI)",
                f"Processed {len(doc_entries)} chronological investigation action(s) + Closing",
            ],
        }
        return {
            "append_to_diary_id": None,
            "merge_action": "created_new_cd",
            "docs_processed": len(docs),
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
            "action_taken": action_summary,
            "tech_artifacts_obtained": tech,
            "attachments": list(dict.fromkeys(attachments)),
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
        docs = [{"filename": uploaded_doc_name or "note.txt", "text": uploaded_doc_text}] if uploaded_doc_text.strip() or uploaded_doc_name else []
        return await self.draft_subsequent_cd_batch(
            db=db,
            case=case,
            documents=docs,
            raw_notes=raw_notes,
            entry_date=entry_date,
            place_of_entry=place_of_entry,
            target_mode="new_cd",
            owner_id=owner_id,
        )

    async def build_manual_cd_draft(
        self,
        db: AsyncSession,
        case: Case,
        manual_entries: List[Dict[str, Any]],
        mode: str = "same_day_append",
        target_diary_id: Optional[str] = None,
        entry_date: Optional[date] = None,
        place_of_entry: Optional[str] = None,
        closing_time: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build or append manual officer-written Case Diary entries preserving PRB Form 43 rules."""
        place = place_of_entry or case.police_station or "CYBER CRIME P.S"
        d_date = entry_date or date.today()
        cleaned_rows: List[Dict[str, Any]] = []
        attachments: List[str] = []
        for idx, row in enumerate(manual_entries):
            part = (row.get("particulars") or "").strip()
            syn = (row.get("synopsis") or "Investigation entry").strip()
            tm = (row.get("time") or format_minutes_hrs(630 + idx * 30)).strip()
            pl = (row.get("place") or place).strip()
            att = (row.get("attachment") or "").strip()
            if part:
                if att and "attached herewith" not in part.lower():
                    part = f"{part.rstrip('.')}. Copy of {att} is attached herewith this CD."
                cleaned_rows.append({"time": tm, "place": pl, "synopsis": syn, "particulars": part})
                if att:
                    attachments.append(att)

        all_diaries = (
            await db.execute(
                select(CaseDiary)
                .where(CaseDiary.case_id == case.case_id)
                .order_by(CaseDiary.cd_number_int.asc(), CaseDiary.entry_timestamp.asc())
            )
        ).scalars().all()
        prev_cd = all_diaries[-1] if all_diaries else None

        target_cd: Optional[CaseDiary] = None
        if mode == "same_day_append":
            if target_diary_id:
                target_cd = next((d for d in all_diaries if str(d.diary_id) == str(target_diary_id) and not d.is_locked), None)
            if target_cd is None:
                same_day = [d for d in all_diaries if d.entry_date == d_date and not d.is_locked]
                if same_day:
                    target_cd = same_day[-1]
                elif prev_cd and not prev_cd.is_locked:
                    target_cd = prev_cd

        if target_cd is not None:
            merged_rows = merge_entries_into_diary(
                target_cd.entries or [],
                cleaned_rows,
                place=target_cd.place_of_entry or place,
                closing_time=closing_time,
            )
            action_summary = "; ".join(r["synopsis"] for r in cleaned_rows[:4])
            inv_summary = "\n\n".join(r["particulars"] for r in cleaned_rows[:4])
            return {
                "append_to_diary_id": str(target_cd.diary_id),
                "merge_action": "appended_same_day",
                "entries": merged_rows,
                "attachments": list(dict.fromkeys((target_cd.attachments or []) + attachments)),
                "action_taken": action_summary,
                "investigation_summary": inv_summary,
            }

        next_num = (prev_cd.cd_number_int + 1) if prev_cd else 1
        next_roman = int_to_roman(next_num)
        prev_roman = prev_cd.cd_number_roman if prev_cd else "I"
        prev_date_str = format_indian_date(prev_cd.entry_date) if prev_cd else format_indian_date(case.complaint_date)
        ri_text = f"In this Case CD No -{prev_roman} dtd-{prev_date_str} duly submitted by me. By this time resume further investigation of this case."
        first_mins = min([m for m in (parse_time_to_minutes(r.get("time")) for r in cleaned_rows) if m is not None] or [630])
        ri_row = {"sl_no": "I", "time": format_minutes_hrs(max(0, first_mins - 30)), "place": place, "synopsis": "RI", "particulars": ri_text}
        entries = merge_entries_into_diary([ri_row], cleaned_rows, place=place, closing_time=closing_time)
        snaps = _custody_snapshots(case.accused_profiles)
        return {
            "append_to_diary_id": None,
            "merge_action": "created_new_cd",
            "cd_number_int": next_num,
            "cd_number_roman": next_roman,
            "cd_type": "MANUAL_CD",
            "entry_date": d_date,
            "place_of_entry": place,
            "sections_snapshot": list(dict.fromkeys((case.offense_sections or []) + (case.added_sections or []))),
            "arrested_accused": snaps["arrested"],
            "bailed_accused": snaps["bail"],
            "at_large_accused": snaps["at_large"],
            "entries": entries,
            "investigation_summary": "\n\n".join(r["particulars"] for r in cleaned_rows[:4]),
            "action_taken": "; ".join(r["synopsis"] for r in cleaned_rows[:4]) or "Manual Case Diary Entry",
            "tech_artifacts_obtained": {},
            "attachments": attachments,
            "agent_trace": {
                "skill_key": "subsequent_cd",
                "deployment_mode": settings.DEPLOYMENT_MODE.upper(),
                "execution_mode": "manual_officer_entry",
                "model_used": "manual",
                "rules_applied": 0,
                "exemplars_recalled": [],
                "steps": [f"Manual CD #{next_roman} drafted by I.O."],
            },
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
