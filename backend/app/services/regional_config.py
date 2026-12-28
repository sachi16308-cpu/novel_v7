"""Configurable country/language recommendation settings.

The recommendation engine must not hardcode one language mix for every reader.
This module owns the administrator-editable configuration (stored as JSON in
``recommendation_settings``) and exposes a small, cached API used by the ranking
engine and the admin endpoints.

Only a starting configuration is provided here. When no row exists the defaults
below are used, and the first admin save persists the full document. Nothing in
this module performs I/O at import time, so it is safe to import from anywhere.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

CONFIG_TABLE = "recommendation_settings"
CONFIG_KEY = "regional_recommendations"
CACHE_TTL_SECONDS = 60

# ISO-3166 alpha-2 -> starting language distribution (weights are relative, not
# percentages; they are normalised when used). Distributions are adjustable in
# the admin panel and must always be filtered by real story availability.
DEFAULT_COUNTRIES: dict[str, dict[str, Any]] = {
    "LK": {
        "name": "Sri Lanka",
        "enabled": True,
        "languages": {"english": 50, "sinhala": 40, "tamil": 10},
    },
    "IN": {
        "name": "India",
        "enabled": True,
        "languages": {
            "english": 35, "hindi": 25, "bengali": 8, "urdu": 8,
            "marathi": 6, "punjabi": 5, "gujarati": 5, "bhojpuri": 4,
            "odia": 3, "sindhi": 1, "magahi": 1,
        },
    },
    "BD": {"name": "Bangladesh", "enabled": True, "languages": {"bengali": 60, "english": 40}},
    "PK": {"name": "Pakistan", "enabled": True, "languages": {"urdu": 65, "sindhi": 20, "english": 15}},
    "NP": {"name": "Nepal", "enabled": True, "languages": {"nepali": 55, "english": 45}},
    "JP": {"name": "Japan", "enabled": True, "languages": {"japanese": 60, "english": 40}},
    "US": {"name": "United States", "enabled": True, "languages": {"english": 90, "spanish": 10}},
    "GB": {"name": "United Kingdom", "enabled": True, "languages": {"english": 95, "other": 5}},
    "CA": {"name": "Canada", "enabled": True, "languages": {"english": 75, "french": 25}},
    "AU": {"name": "Australia", "enabled": True, "languages": {"english": 95, "other": 5}},
    "NZ": {"name": "New Zealand", "enabled": True, "languages": {"english": 95, "other": 5}},
    "DE": {"name": "Germany", "enabled": True, "languages": {"german": 55, "english": 45}},
    "FR": {"name": "France", "enabled": True, "languages": {"french": 60, "english": 40}},
    "AE": {"name": "United Arab Emirates", "enabled": True, "languages": {"english": 50, "arabic": 50}},
    "SA": {"name": "Saudi Arabia", "enabled": True, "languages": {"arabic": 65, "english": 35}},
    "SG": {"name": "Singapore", "enabled": True, "languages": {"english": 70, "chinese": 20, "malay": 10}},
    "MY": {"name": "Malaysia", "enabled": True, "languages": {"english": 45, "malay": 40, "chinese": 15}},
    "PH": {"name": "Philippines", "enabled": True, "languages": {"english": 50, "filipino": 50}},
    "ID": {"name": "Indonesia", "enabled": True, "languages": {"indonesian": 60, "english": 40}},
    "NG": {"name": "Nigeria", "enabled": True, "languages": {"english": 90, "other": 10}},
    "ZA": {"name": "South Africa", "enabled": True, "languages": {"english": 85, "other": 15}},
}

DEFAULT_RANKING_WEIGHTS = {
    # Weights are applied to normalised (0..1) component scores.
    # Signed-in readers with history must see their own behaviour and favourite
    # genres lead the feed; country-wide popularity is only a light signal.
    "personalized": 0.30,
    "regional": 0.10,
    "language": 0.08,
    "search": 0.08,
    "engagement": 0.10,
    "freshness": 0.05,
    "genre": 0.10,
    # TF-IDF cosine neighbours provide item-to-item candidates even before a
    # collaborative model has accumulated enough history to train.
    "content": 0.10,
    # Co-reads in a reader's same-day session produce Apriori-style rules.
    "session": 0.09,
}

DEFAULT_INTERACTION_WEIGHTS = {
    "view": 1.0,
    "chapter_read": 3.0,
    "library": 4.0,
    "like": 3.0,
    "review": 4.0,
    "complete": 6.0,
    "search": 2.0,
}

DEFAULT_SECTIONS = {
    "trending_country": True,
    "trending_global": True,
    "global_popular_english": True,
    "new_rising": True,
    "for_you": True,
    "because_you_read": True,
    "readers_like_you": True,
    "popular_language": True,
    "similar": True,
    "recently_published": True,
    "discover": True,
}

DEFAULT_CONFIG: dict[str, Any] = {
    "countries": DEFAULT_COUNTRIES,
    "ranking_weights": DEFAULT_RANKING_WEIGHTS,
    "interaction_weights": DEFAULT_INTERACTION_WEIGHTS,
    "sections": DEFAULT_SECTIONS,
    "new_story_boost_days": 30,
    "new_story_boost": 0.06,
    "diversity_author_limit": 3,
    "default_country": "LK",
    "default_language": "english",
    # A new reader's country supplies a starting language mix only. It is a
    # weak discovery signal and never becomes a permanent language preference.
    "cold_start_language": "english",
    "cold_start_english_only": False,
    # Blend in roughly this share of trending/rising stories outside the
    # reader's usual genres so the feed keeps exploring.
    "exploration_share": 0.2,
    # Behavioural signals lose half their weight every N days.
    "time_decay_half_life_days": 14,
    "updated_at": "",
}

LANGUAGE_ALIASES = {
    "en": "english", "eng": "english", "english": "english",
    "si": "sinhala", "sin": "sinhala", "si-lk": "sinhala", "sinhalese": "sinhala", "sinhala": "sinhala",
    "ta": "tamil", "tam": "tamil", "tamil": "tamil",
    "hi": "hindi", "hin": "hindi", "hindi": "hindi",
    "bn": "bengali", "ben": "bengali", "bangla": "bengali", "bengali": "bengali",
    "ur": "urdu", "urd": "urdu", "urdu": "urdu",
    "ne": "nepali", "nep": "nepali", "nepali": "nepali",
    "ja": "japanese", "jpn": "japanese", "japanese": "japanese",
    "fr": "french", "fra": "french", "fre": "french", "french": "french",
    "de": "german", "deu": "german", "ger": "german", "german": "german",
    "es": "spanish", "spa": "spanish", "spanish": "spanish",
    "ar": "arabic", "ara": "arabic", "arabic": "arabic",
    "zh": "chinese", "zho": "chinese", "chinese": "chinese",
    "ms": "malay", "msa": "malay", "malay": "malay",
    "id": "indonesian", "ind": "indonesian", "indonesian": "indonesian",
    "tl": "filipino", "fil": "filipino", "filipino": "filipino",
    "ml": "malayalam", "malayalam": "malayalam",
    "te": "telugu", "telugu": "telugu",
    "mr": "marathi", "marathi": "marathi",
    "gu": "gujarati", "gujarati": "gujarati",
    "kn": "kannada", "kannada": "kannada",
    "or": "odia", "od": "odia", "odia": "odia", "odla": "odia",
    "pa": "punjabi", "punjabi": "punjabi", "panjabi": "punjabi",
    "bho": "bhojpuri", "bh": "bhojpuri", "bhojpurl": "bhojpuri", "bhojpuri": "bhojpuri",
    "sd": "sindhi", "snd": "sindhi", "sindhi": "sindhi",
    "mag": "magahi", "magahi": "magahi",
    "gujarathi": "gujarati",
    "as": "assamese", "assamese": "assamese",
    "ks": "kashmiri", "kashmiri": "kashmiri",
    "kok": "konkani", "konkani": "konkani",
    "mni": "manipuri", "manipuri": "manipuri",
    "sa": "sanskrit", "sanskrit": "sanskrit",
    "other": "other",
}

COUNTRY_CODE_BY_NAME = {
    str(data["name"]).casefold(): code for code, data in DEFAULT_COUNTRIES.items()
}

_CACHE: dict[str, Any] = {"at": 0.0, "value": None}


def normalize_language(value: str) -> str:
    token = str(value or "").strip().casefold()
    return LANGUAGE_ALIASES.get(token, token)


def country_code_for(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    upper = raw.upper()
    if len(upper) == 2 and upper.isalpha():
        return upper
    return COUNTRY_CODE_BY_NAME.get(raw.casefold(), "")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _write_sql(use_sqlite: bool) -> str:
    if use_sqlite:
        return (
            "CREATE TABLE IF NOT EXISTS recommendation_settings ("
            "setting_key TEXT PRIMARY KEY, value_json TEXT NOT NULL, "
            "updated_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
    return (
        "CREATE TABLE IF NOT EXISTS recommendation_settings ("
        "setting_key VARCHAR(64) PRIMARY KEY, value_json LONGTEXT NOT NULL, "
        "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    )


def ensure_table(execute_write, use_sqlite: bool, logger) -> None:
    try:
        execute_write(_write_sql(use_sqlite), ())
    except Exception as exc:  # pragma: no cover - best effort schema
        logger.warning("recommendation_settings table: %s", exc)


def _sanitize_countries(raw: Any) -> dict[str, dict[str, Any]]:
    countries: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return {code: dict(value) for code, value in DEFAULT_COUNTRIES.items()}
    for code, value in raw.items():
        key = str(code or "").strip().upper()
        if len(key) != 2 or not key.isalpha() or not isinstance(value, dict):
            continue
        languages: dict[str, float] = {}
        raw_languages = value.get("languages")
        if isinstance(raw_languages, dict):
            for language, weight in raw_languages.items():
                name = normalize_language(str(language))
                try:
                    score = float(weight)
                except (TypeError, ValueError):
                    continue
                if name and score > 0:
                    languages[name] = round(score, 3)
        countries[key] = {
            "name": str(value.get("name") or DEFAULT_COUNTRIES.get(key, {}).get("name") or key),
            "enabled": bool(value.get("enabled", True)),
            "languages": languages or dict(
                DEFAULT_COUNTRIES.get(key, {}).get("languages", {"english": 100})
            ),
        }
    return countries or {code: dict(value) for code, value in DEFAULT_COUNTRIES.items()}


def sanitize_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Merge an incoming admin document with defaults and clamp values."""
    data = _deep_merge(DEFAULT_CONFIG, raw or {})
    data["countries"] = _sanitize_countries(data.get("countries"))

    # Upgrade configs persisted with the old weights where country-wide
    # popularity outweighed the reader's own behaviour (0.22 vs 0.20, genre
    # 0.03). Without this a saved admin row would keep overriding the fix.
    raw_weights = raw.get("ranking_weights") if isinstance(raw, dict) else None
    if isinstance(raw_weights, dict):
        try:
            legacy_weights = (
                abs(float(raw_weights.get("personalized", -1)) - 0.20) < 1e-6
                and abs(float(raw_weights.get("regional", -1)) - 0.22) < 1e-6
                and abs(float(raw_weights.get("genre", -1)) - 0.03) < 1e-6
            )
        except (TypeError, ValueError):
            legacy_weights = False
        if legacy_weights:
            data["ranking_weights"] = dict(DEFAULT_RANKING_WEIGHTS)

    ranking: dict[str, float] = {}
    for key, default in DEFAULT_RANKING_WEIGHTS.items():
        try:
            value = float(data.get("ranking_weights", {}).get(key, default))
        except (TypeError, ValueError):
            value = default
        ranking[key] = max(0.0, min(1.0, value))
    data["ranking_weights"] = ranking

    interactions: dict[str, float] = {}
    for key, default in DEFAULT_INTERACTION_WEIGHTS.items():
        try:
            value = float(data.get("interaction_weights", {}).get(key, default))
        except (TypeError, ValueError):
            value = default
        interactions[key] = max(0.0, min(25.0, value))
    data["interaction_weights"] = interactions

    sections = {}
    for key, default in DEFAULT_SECTIONS.items():
        sections[key] = bool(data.get("sections", {}).get(key, default))
    data["sections"] = sections

    try:
        data["new_story_boost_days"] = max(0, min(365, int(data.get("new_story_boost_days", 30))))
    except (TypeError, ValueError):
        data["new_story_boost_days"] = 30
    try:
        data["new_story_boost"] = max(0.0, min(1.0, float(data.get("new_story_boost", 0.06))))
    except (TypeError, ValueError):
        data["new_story_boost"] = 0.06
    try:
        data["diversity_author_limit"] = max(1, min(10, int(data.get("diversity_author_limit", 3))))
    except (TypeError, ValueError):
        data["diversity_author_limit"] = 3
    data["default_country"] = country_code_for(str(data.get("default_country") or "LK")) or "LK"
    data["default_language"] = normalize_language(str(data.get("default_language") or "english"))
    data["cold_start_language"] = normalize_language(
        str(data.get("cold_start_language") or "english")
    ) or "english"
    # Keep reading older admin settings safely while preventing a stale
    # persisted value from reintroducing English-only cold-start feeds.
    data["cold_start_english_only"] = False
    try:
        data["exploration_share"] = max(
            0.0, min(0.5, float(data.get("exploration_share", 0.2)))
        )
    except (TypeError, ValueError):
        data["exploration_share"] = 0.2
    try:
        data["time_decay_half_life_days"] = max(
            1, min(365, int(data.get("time_decay_half_life_days", 14)))
        )
    except (TypeError, ValueError):
        data["time_decay_half_life_days"] = 14
    return data


def load_config(
    fetch_all: Callable[..., Any],
    execute_write: Callable[..., Any],
    use_sqlite: bool,
    logger,
    *,
    force: bool = False,
) -> dict[str, Any]:
    now = time.time()
    if not force and _CACHE["value"] is not None and now - float(_CACHE["at"]) < CACHE_TTL_SECONDS:
        return _CACHE["value"]

    ensure_table(execute_write, use_sqlite, logger)
    raw: dict[str, Any] = {}
    try:
        rows = list(fetch_all(
            "SELECT value_json FROM recommendation_settings WHERE setting_key=%s LIMIT 1",
            (CONFIG_KEY,),
        ) or [])
        if rows:
            payload = rows[0].get("value_json") if isinstance(rows[0], dict) else rows[0][0]
            if isinstance(payload, dict):
                raw = payload
            elif isinstance(payload, str) and payload.strip():
                parsed = json.loads(payload)
                raw = parsed if isinstance(parsed, dict) else {}
    except Exception as exc:
        logger.warning("recommendation config load: %s", exc)

    config = sanitize_config(raw)
    _CACHE["value"] = config
    _CACHE["at"] = now
    return config


def save_config(
    incoming: dict[str, Any],
    execute_write: Callable[..., Any],
    use_sqlite: bool,
    logger,
) -> dict[str, Any]:
    config = sanitize_config(incoming)
    config["updated_at"] = datetime.now(timezone.utc).isoformat()
    ensure_table(execute_write, use_sqlite, logger)
    blob = json.dumps(config, separators=(",", ":"))
    if use_sqlite:
        execute_write(
            "INSERT INTO recommendation_settings (setting_key, value_json, updated_at) "
            "VALUES (%s, %s, CURRENT_TIMESTAMP) "
            "ON CONFLICT(setting_key) DO UPDATE SET value_json=excluded.value_json, updated_at=CURRENT_TIMESTAMP",
            (CONFIG_KEY, blob),
        )
    else:
        execute_write(
            "INSERT INTO recommendation_settings (setting_key, value_json, updated_at) "
            "VALUES (%s, %s, CURRENT_TIMESTAMP) "
            "ON DUPLICATE KEY UPDATE value_json=VALUES(value_json), updated_at=CURRENT_TIMESTAMP",
            (CONFIG_KEY, blob),
        )
    _CACHE["value"] = config
    _CACHE["at"] = time.time()
    return config


def invalidate_cache() -> None:
    _CACHE["value"] = None
    _CACHE["at"] = 0.0


def country_settings(config: dict[str, Any], code: str) -> dict[str, Any] | None:
    countries = config.get("countries") or {}
    key = country_code_for(code)
    if key and key in countries:
        return countries[key]
    return None


def cold_start_distribution(
    config: dict[str, Any],
    preferred_language: str = "",
    country_code: str = "",
) -> list[tuple[str, float]]:
    """Starting language mix for a reader with no observed language activity."""
    preferred = normalize_language(preferred_language)
    if preferred and preferred != "other":
        return [(preferred, 1.0)]
    settings = country_settings(config, country_code)
    if settings and not settings.get("enabled", True):
        settings = None
    languages = {
        normalize_language(str(name)): float(weight)
        for name, weight in ((settings or {}).get("languages") or {}).items()
        if normalize_language(str(name)) not in {"", "other"}
        and _positive_number(weight)
    }
    if not languages:
        default = normalize_language(
            str(config.get("cold_start_language") or config.get("default_language") or "english")
        )
        languages = {default or "english": 1.0}
    total = sum(languages.values()) or 1.0
    return sorted(
        ((name, weight / total) for name, weight in languages.items()),
        key=lambda pair: pair[1],
        reverse=True,
    )


def _positive_number(value: Any) -> bool:
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def language_distribution(
    config: dict[str, Any],
    country_code: str,
    preferred_language: str = "",
    *,
    cold_start: bool = False,
) -> list[tuple[str, float]]:
    """Return ``[(language, share)]`` with shares summing to 1.0.

    A reader's explicit language preference is boosted alongside the country
    mix. For cold starts, an explicit preference takes priority; otherwise the
    country mix seeds discovery.
    """
    if cold_start:
        return cold_start_distribution(config, preferred_language, country_code)
    settings = country_settings(config, country_code)
    if settings and not settings.get("enabled", True):
        settings = None
    languages: dict[str, float] = {}
    if settings:
        languages = {
            normalize_language(name): float(weight)
            for name, weight in (settings.get("languages") or {}).items()
            if float(weight) > 0
        }
    preferred = normalize_language(preferred_language)
    if preferred:
        languages[preferred] = languages.get(preferred, 0.0) + max(
            10.0, max(languages.values(), default=10.0)
        )
    if not languages:
        languages = {str(config.get("default_language") or "english"): 1.0}

    total = sum(languages.values()) or 1.0
    ordered = sorted(languages.items(), key=lambda pair: pair[1], reverse=True)
    return [(name, weight / total) for name, weight in ordered]


def merged_languages(*groups: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for group in groups:
        for name in group:
            normalized = normalize_language(name)
            if normalized:
                out.add(normalized)
    return out
