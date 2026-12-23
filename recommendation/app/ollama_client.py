"""Optional local Ollama taste-profile expansion.

The recommendation service can ask a small, locally hosted Ollama model to
expand a reader's recent genres/tags/searches into related interests. This is
only a small re-ranking hint: LightFM and the regional/language ranking stay in
charge, and every failure (Ollama stopped, model missing, timeout, invalid
JSON) returns an empty result so the homepage never depends on the LLM.

Configure with::

    OLLAMA_ENABLED=true
    OLLAMA_BASE_URL=http://ollama:11434
    OLLAMA_MODEL=qwen2.5:1.5b
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from .config import settings

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_INFLIGHT: set[str] = set()
_LOCK = threading.Lock()
_MAX_CACHE = 512

_SYSTEM_PROMPT = (
    "You help a story-reading website recommend fiction. Reply with ONLY a JSON "
    "object shaped like {\"genres\": [\"...\"], \"tags\": [\"...\"]}. Use short "
    "lowercase genre and theme names. Never include explanations or markdown."
)


def enabled() -> bool:
    return bool(settings.ollama_enabled)


def _cache_get(key: str) -> dict[str, Any] | None:
    now = time.time()
    with _LOCK:
        entry = _CACHE.get(key)
        if not entry:
            return None
        expires_at, value = entry
        if expires_at <= now:
            _CACHE.pop(key, None)
            return None
        return value


def _cache_set(key: str, value: dict[str, Any]) -> None:
    with _LOCK:
        if len(_CACHE) >= _MAX_CACHE:
            _CACHE.clear()
        _CACHE[key] = (time.time() + settings.ollama_cache_ttl_seconds, value)


def _post(path: str, payload: dict[str, Any], timeout: float) -> dict[str, Any] | None:
    request = urllib.request.Request(
        f"{settings.ollama_base_url.rstrip('/')}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(256 * 1024)
        parsed = json.loads(body.decode("utf-8", errors="ignore") or "{}")
        return parsed if isinstance(parsed, dict) else None
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        return None


def _get(path: str, timeout: float) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(
            f"{settings.ollama_base_url.rstrip('/')}{path}", timeout=timeout
        ) as response:
            body = response.read(256 * 1024)
        parsed = json.loads(body.decode("utf-8", errors="ignore") or "{}")
        return parsed if isinstance(parsed, dict) else None
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        return None


def health(timeout: float = 1.0) -> dict[str, Any]:
    if not enabled():
        return {"enabled": False, "available": False}
    data = _get("/api/tags", timeout)
    if not data:
        return {"enabled": True, "available": False, "model": settings.ollama_model}
    names = {
        str(item.get("name") or "").strip()
        for item in (data.get("models") or [])
        if isinstance(item, dict)
    }
    return {
        "enabled": True,
        "available": True,
        "model": settings.ollama_model,
        "model_present": any(
            name == settings.ollama_model
            or name.split(":")[0] == settings.ollama_model.split(":")[0]
            for name in names
        ),
    }


def _clean_terms(values: Any, limit: int) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    for value in values:
        text = str(value or "").strip().casefold()[:40]
        if not text or not any(char.isalpha() for char in text):
            continue
        if text in out:
            continue
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _fingerprint(
    genres: list[str], tags: list[str], searches: list[str], country: str, language: str
) -> str:
    return hashlib.sha256(
        json.dumps(
            [genres, tags, searches, country.upper(), language.casefold()],
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]


def _compute(
    fingerprint: str,
    *,
    genres: list[str],
    tags: list[str],
    searches: list[str],
    country: str,
    language: str,
    limit: int,
) -> dict[str, Any]:
    prompt = (
        f"Country: {country or 'unknown'}\n"
        f"Preferred story language: {language or 'unknown'}\n"
        f"Recent genres: {', '.join(genres) or 'none'}\n"
        f"Recent themes/tags: {', '.join(tags) or 'none'}\n"
        f"Recent searches: {', '.join(searches) or 'none'}\n\n"
        f"Suggest at most {limit} related fiction genres and at most {limit} "
        "related themes, excluding the exact inputs already listed."
    )
    data = _post(
        "/api/chat",
        {
            "model": settings.ollama_model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2, "num_predict": 120},
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        },
        # This runs on a background thread for cache misses, so allow enough
        # time for a CPU-only model to finish instead of timing out forever.
        max(
            settings.ollama_background_timeout_seconds,
            settings.ollama_timeout_seconds,
        ),
    )
    if not data:
        return {"genres": [], "tags": [], "source": "unavailable"}

    content: Any = (data.get("message") or {}).get("content")
    if content is None:
        content = data.get("response")
    try:
        parsed = json.loads(content) if isinstance(content, str) else content
    except ValueError:
        return {"genres": [], "tags": [], "source": "invalid_json"}
    if not isinstance(parsed, dict):
        return {"genres": [], "tags": [], "source": "invalid_json"}

    result = {
        "genres": _clean_terms(parsed.get("genres"), max(1, min(12, limit))),
        "tags": _clean_terms(parsed.get("tags"), max(1, min(12, limit))),
        "source": "ollama",
        "model": settings.ollama_model,
    }
    if result["genres"] or result["tags"]:
        _cache_set(fingerprint, result)
    return result


def _compute_and_release(fingerprint: str, **kwargs: Any) -> None:
    try:
        _compute(fingerprint, **kwargs)
    finally:
        with _LOCK:
            _INFLIGHT.discard(fingerprint)


def expand_interests(
    *,
    genres: list[str],
    tags: list[str],
    searches: list[str],
    country: str = "",
    language: str = "",
    limit: int = 8,
    blocking: bool = False,
) -> dict[str, Any]:
    """Return related genres/tags for a reader's current signals.

    Cached results are returned immediately. On a cache miss the model is
    asked in a background thread (unless ``blocking`` is set) so a homepage
    request never waits for the LLM; the next request uses the warmed cache.
    """
    if not enabled():
        return {"genres": [], "tags": [], "source": "disabled"}

    genres = [str(item).strip().casefold() for item in genres if str(item).strip()][:10]
    tags = [str(item).strip().casefold() for item in tags if str(item).strip()][:12]
    searches = [str(item).strip().casefold() for item in searches if str(item).strip()][:8]
    if not genres and not tags and not searches:
        return {"genres": [], "tags": [], "source": "no_signals"}

    fingerprint = _fingerprint(genres, tags, searches, country, language)
    cached = _cache_get(fingerprint)
    if cached is not None:
        return {**cached, "cached": True}

    kwargs = {
        "genres": genres,
        "tags": tags,
        "searches": searches,
        "country": country,
        "language": language,
        "limit": limit,
    }
    if blocking:
        return _compute(fingerprint, **kwargs)

    with _LOCK:
        already_running = fingerprint in _INFLIGHT
        if not already_running:
            _INFLIGHT.add(fingerprint)
    if not already_running:
        threading.Thread(
            target=_compute_and_release,
            args=(fingerprint,),
            kwargs=kwargs,
            name=f"ollama-interests-{fingerprint[:8]}",
            daemon=True,
        ).start()
    return {"genres": [], "tags": [], "source": "warming"}


def warmup() -> None:
    """Load the model so the first real expansion is fast. Best effort."""
    if not enabled():
        return
    _post(
        "/api/chat",
        {
            "model": settings.ollama_model,
            "stream": False,
            "options": {"num_predict": 1},
            "messages": [{"role": "user", "content": "hi"}],
        },
        max(10.0, settings.ollama_timeout_seconds),
    )
