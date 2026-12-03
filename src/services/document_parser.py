import base64
import io
from pathlib import Path
from typing import Optional, Dict, Any

from docx import Document
from pypdf import PdfReader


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
