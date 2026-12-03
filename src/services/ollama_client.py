import json
import re
import socket
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from utils.settings import settings

_REACHABILITY_TTL_SECONDS = 15.0


def _clean_json_text(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


class OllamaService:
    """Pooled async client for Ollama REST API with fast TTL reachability cache."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._reachability_cache: Dict[str, Tuple[float, bool, Optional[str]]] = {}

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                timeout=httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=2.5),
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    def _is_tcp_reachable(
        self, url: str, timeout: float = 0.4, use_cache: bool = True
    ) -> Tuple[bool, Optional[str]]:
        """Fast TCP probe with 15s TTL cache so offline hosts fail over in <1ms."""
        key = url.rstrip("/").lower()
        now = time.monotonic()
        if use_cache and key in self._reachability_cache:
            ts, ok, err = self._reachability_cache[key]
            if (now - ts) < _REACHABILITY_TTL_SECONDS:
                return ok, err

        try:
            parsed = urlparse(url)
            host = parsed.hostname or "127.0.0.1"
            if host.lower() == "localhost":
                host = "127.0.0.1"
            port = parsed.port or (443 if parsed.scheme == "https" else 11434)
            sock = socket.create_connection((host, port), timeout=timeout)
            sock.close()
            self._reachability_cache[key] = (now, True, None)
            return True, None
        except Exception as exc:
            err_msg = str(exc)
            self._reachability_cache[key] = (now, False, err_msg)
            return False, err_msg

    async def check_health(
        self, host: Optional[str] = None, force: bool = False
    ) -> Dict[str, Any]:
        target_host = (host or settings.OLLAMA_HOST).rstrip("/")
        reachable, tcp_err = self._is_tcp_reachable(
            target_host, timeout=0.4, use_cache=not force
        )
        if not reachable:
            return {
                "online": False,
                "host": target_host,
                "models": [],
                "error": tcp_err,
            }
        try:
            client = self._get_client()
            resp = await client.get(
                f"{target_host}/api/tags",
                timeout=httpx.Timeout(2.5, connect=1.5),
            )
            if resp.status_code == 200:
                data = resp.json()
                models = [
                    m.get("name", "") for m in data.get("models", []) if m.get("name")
                ]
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
        timeout: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        target_host = (host or settings.OLLAMA_HOST).rstrip("/")
        reachable, _ = self._is_tcp_reachable(target_host, timeout=0.4, use_cache=True)
        if not reachable:
            return None
        target_model = model or settings.OLLAMA_MODEL
        req_timeout = timeout or settings.OLLAMA_TIMEOUT_SECONDS
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "stream": False,
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
            "format": schema if schema else "json",
            "options": {"temperature": 0.15, "num_predict": 900},
        }
        try:
            client = self._get_client()
            resp = await client.post(
                f"{target_host}/api/chat",
                json=payload,
                timeout=httpx.Timeout(req_timeout, connect=2.5),
            )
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
        reachable, _ = self._is_tcp_reachable(target_host, timeout=0.4, use_cache=True)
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
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
        }
        try:
            client = self._get_client()
            resp = await client.post(
                f"{target_host}/api/generate",
                json=payload,
                timeout=httpx.Timeout(timeout, connect=2.5),
            )
            if resp.status_code != 200:
                return None
            return (resp.json().get("response") or "").strip()
        except Exception:
            return None


ollama_client = OllamaService()
