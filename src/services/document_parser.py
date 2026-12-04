import base64
import io
import zipfile
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

from docx import Document
from pypdf import PdfReader


_SUPPORTED_UPLOAD_EXTS = {
    ".txt", ".md", ".csv", ".log", ".json",
    ".docx", ".pdf",
    ".png", ".jpg", ".jpeg", ".webp", ".bmp",
}


async def extract_text_from_upload(
    filename: str,
    content_bytes: bytes,
    ollama_client=None,
    ollama_host: Optional[str] = None,
    vision_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract text from PDF, DOCX, TXT/MD/JSON, or Image uploads."""
    ext = Path(filename or "upload.txt").suffix.lower()
    result: Dict[str, Any] = {
        "filename": filename,
        "ext": ext,
        "text": "",
        "page_count": 1,
        "is_scanned": False,
        "image_base64": None,
        "notes": [],
    }

    if ext in (".txt", ".md", ".csv", ".log", ".json"):
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                result["text"] = content_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        return result

    if ext == ".docx":
        doc = Document(io.BytesIO(content_bytes))
        parts = []
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text.strip())
        for t_idx, table in enumerate(doc.tables, start=1):
            table_lines = [f"[Table {t_idx}]"]
            for row in table.rows:
                cells = [c.text.replace("\n", " ").strip() for c in row.cells]
                if any(cells):
                    table_lines.append(" | ".join(cells))
            if len(table_lines) > 1:
                parts.append("\n".join(table_lines))
        result["text"] = "\n\n".join(parts)
        return result

    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(content_bytes))
        result["page_count"] = len(reader.pages)
        pages_text = []
        for i, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(f"--- Page {i} ---\n{txt}")
        extracted = "\n\n".join(pages_text)
        if len(extracted.strip()) < 60:
            result["is_scanned"] = True
            result["notes"].append(
                "PDF appears to have little or no selectable text (scanned/handwritten document)."
            )
            for page in reader.pages:
                images = getattr(page, "images", None) or []
                if images:
                    img_b64 = base64.b64encode(images[0].data).decode("utf-8")
                    result["image_base64"] = img_b64
                    if ollama_client and ollama_host and vision_model:
                        vision_res = await ollama_client.vision_extract_text(
                            image_b64=img_b64,
                            model=vision_model,
                            host=ollama_host,
                        )
                        if vision_res:
                            extracted = vision_res
                            result["notes"].append("Extracted text via Ollama Vision model.")
                    break
        result["text"] = extracted
        return result

    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        img_b64 = base64.b64encode(content_bytes).decode("utf-8")
        result["is_scanned"] = True
        result["image_base64"] = img_b64
        if ollama_client and ollama_host and vision_model:
            vision_res = await ollama_client.vision_extract_text(
                image_b64=img_b64,
                model=vision_model,
                host=ollama_host,
            )
            if vision_res:
                result["text"] = vision_res
                result["notes"].append("Extracted text via Ollama Vision model.")
            else:
                result["notes"].append("Ollama Vision unavailable; image preserved.")
        return result

    result["text"] = content_bytes.decode("utf-8", errors="ignore")
    return result


async def extract_documents_from_uploads(
    files: List[Tuple[str, bytes]],
    ollama_client=None,
    ollama_host: Optional[str] = None,
    vision_model: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Parse a batch of uploaded documents and transparently unpack .zip archives
    (e.g., bulk bank notices, court orders, statements) into ordered document dicts.
    """
    expanded: List[Tuple[str, bytes]] = []
    for fname, raw_bytes in files:
        if not raw_bytes:
            continue
        ext = Path(fname or "upload.txt").suffix.lower()
        if ext == ".zip":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    for info in sorted(zf.infolist(), key=lambda x: x.filename.lower()):
                        if info.is_dir():
                            continue
                        member_name = Path(info.filename).name
                        if not member_name or member_name.startswith(".") or "__MACOSX" in info.filename:
                            continue
                        m_ext = Path(member_name).suffix.lower()
                        if m_ext in _SUPPORTED_UPLOAD_EXTS:
                            expanded.append((member_name, zf.read(info.filename)))
            except zipfile.BadZipFile:
                continue
        else:
            expanded.append((fname or "document.txt", raw_bytes))

    results: List[Dict[str, Any]] = []
    for fname, raw_bytes in expanded:
        parsed = await extract_text_from_upload(
            filename=fname,
            content_bytes=raw_bytes,
            ollama_client=ollama_client,
            ollama_host=ollama_host,
            vision_model=vision_model,
        )
        results.append(parsed)
    return results
