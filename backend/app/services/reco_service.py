"""Internal client for the optional Python/LightFM recommendation service.

The main backend must keep serving pages when the machine-learning service is
down. Every method therefore returns ``None``/empty data on any failure instead
of raising, and callers fall back to the heuristic ranking in ``reco_engine``.

The service is never exposed publicly: the base URL points at localhost or a
private Docker network and every request carries a shared internal token.
"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

_HEALTH_CACHE: dict[str, tuple[float, bool]] = {}
_HEALTH_TTL = 30
_DEFAULT_TIMEOUT = 1.2
_INTEREST_CACHE: dict[str, tuple[float, dict]] = {}
_INTEREST_TTL = 600
_MAX_INTEREST_CACHE = 1000


def _base_url(get_settings_callable) -> str:
    try:
        settings = get_settings_callable()
        return str(getattr(settings, "recommendation_service_url", "") or "").strip().rstrip("/")
    except Exception:
        return ""


def _token(get_settings_callable) -> str:
    try:
        settings = get_settings_callable()
        return str(getattr(settings, "recommendation_service_token", "") or "").strip()
    except Exception:
        return ""


def _post(get_settings_callable, path: str, payload: dict[str, Any], timeout: float) -> dict | None:
    base = _base_url(get_settings_callable)
    if not base:
        return None
    request = URLRequest(
        f"{base}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": _token(get_settings_callable),
            "User-Agent": "Wingsaga-Backend/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(4 * 1024 * 1024)
        data = json.loads(body.decode("utf-8", errors="ignore") or "{}")
        return data if isinstance(data, dict) else None
    except (HTTPError, URLError, OSError, ValueError, TimeoutError):
        return None


def _get(get_settings_callable, path: str, timeout: float) -> dict | None:
    base = _base_url(get_settings_callable)
    if not base:
        return None
    request = URLRequest(
        f"{base}{path}",
        headers={
            "X-Internal-Token": _token(get_settings_callable),
            "User-Agent": "Wingsaga-Backend/1.0",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(1024 * 1024)
        data = json.loads(body.decode("utf-8", errors="ignore") or "{}")
        return data if isinstance(data, dict) else None
    except (HTTPError, URLError, OSError, ValueError, TimeoutError):
        return None


def is_configured(get_settings_callable) -> bool:
    return bool(_base_url(get_settings_callable))


def health(get_settings_callable) -> bool:
    base = _base_url(get_settings_callable)
    if not base:
        return False
    now = time.time()
    cached = _HEALTH_CACHE.get(base)
    if cached and now - cached[0] < _HEALTH_TTL:
        return cached[1]
    # The public health endpoint only proves that the container is alive. Use
    # the authenticated readiness endpoint so a missing or stale shared token
    # is detected once and the heuristic ranker can skip failed model calls.
    data = _get(get_settings_callable, "/internal/health", 0.8)
    ok = bool(data and data.get("status") == "ok")
    _HEALTH_CACHE[base] = (now, ok)
    return ok


def personalized_scores(
    get_settings_callable,
    *,
    user_key: str,
    country_code: str = "",
    language: str = "",
    limit: int = 300,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict[int, float]:
    """Return ``{book_id: score}`` from LightFM, or an empty dict on failure."""
    if not user_key:
        return {}
    data = _post(
        get_settings_callable,
        "/recommend",
        {
            "user_key": user_key,
            "country_code": country_code,
            "language": language,
            "limit": max(1, min(1000, int(limit))),
        },
        timeout,
    )
    if not data:
        return {}
    out: dict[int, float] = {}
    for item in data.get("items") or []:
        try:
            book_id = int(item.get("book_id") or 0)
            score = float(item.get("score") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if book_id > 0:
            out[book_id] = score
    return out


def similar_scores(
    get_settings_callable,
    book_id: int,
    limit: int = 40,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict[int, float]:
    data = _post(
        get_settings_callable,
        "/similar",
        {"book_id": int(book_id), "limit": max(1, min(200, int(limit)))},
        timeout,
    )
    if not data:
        return {}
    out: dict[int, float] = {}
    for item in data.get("items") or []:
        try:
            candidate = int(item.get("book_id") or 0)
            score = float(item.get("score") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if candidate > 0:
            out[candidate] = score
    return out


def expand_interests(
    get_settings_callable,
    *,
    genres: list[str],
    tags: list[str],
    searches: list[str],
    country_code: str = "",
    language: str = "",
    limit: int = 8,
    timeout: float = 1.8,
) -> dict[str, list[str]]:
    """Ask the optional local Ollama model for related interests.

    Returns ``{"genres": [...], "tags": [...]}`` (possibly empty). Results are
    cached per signal fingerprint so the homepage does not pay model latency on
    every request. Any failure yields empty lists.
    """
    import hashlib

    genres = [str(item).strip().casefold() for item in (genres or []) if str(item).strip()][:10]
    tags = [str(item).strip().casefold() for item in (tags or []) if str(item).strip()][:12]
    searches = [str(item).strip().casefold() for item in (searches or []) if str(item).strip()][:8]
    if not genres and not tags and not searches:
        return {"genres": [], "tags": []}
    fingerprint = hashlib.sha256(
        json.dumps(
            [genres, tags, searches, country_code.upper(), language.casefold()],
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    now = time.time()
    cached = _INTEREST_CACHE.get(fingerprint)
    if cached and now - cached[0] < _INTEREST_TTL:
        return cached[1]
    data = _post(
        get_settings_callable,
        "/interests",
        {
            "genres": genres,
            "tags": tags,
            "searches": searches,
            "country_code": country_code,
            "language": language,
            "limit": max(1, min(12, int(limit))),
        },
        timeout,
    )
    result = {"genres": [], "tags": []}
    if data:
        for key in ("genres", "tags"):
            values = data.get(key)
            if isinstance(values, list):
                result[key] = [
                    str(value).strip().casefold()
                    for value in values
                    if str(value).strip()
                ][:12]
    if result["genres"] or result["tags"]:
        if len(_INTEREST_CACHE) >= _MAX_INTEREST_CACHE:
            _INTEREST_CACHE.clear()
        _INTEREST_CACHE[fingerprint] = (now, result)
    return result


def status(get_settings_callable) -> dict[str, Any]:
    if not is_configured(get_settings_callable):
        return {"available": False, "configured": False, "detail": "Recommendation service not configured"}
    data = _get(get_settings_callable, "/status", 1.5)
    if not data:
        return {"available": False, "configured": True, "detail": "Recommendation service unreachable"}
    return {"available": True, "configured": True, **data}


def trigger_training(get_settings_callable, timeout: float = 3.0) -> dict[str, Any]:
    if not is_configured(get_settings_callable):
        return {"ok": False, "detail": "Recommendation service not configured"}
    data = _post(get_settings_callable, "/train", {}, timeout)
    if not data:
        return {"ok": False, "detail": "Recommendation service unreachable"}
    return {"ok": bool(data.get("ok", True)), **data}
