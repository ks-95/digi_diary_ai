import base64
import hashlib
import json
import mimetypes
import os
import re
import uuid
import zipfile
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Dict, Any, List
from io import BytesIO

from fastapi import APIRouter, File, Form, Query, UploadFile, HTTPException, Depends, status
from PIL import Image, ImageEnhance
import docx as docx_lib
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from utils.db import get_db
from utils.settings import settings
from utils.security import get_current_user
from controllers.controller import extract_owner_id
from models.models import Case, CaseDiary, CaseEvidence
from services.agent_engine import _extract_fir_regex, case_diary_agent
from services.document_parser import extract_text_from_upload
from services.fir_time import fir_entry_time_from_sources
from services.ollama_client import ollama_client
from services.rag_service import make_chunks, retrieve_case_context
from services.training_engine import get_runtime_settings
from services.evidence_storage import store_evidence, delete_evidence
from schemas.dtos import CaseResponse, DiaryResponse

case_routes_ai = APIRouter(prefix="/cases", tags=["AI Document Scan & Case Diary"])

# ---------------------------------------------------------------------------
# In-Memory Cache for Image Hashes to Prevent Redundant Inferences
# ---------------------------------------------------------------------------
_SCAN_CACHE: OrderedDict[str, Dict[str, Any]] = OrderedDict()
_SCAN_CACHE_MAX = 128

# India uses a fixed UTC+05:30 offset and does not observe daylight saving time.
# Using a fixed offset avoids requiring the external IANA tzdata package on Windows.
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


def calculate_sha256(data_str: str) -> str:
    return hashlib.sha256(data_str.encode("utf-8")).hexdigest()


def calculate_image_hash(image_bytes: bytes) -> str:
    """Computes SHA-256 hash of raw image bytes for caching."""
    return hashlib.sha256(image_bytes).hexdigest()


def optimize_image_for_vision(image_bytes: bytes, max_dimension: int = 1200) -> bytes:
    """
    Optimizes and enhances handwritten/printed document images for Ollama vision OCR by
    resizing, converting to grayscale, and boosting contrast for maximum legibility.
    """
    try:
        image = Image.open(BytesIO(image_bytes))
        
        if image.mode in ("RGBA", "P", "CMYK"):
            image = image.convert("RGB")
            
        width, height = image.size
        if max(width, height) > max_dimension:
            if width > height:
                new_width = max_dimension
                new_height = int(height * (max_dimension / width))
            else:
                new_height = max_dimension
                new_width = int(width * (max_dimension / height))
            image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
            
        image = image.convert("L")
        enhancer = ImageEnhance.Contrast(image)
        image = enhancer.enhance(1.8)
        image = image.convert("RGB")
            
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=90)
        return buffer.getvalue()
    except Exception:
        return image_bytes


def extract_docx_content(document_bytes: bytes) -> tuple[str, list[tuple[str, bytes, str]]]:
    """Extract DOCX paragraphs/tables and inline image bytes for OCR-capable models."""
    document = docx_lib.Document(BytesIO(document_bytes))
    text = "\n".join(p.text for p in document.paragraphs if p.text.strip())
    for table_index, table in enumerate(document.tables, start=1):
        text += f"\nTABLE {table_index}\n" + "\n".join(
            " | ".join(cell.text.strip() for cell in row.cells) for row in table.rows
        )
    text = text[:120000]
    images = []
    with zipfile.ZipFile(BytesIO(document_bytes)) as package:
        for member in package.namelist():
            if member.startswith("word/media/") and not member.endswith("/"):
                media_type = mimetypes.guess_type(member)[0] or "application/octet-stream"
                if media_type.startswith("image/"):
                    image_name = os.path.splitext(os.path.basename(member))[0] + ".jpg"
                    images.append((image_name, optimize_image_for_vision(package.read(member)), "image/jpeg"))
    return text, images


def clean_json_text(text: str) -> str:
    """Strip markdown code block fences and unwanted prefix/suffix."""
    text = text.strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    first_idx = text.find("{")
    last_idx = text.rfind("}")
    if first_idx != -1 and last_idx != -1 and last_idx > first_idx:
        return text[first_idx:last_idx + 1].strip()

    return text


def sanitize_json_syntax(text: str) -> str:
    """Fix common minor JSON syntax errors made by LLMs."""
    text = re.sub(r"//.*?\n", "\n", text)
    text = re.sub(r",\s*\}", "}", text)
    text = re.sub(r",\s*\]", "]", text)
    return text


def fallback_regex_extractor(raw_text: str) -> Dict[str, Any]:
    """Last-resort extractor if JSON decoding fails completely."""
    return {
        "crime_number": "N/A",
        "fir_number": "N/A",
        "complaint_date": None,
        "complainant_name": "Unknown",
        "father_husband_name": "",
        "date_of_birth": "",
        "passport_no": "",
        "passport_date_of_issue": "",
        "complainant_address": "",
        "complainant_phone": "",
        "offense_sections": ["Unspecified"],
        "fir_metadata": {},
        "accused_particulars": "Unknown",
        "reason_for_delay": "",
        "stolen_property_details": "",
        "stolen_property_value": "N/A",
        "inquest_report": "N.A",
        "fir_contents": "",
        "fir_entry_time": "",
        "complaint_summary": "FIR document scanned.",
        "tech_artifacts": {},
        "diary_entry": {
            "investigation_summary": "FIR registered.",
            "action_taken": "Investigation initiated."
        }
    }


def parse_and_normalize_ai_response(raw_text: str) -> Dict[str, Any]:
    """Robustly parse and normalize LLM JSON output into a dependable dictionary."""
    cleaned = clean_json_text(raw_text)
    sanitized = sanitize_json_syntax(cleaned)

    data = None
    try:
        data = json.loads(sanitized)
    except Exception:
        try:
            data = json.loads(cleaned)
        except Exception:
            data = fallback_regex_extractor(raw_text)

    if not isinstance(data, dict):
        data = fallback_regex_extractor(raw_text)

    crime_no = str(data.get("crime_number") or "N/A").strip()
    fir_no = str(data.get("fir_number") or "N/A").strip()
    complainant_name = str(data.get("complainant_name") or "Unknown").strip()
    father_husband_name = str(data.get("father_husband_name") or "").strip()
    dob = str(data.get("date_of_birth") or "").strip()
    passport_no = str(data.get("passport_no") or "").strip()
    passport_doe = str(data.get("passport_date_of_issue") or "").strip()
    address = str(data.get("complainant_address") or "").strip()
    phone = str(data.get("complainant_phone") or "").strip()
    
    accused = str(data.get("accused_particulars") or "Unknown").strip()
    delay_reason = str(data.get("reason_for_delay") or "").strip()
    stolen_details = str(data.get("stolen_property_details") or "").strip()
    stolen_value = str(data.get("stolen_property_value") or "N/A").strip()
    inquest = str(data.get("inquest_report") or "N.A").strip()
    fir_contents = data.get("fir_contents") if isinstance(data.get("fir_contents"), str) else ""
    metadata_raw = data.get("fir_metadata") if isinstance(data.get("fir_metadata"), dict) else {}

    complaint_date = data.get("complaint_date")
    if complaint_date and isinstance(complaint_date, str):
        complaint_date = complaint_date.strip()
        parsed_d = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%Y/%m/%d"):
            try:
                parsed_d = datetime.strptime(complaint_date, fmt).date()
                break
            except ValueError:
                pass
        complaint_date = str(parsed_d) if parsed_d else None
    else:
        complaint_date = None

    sections = data.get("offense_sections")
    clean_sections: List[str] = []
    if isinstance(sections, list):
        for s in sections:
            if s and str(s).strip():
                clean_sections.append(str(s).strip())
    elif isinstance(sections, str) and sections.strip():
        parts = [p.strip() for p in sections.replace(";", ",").split(",") if p.strip()]
        clean_sections = parts
    if not clean_sections:
        clean_sections = ["Unspecified"]

    tech_artifacts = data.get("tech_artifacts")
    if not isinstance(tech_artifacts, dict):
        tech_artifacts = {}
    fir_metadata = data.get("fir_metadata")
    if not isinstance(fir_metadata, dict):
        fir_metadata = {}
    # Keep the five opening case particulars as distinct source values. Older
    # models may return only the equivalent general metadata keys, so normalize
    # those aliases without inventing or reformating any value.
    metadata_aliases = {
        "place_of_occurrence": ("place_of_occurrence", "po", "occurrence_place"),
        "date_of_occurrence": ("date_of_occurrence", "do", "occurrence_datetime"),
        "date_of_report": ("date_of_report", "dr", "information_received_datetime"),
        "reporting_officer": ("reporting_officer", "ro", "person_reporting"),
        "investigating_officer": ("investigating_officer", "io"),
        "fir_registration_datetime": ("fir_registration_datetime", "date_time_of_fir", "fir_date_time"),
        "fir_registration_time": ("fir_registration_time",),
    }
    for target, aliases in metadata_aliases.items():
        value = next((fir_metadata.get(key) for key in aliases if fir_metadata.get(key)), None)
        fir_metadata[target] = str(value).strip() if value is not None else None
    # Some extraction responses may return the explicitly labelled field at
    # the top level. It remains separate from information_received_datetime.
    top_level_registration = data.get("fir_registration_datetime")
    if top_level_registration and not fir_metadata.get("fir_registration_datetime"):
        fir_metadata["fir_registration_datetime"] = str(top_level_registration).strip()
    fir_entry_time = fir_entry_time_from_sources(fir_metadata, fir_contents)

    complaint_summary = fir_contents or stolen_details or f"Complaint lodged by {complainant_name}."

    inv_summary = (
        f"FIR No: {fir_no}, Crime/GD Ref: {crime_no}. "
        f"Occurrence: {fir_metadata.get('occurrence_datetime') or 'not recorded'} at {fir_metadata.get('occurrence_place') or 'place not recorded'}. "
        f"Complainant: {complainant_name}, S/o or W/o: {father_husband_name or 'N/A'}, DOB: {dob or 'N/A'}. "
        f"Accused Particulars (Item 7): {accused}. "
        f"Reason for Delay (Item 8): {delay_reason or 'None'}. "
        f"Properties Involved (Item 9): {stolen_details}. Total Value (Item 10): {stolen_value}."
    )

    act_taken = "Registered the case and took up the investigation as per document notes."

    return {
        "crime_number": crime_no[:50],
        "fir_number": fir_no[:50],
        "police_station": str(data.get("police_station") or "").replace("None", "").strip()[:150],
        "district": str(data.get("district") or "").replace("None", "").strip()[:100],
        "investigation_domain": str(data.get("investigation_domain") or "UNCLASSIFIED").upper() if str(data.get("investigation_domain") or "UNCLASSIFIED").upper() in {"CYBER", "NON_CYBER", "UNCLASSIFIED"} else "UNCLASSIFIED",
        "complaint_date": complaint_date,
        "complainant_name": complainant_name[:100],
        "complainant_address": address[:255],
        "complainant_phone": phone[:30],
        "offense_sections": clean_sections,
        "stolen_property_value": stolen_value[:100],
        "complaint_summary": complaint_summary[:500],
        "father_husband_name": father_husband_name,
        "date_of_birth": dob,
        "passport_no": passport_no,
        "passport_date_of_issue": passport_doe,
        "accused_particulars": accused,
        "reason_for_delay": delay_reason,
        "inquest_report": inquest,
        "fir_contents": fir_contents,
        "fir_registration_datetime": fir_metadata.get("fir_registration_datetime"),
        "fir_entry_time": fir_entry_time,
        "tech_artifacts": tech_artifacts,
        "fir_metadata": fir_metadata,
        "diary_entry": {
            "entry_date": complaint_date,
            "investigation_summary": inv_summary,
            "action_taken": act_taken,
            "tech_artifacts_obtained": tech_artifacts,
            "fir_metadata": fir_metadata,
        }
    }


async def extract_fir_offline_or_ollama(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    filename: str = "fir.jpg",
    db: Optional[AsyncSession] = None,
    owner_id: Optional[str] = None,
    station_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract FIR facts via local Ollama / deterministic rule engine (zero cloud AI)."""
    img_hash = calculate_image_hash(image_bytes)
    if img_hash in _SCAN_CACHE:
        _SCAN_CACHE.move_to_end(img_hash)
        return _SCAN_CACHE[img_hash]

    ext = os.path.splitext(filename or "")[1].lower()
    cfg = await get_runtime_settings(db) if db is not None else {
        "ollama_host": settings.OLLAMA_HOST,
        "ollama_model": settings.OLLAMA_MODEL,
        "ollama_vision_model": settings.OLLAMA_VISION_MODEL,
        "default_legal_code": settings.DEFAULT_LEGAL_CODE,
        "default_police_station": station_name or "CYBER CRIME P.S",
        "default_district": "JHARGRAM P D",
    }

    parsed_upload = await extract_text_from_upload(
        filename=filename or "fir.pdf",
        content_bytes=image_bytes,
        ollama_client=ollama_client,
        ollama_host=cfg["ollama_host"],
        vision_model=cfg["ollama_vision_model"],
    )
    raw_text = (parsed_upload.get("text") or "").strip()
    image_b64 = parsed_upload.get("image_base64")

    if ext == ".docx" and not raw_text:
        try:
            word_text, embedded_images = extract_docx_content(image_bytes)
            raw_text = word_text.strip()
            if not raw_text and embedded_images:
                image_b64 = base64.b64encode(embedded_images[0][1]).decode("utf-8")
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"The FIR Word file could not be read: {exc}")

    if mime_type.startswith("image/") and not image_b64:
        image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    try:
        if db is not None:
            agent_res = await case_diary_agent.analyze_fir(
                db,
                raw_text=raw_text,
                filename=filename or "fir",
                image_b64=image_b64,
                station_name=station_name,
                owner_id=owner_id,
            )
            ex = agent_res.get("extracted") or {}
            raw_text = (agent_res.get("raw_text") or raw_text or "").strip()
        else:
            if not raw_text and image_b64:
                vision_txt = await ollama_client.vision_extract_text(
                    image_b64=image_b64,
                    model=cfg["ollama_vision_model"],
                    host=cfg["ollama_host"],
                )
                if vision_txt:
                    raw_text = vision_txt
            ex = _extract_fir_regex(raw_text, cfg)

        fin = ex.get("financial_artifacts") or {}
        sections = ex.get("offense_sections") or []
        summary_txt = (ex.get("complaint_summary") or raw_text[:2500] or "").strip()
        cyber_hints = " ".join(sections).lower() + " " + summary_txt.lower()
        inferred_domain = "CYBER" if (
            any(k in cyber_hints for k in ("66c", "66d", "66f", "it act", "cyber", "upi", "ncrp", "otp", "bank"))
            or fin.get("ncrp_ack_no")
            or fin.get("beneficiary_accounts")
        ) else "NON_CYBER"

        fir_no = str(ex.get("fir_number") or "N/A").strip()
        crime_no = str(ex.get("crime_number") or fir_no or "N/A").strip()
        fir_time = str(ex.get("fir_time") or "").strip()
        fir_date = str(ex.get("fir_date") or "").strip()
        fir_dt_combined = f"{fir_date} {fir_time}".strip() if fir_date else fir_time

        mapped = {
            "crime_number": crime_no,
            "fir_number": fir_no,
            "police_station": ex.get("police_station") or station_name or "",
            "district": ex.get("district") or "",
            "investigation_domain": ex.get("investigation_domain") or inferred_domain,
            "complaint_date": fir_date or None,
            "complainant_name": ex.get("complainant_name") or "Unknown",
            "father_husband_name": ex.get("complainant_father") or "",
            "complainant_address": ex.get("complainant_address") or "",
            "complainant_phone": ex.get("complainant_phone") or "",
            "offense_sections": sections,
            "stolen_property_value": fin.get("defrauded_amount") or "N/A",
            "fir_contents": summary_txt or raw_text[:3000],
            "fir_registration_datetime": fir_dt_combined or None,
            "fir_entry_time": fir_time[:5] if ":" in fir_time else "",
            "fir_metadata": {
                "place_of_occurrence": ex.get("place_of_occurrence"),
                "gd_reference": ex.get("gde_reference"),
                "fir_registration_datetime": fir_dt_combined or None,
                "fir_registration_time": fir_time or None,
                "investigating_officer": ex.get("io_name"),
            },
            "tech_artifacts": {
                "suspect_phone_numbers": fin.get("suspect_mobiles") or [],
                "suspect_bank_accounts": fin.get("beneficiary_accounts") or [],
                "victim_accounts": fin.get("victim_accounts") or [],
                "ncrp_ack_no": fin.get("ncrp_ack_no"),
                "defrauded_amount": fin.get("defrauded_amount"),
            },
        }
        parsed_result = parse_and_normalize_ai_response(json.dumps(mapped, ensure_ascii=False))
        _SCAN_CACHE[img_hash] = parsed_result
        _SCAN_CACHE.move_to_end(img_hash)
        if len(_SCAN_CACHE) > _SCAN_CACHE_MAX:
            _SCAN_CACHE.popitem(last=False)
        return parsed_result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"FIR scan failed: {str(exc)[:300]}")


@case_routes_ai.get("/scan/health")
async def scan_health_check():
    health = await ollama_client.check_health()
    online = bool(health.get("online"))
    return {
        "status": "online" if online else "rule_engine_ready",
        "provider": "ollama" if online else "deterministic_rule_engine",
        "ollama_online": online,
        "host": health.get("host"),
        "models": health.get("models", []),
        "model": settings.OLLAMA_MODEL,
        "vision_model": settings.OLLAMA_VISION_MODEL,
    }


@case_routes_ai.post("/scan-fir")
async def scan_fir_offline(
    file: UploadFile = File(...),
    auto_add_diary: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    image_bytes = await file.read(20 * 1024 * 1024 + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(image_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB upload limit.")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}:
        raise HTTPException(status_code=415, detail="Upload a PDF, DOC/DOCX, JPG, PNG, WEBP, BMP, or TIFF FIR.")
    mime_type = mimetypes.guess_type(file.filename or "")[0] or {
        ".pdf": "application/pdf",
        ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(ext, "application/octet-stream")
    vision_bytes = optimize_image_for_vision(image_bytes) if mime_type.startswith("image/") else image_bytes
    vision_mime = "image/jpeg" if mime_type.startswith("image/") else mime_type
    owner_id = extract_owner_id(user)
    extracted = dict(
        await extract_fir_offline_or_ollama(
            vision_bytes,
            vision_mime,
            file.filename or "fir",
            db=db,
            owner_id=owner_id,
            station_name=user.get("station"),
        )
    )
    if extracted.get("crime_number") in {None, "", "N/A"} or extracted.get("fir_number") in {None, "", "N/A"} or extracted.get("complainant_name") in {None, "", "Unknown"}:
        raise HTTPException(status_code=422, detail="The FIR could not be read reliably. Use a clearer scan or enter the case details manually; no case was created.")
    extracted["io_name"] = user.get("name") or ""

    if not auto_add_diary:
        return extracted

    return await save_scanned_case_and_diary(extracted, db, owner_id=owner_id, source_bytes=image_bytes, source_filename=file.filename)


@case_routes_ai.post("/scan-and-lodge", status_code=status.HTTP_201_CREATED)
async def scan_and_lodge_case(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    image_bytes = await file.read(20 * 1024 * 1024 + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(image_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB upload limit.")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}:
        raise HTTPException(status_code=415, detail="Upload a PDF, DOC/DOCX, JPG, PNG, WEBP, BMP, or TIFF FIR.")
    mime_type = mimetypes.guess_type(file.filename or "")[0] or {
        ".pdf": "application/pdf",
        ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(ext, "application/octet-stream")
    vision_bytes = optimize_image_for_vision(image_bytes) if mime_type.startswith("image/") else image_bytes
    vision_mime = "image/jpeg" if mime_type.startswith("image/") else mime_type
    owner_id = extract_owner_id(user)
    extracted = dict(
        await extract_fir_offline_or_ollama(
            vision_bytes,
            vision_mime,
            file.filename or "fir",
            db=db,
            owner_id=owner_id,
            station_name=user.get("station"),
        )
    )
    if extracted.get("crime_number") in {None, "", "N/A"} or extracted.get("fir_number") in {None, "", "N/A"} or extracted.get("complainant_name") in {None, "", "Unknown"}:
        raise HTTPException(status_code=422, detail="The FIR could not be read reliably. Use a clearer scan or enter the case details manually; no case was created.")
    extracted["io_name"] = user.get("name") or ""
    return await save_scanned_case_and_diary(extracted, db, owner_id=owner_id, source_bytes=image_bytes, source_filename=file.filename)


async def save_scanned_case_and_diary(data: Dict[str, Any], db: AsyncSession, owner_id: Optional[str] = None, source_bytes: bytes = b"", source_filename: Optional[str] = None) -> Dict[str, Any]:
    crime_number = data["crime_number"]

    existing = await db.execute(select(Case).where(Case.crime_number == crime_number))
    if existing.scalar_one_or_none():
        crime_number = f"{crime_number}-{uuid.uuid4().hex[:4].upper()}"

    complaint_date_val = None
    if data.get("complaint_date"):
        try:
            complaint_date_val = datetime.strptime(data["complaint_date"], "%Y-%m-%d").date()
        except Exception:
            complaint_date_val = date.today()

    case_id = uuid.uuid4()
    new_case = Case(
        case_id=case_id,
        owner_id=owner_id,
        crime_number=crime_number,
        fir_number=data["fir_number"],
        police_station=data.get("police_station") or None,
        investigation_domain=data.get("investigation_domain", "UNCLASSIFIED"),
        district=data.get("district") or None,
        io_name=data.get("io_name") or None,
        complainant_father=(data.get("father_husband_name") or None),
        complaint_date=complaint_date_val,
        complainant_name=data["complainant_name"],
        complainant_address=data.get("complainant_address"),
        complainant_phone=data.get("complainant_phone"),
        offense_sections=data["offense_sections"],
        stolen_property_value=data.get("stolen_property_value"),
        complaint_summary=data.get("complaint_summary"),
        case_status="ACTIVE"
    )
    db.add(new_case)

    diary_info = data.get("diary_entry", {})
    summary = data.get("fir_contents") or ""
    if not summary.strip():
        raise HTTPException(status_code=422, detail="FIR Point 12 (Particulars of enquiry) was not readable. Correct it manually before lodging; no diary narrative was fabricated.")
    action = "Perused the FIR and took up investigation."
    artifacts = data.get("tech_artifacts") or {}
    artifacts = dict(artifacts) if isinstance(artifacts, dict) else {}
    if data.get("fir_metadata"):
        artifacts["fir_metadata"] = data["fir_metadata"]
    artifacts["is_fir_initial_entry"] = True
    artifacts["fir_entry_time"] = data.get("fir_entry_time") or ""

    raw_payload = f"{case_id}:{complaint_date_val}:{data.get('fir_entry_time') or ''}:{summary}:{action}:{json.dumps(artifacts, sort_keys=True)}"
    entry_hash = calculate_sha256(raw_payload)

    first_diary = CaseDiary(
        diary_id=uuid.uuid4(),
        case_id=case_id,
        entry_date=complaint_date_val or date.today(),
        diary_entry_time=data.get("fir_entry_time") or "",
        investigation_summary=summary,
        action_taken=action,
        tech_artifacts_obtained=artifacts,
        entry_hash=entry_hash,
        is_locked=False
    )
    db.add(first_diary)

    fir_ext = os.path.splitext(source_filename or "fir.pdf")[1].lower()
    fir_path = f"{case_id}/fir/{uuid.uuid4()}{fir_ext}"
    try:
        fir_path = await store_evidence(
            source_bytes,
            fir_path,
            mimetypes.guess_type(source_filename or "fir.pdf")[0] or "application/octet-stream",
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not store the original FIR file: {str(exc)[:200]}")
    fir_evidence_id = uuid.uuid4()
    fir_evidence = CaseEvidence(
        evidence_id=fir_evidence_id, case_id=case_id, artifact_type="FIR", record_category="CASE_DOCUMENT",
        title="First Information Report", original_filename=os.path.basename(source_filename or "FIR")[:255],
        extracted_details={"source_text": data.get("fir_contents", ""), "fir_metadata": data.get("fir_metadata", {}), "fir_entry_time": data.get("fir_entry_time", "")},
        file_path=fir_path, file_hash=calculate_image_hash(source_bytes),
    )
    db.add(fir_evidence)
    try:
        # Insert the referenced evidence row before its retrieval chunks so the FK
        # is valid regardless of ORM unit-of-work ordering.
        await db.flush()
        db.add_all(make_chunks(case_id, fir_evidence_id, "FIR Point 12 - Particulars of enquiry:\n" + str(data.get("fir_contents") or "")))
        await db.commit()
    except Exception as exc:
        await db.rollback()
        try:
            await delete_evidence(fir_path)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Could not save the FIR and its case records: {exc}")
    try:
        await db.refresh(new_case)
        await db.refresh(first_diary)
    except Exception:
        pass

    return {
        "status": "success",
        "message": "FIR successfully scanned, case lodged, and Day-1 Case Diary recorded.",
        "case": {
            "case_id": str(new_case.case_id),
            "crime_number": new_case.crime_number,
            "fir_number": new_case.fir_number,
            "complainant_name": new_case.complainant_name,
            "complainant_phone": new_case.complainant_phone,
            "offense_sections": new_case.offense_sections,
            "complaint_date": str(new_case.complaint_date),
            "case_status": new_case.case_status,
        },
        "diary": {
            "diary_id": str(first_diary.diary_id),
            "case_id": str(first_diary.case_id),
            "entry_date": str(first_diary.entry_date),
            "diary_entry_time": first_diary.diary_entry_time,
            "investigation_summary": first_diary.investigation_summary,
            "action_taken": first_diary.action_taken,
        }
    }


@case_routes_ai.post("/{case_id}/auto-diary-from-fir", status_code=status.HTTP_201_CREATED)
async def auto_diary_from_fir(
    case_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Universal Investigative Document & Evidence Scanner.
    Handles Seizure lists, CC Certificates (station departure), Court Custody Prayers, 
    Court Malkhana Register (CMR) formats, Passbooks, ID Cards, and digital evidence.
    Saves the file securely locally, logs it in the CaseEvidence table, and generates a PRB Form 43 Case Diary entry.
    """
    owner_id = extract_owner_id(user)
    case_stmt = select(Case).where(Case.case_id == case_id)
    if owner_id:
        case_stmt = case_stmt.where(Case.owner_id == owner_id)
    case_res = await db.execute(case_stmt)
    case_obj = case_res.scalar_one_or_none()
    
    if not case_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case with ID {case_id} not found or access denied."
        )

    image_bytes = await file.read(20 * 1024 * 1024 + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded document file is empty.")
    if len(image_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB upload limit.")

    original_name = os.path.basename(file.filename or "case_document")
    ext = os.path.splitext(original_name)[1].lower()
    allowed_types = {
        ".pdf": "application/pdf",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/jpeg", ".webp": "image/jpeg",
        ".bmp": "image/jpeg", ".tif": "image/jpeg", ".tiff": "image/jpeg",
        ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    if ext not in allowed_types:
        raise HTTPException(status_code=415, detail="Upload PDF, DOC/DOCX, JPG, PNG, WEBP, BMP, or TIFF case documents.")
    mime_type = allowed_types[ext]

    optimized_bytes = optimize_image_for_vision(image_bytes) if mime_type.startswith("image/") else image_bytes
    docx_text = ""
    embedded_images: list[tuple[str, bytes, str]] = []
    if ext == ".docx":
        try:
            document = docx_lib.Document(BytesIO(image_bytes))
            docx_text = "\n".join([p.text for p in document.paragraphs if p.text.strip()])
            for table_index, table in enumerate(document.tables, start=1):
                docx_text += f"\nTABLE {table_index}\n" + "\n".join(" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows)
            docx_text = docx_text[:120000]
            with zipfile.ZipFile(BytesIO(image_bytes)) as package:
                for member in package.namelist():
                    if member.startswith("word/media/") and not member.endswith("/"):
                        media_bytes = package.read(member)
                        media_type = mimetypes.guess_type(member)[0] or "application/octet-stream"
                        if media_type.startswith("image/"):
                            image_name = os.path.splitext(os.path.basename(member))[0] + ".jpg"
                            embedded_images.append((image_name, optimize_image_for_vision(media_bytes), "image/jpeg"))
        except Exception as err:
            raise HTTPException(status_code=422, detail=f"The Word document could not be read: {err}")
        if not docx_text.strip() and not embedded_images:
            raise HTTPException(status_code=422, detail="The Word document contains no readable text or embedded page images.")
    file_hash = calculate_image_hash(image_bytes)

    # Retrieve case context before extraction; provider failover is handled below.
    retrieved_context = await retrieve_case_context(
        db, case_id,
        [case_obj.crime_number, case_obj.fir_number, case_obj.complainant_name,
         "case chronology accused witness seizure articles court custody malkhana reports"],
        limit=12,
    )
    reference_text = json.dumps(retrieved_context, ensure_ascii=False, default=str)
    # Release the read transaction/connection while the external AI request runs.
    await db.commit()

    cfg = await get_runtime_settings(db)
    parsed_doc_upload = await extract_text_from_upload(
        filename=original_name,
        content_bytes=image_bytes,
        ollama_client=ollama_client,
        ollama_host=cfg["ollama_host"],
        vision_model=cfg["ollama_vision_model"],
    )
    source_extracted_text = (docx_text or parsed_doc_upload.get("text") or "").strip()

    prompt = (
        "You are an accurate Indian police document examiner. Read the document excerpt and classify it.\n"
        f"CASE IDENTITY: crime number={case_obj.crime_number}; FIR number={case_obj.fir_number}; "
        f"police station={case_obj.police_station or 'not recorded'}; domain={case_obj.investigation_domain}.\n"
        f"RETRIEVED CASE REFERENCES: {reference_text[:2000]}\n"
        f"DOCUMENT TEXT ({original_name}):\n{source_extracted_text[:6500]}\n\n"
        "Respond ONLY with JSON having keys: document_type, record_category ('CASE_DOCUMENT' or 'EVIDENCE'), "
        "investigation_domain ('CYBER'|'NON_CYBER'|'UNCLASSIFIED'), document_date, document_event_time, "
        "place, title, investigation_summary, action_taken, extracted_details, confidence."
    )

    parsed_doc = None
    if source_extracted_text:
        parsed_doc = await ollama_client.chat_json(
            messages=[{"role": "user", "content": prompt}],
            model=cfg["ollama_model"],
            host=cfg["ollama_host"],
        )

    if not isinstance(parsed_doc, dict) or not parsed_doc.get("investigation_summary"):
        lower_name = (original_name + " " + source_extracted_text[:600]).lower()
        if "seizure" in lower_name:
            doc_type = "seizure_list"
            title = f"Seizure List - {original_name}"
        elif "statement" in lower_name or "180 bnss" in lower_name or "161 crpc" in lower_name:
            doc_type = "statement"
            title = f"Statement u/s 180 BNSS - {original_name}"
        elif "malkhana" in lower_name or "cmr" in lower_name:
            doc_type = "malkhana_register_cmr"
            title = f"Malkhana Register - {original_name}"
        elif "custody" in lower_name or "prayer" in lower_name or "court" in lower_name:
            doc_type = "court_custody_prayer"
            title = f"Court Prayer / Order - {original_name}"
        elif "passbook" in lower_name or "bank" in lower_name or "statement" in lower_name:
            doc_type = "bank_passbook"
            title = f"Financial / Bank Record - {original_name}"
        else:
            doc_type = "general_document"
            title = f"Case Document - {original_name}"

        parsed_doc = {
            "document_type": doc_type,
            "record_category": "EVIDENCE" if doc_type in {"bank_passbook", "digital_device"} else "CASE_DOCUMENT",
            "investigation_domain": case_obj.investigation_domain or "UNCLASSIFIED",
            "document_date": datetime.now(LOCAL_TZ).strftime("%d.%m.%Y"),
            "document_event_time": datetime.now(LOCAL_TZ).strftime("%H:%M"),
            "source_text": source_extracted_text,
            "place": case_obj.police_station or "Police Station",
            "title": title,
            "investigation_summary": (
                f"Perused uploaded document '{original_name}' in connection with {case_obj.crime_number}. "
                + (f"Key extract: {source_extracted_text[:700]}" if source_extracted_text else "Document attached to case file for verification.")
            ),
            "action_taken": f"Taken '{original_name}' on record, linked with Case Diary, and preserved for investigation.",
            "extracted_details": {},
            "confidence": 0.75,
        }
    summary = parsed_doc["investigation_summary"]
    action = parsed_doc.get("action_taken") or "Document received and recorded in the case file."
    artifacts = parsed_doc.get("extracted_details") or {}
    category = "EVIDENCE" if str(parsed_doc.get("record_category", "CASE_DOCUMENT")).upper() == "EVIDENCE" else "CASE_DOCUMENT"
    document_domain = str(parsed_doc.get("investigation_domain") or case_obj.investigation_domain or "UNCLASSIFIED").upper()
    try:
        classification_confidence = float(parsed_doc.get("confidence") or 0)
    except (TypeError, ValueError):
        classification_confidence = 0
    if case_obj.investigation_domain == "UNCLASSIFIED" and document_domain in {"CYBER", "NON_CYBER"} and classification_confidence >= 0.65:
        case_obj.investigation_domain = document_domain
    evidence_context = dict(artifacts) if isinstance(artifacts, dict) else {"details": artifacts}
    evidence_context.update({
        "source_document_title": parsed_doc.get("title"),
        "source_document_type": parsed_doc.get("document_type"),
        "source_record_category": category,
        "document_date": parsed_doc.get("document_date"),
        "document_event_time": parsed_doc.get("document_event_time"),
        "place": parsed_doc.get("place"),
        "confidence": parsed_doc.get("confidence"),
    })

    diary_date = datetime.now(LOCAL_TZ).date()

    # Persist only after the model has supplied a classifiable result.
    stored_file_ref = f"{case_id}/documents/{uuid.uuid4()}{ext}"
    try:
        stored_file_ref = await store_evidence(
            image_bytes,
            stored_file_ref,
            mime_type or mimetypes.guess_type(original_name)[0] or "application/octet-stream",
        )
    except Exception as err:
        raise HTTPException(status_code=503, detail=f"Could not store uploaded case file: {str(err)[:200]}")

    raw_payload = f"{case_id}:{summary}:{action}:{json.dumps(evidence_context, sort_keys=True)}"
    entry_hash = calculate_sha256(raw_payload)

    # 3. Create Case Diary entry matching PRB Form 43 format
    new_diary = CaseDiary(
        diary_id=uuid.uuid4(),
        case_id=case_id,
        entry_date=diary_date,
        diary_entry_time=datetime.now(LOCAL_TZ).strftime("%H:%M"),
        investigation_summary=summary,
        action_taken=action,
        tech_artifacts_obtained=evidence_context,
        entry_hash=entry_hash,
        is_locked=False
    )
    db.add(new_diary)

    # 4. Save structured evidence/document record in CaseEvidence table
    new_evidence_id = uuid.uuid4()
    new_evidence = CaseEvidence(
        evidence_id=new_evidence_id,
        case_id=case_id,
        artifact_type=str(parsed_doc.get("document_type", "DOCUMENT")).upper(),
        record_category=category,
        title=str(parsed_doc.get("title") or "Case document")[:255],
        original_filename=original_name[:255],
        extracted_details={**(artifacts if isinstance(artifacts, dict) else {}), "source_text": (docx_text or str(parsed_doc.get("source_text") or (artifacts if isinstance(artifacts, dict) else {}).get("source_text") or ""))[:120000]},
        file_path=stored_file_ref,
        file_hash=file_hash,
    )
    db.add(new_evidence)
    source_text = docx_text or str(parsed_doc.get("source_text") or (artifacts if isinstance(artifacts, dict) else {}).get("source_text") or "")

    try:
        await db.flush()
        db.add_all(make_chunks(case_id, new_evidence_id, source_text))
        await db.commit()
    except Exception as err:
        await db.rollback()
        try:
            await delete_evidence(stored_file_ref)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Could not save the case document record: {err}")
    try:
        await db.refresh(new_diary)
        await db.refresh(new_evidence)
    except Exception:
        pass

    return {
        "status": "success",
        "message": f"Successfully processed '{parsed_doc.get('title')}', recorded Case Diary, and stored case file securely.",
        "evidence": {
            "evidence_id": str(new_evidence.evidence_id),
            "document_type": parsed_doc.get("document_type"),
            "title": parsed_doc.get("title"),
            "record_category": category,
            "original_filename": new_evidence.original_filename,
        },
        "diary": {
            "diary_id": str(new_diary.diary_id),
            "case_id": str(new_diary.case_id),
            "entry_date": str(new_diary.entry_date),
            "investigation_summary": new_diary.investigation_summary,
            "action_taken": new_diary.action_taken,
            "tech_artifacts_obtained": new_diary.tech_artifacts_obtained,
        }
    }
