import json
import re
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from utils.settings import settings


def _clean_json_text(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _is_tcp_reachable(url: str, timeout: float = 0.8) -> Tuple[bool, Optional[str]]:
    """Fast TCP probe so offline/blocked Ollama hosts fail in <1s without hanging httpx."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        if host.lower() == "localhost":
            host = "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 11434)
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True, None
    except Exception as exc:
        return False, str(exc)


class OllamaService:
    """Async client for local Ollama REST API with graceful offline handling."""

    async def check_health(self, host: Optional[str] = None) -> Dict[str, Any]:
        target_host = (host or settings.OLLAMA_HOST).rstrip("/")
        reachable, tcp_err = _is_tcp_reachable(target_host)
        if not reachable:
            return {
                "online": False,
                "host": target_host,
                "models": [],
                "error": tcp_err,
            }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.5, connect=1.5)) as client:
                resp = await client.get(f"{target_host}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
                    return {
                        "online": True,
                        "host": target_host,
                        "models": models,
                        "error": None,
                    }
                return {
                    "online": False,
                    "host": target_host,
                    "models": [],
                    "error": f"HTTP {resp.status_code}",
                }
        except Exception as exc:
            return {
                "online": False,
                "host": target_host,
                "models": [],
                "error": str(exc),
            }

    async def chat_json(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        host: Optional[str] = None,
        schema: Optional[Dict[str, Any]] = None,
        timeout: float = 45.0,
    ) -> Optional[Dict[str, Any]]:
        target_host = (host or settings.OLLAMA_HOST).rstrip("/")
        reachable, _ = _is_tcp_reachable(target_host)
        if not reachable:
            return None
        target_model = model or settings.OLLAMA_MODEL
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "stream": False,
            "format": schema if schema else "json",
            "options": {"temperature": 0.15, "num_predict": 900},
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=2.5)
            ) as client:
                resp = await client.post(f"{target_host}/api/chat", json=payload)
                if resp.status_code != 200:
                    return None
                data = resp.json()
                content = data.get("message", {}).get("content", "")
                cleaned = _clean_json_text(content)
                return json.loads(cleaned)
        except Exception:
            return None

    async def vision_extract_text(
        self,
        image_b64: str,
        prompt: Optional[str] = None,
        model: Optional[str] = None,
        host: Optional[str] = None,
        timeout: float = 120.0,
    ) -> Optional[str]:
        target_host = (host or settings.OLLAMA_HOST).rstrip("/")
        reachable, _ = _is_tcp_reachable(target_host)
        if not reachable:
            return None
        target_model = model or settings.OLLAMA_VISION_MODEL
        ask = prompt or (
            "Transcribe all text, headings, sections, dates, numbers, and handwritten or "
            "printed fields from this police/legal document accurately."
        )
        payload = {
            "model": target_model,
            "prompt": ask,
            "images": [image_b64],
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=2.5)
            ) as client:
                resp = await client.post(f"{target_host}/api/generate", json=payload)
                if resp.status_code != 200:
                    return None
                return (resp.json().get("response") or "").strip()
        except Exception:
            return None


ollama_client = OllamaService()
