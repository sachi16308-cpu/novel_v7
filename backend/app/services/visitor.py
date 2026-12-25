"""Anonymous first-party visitor identity, consent and lightweight activity.

Visitors who have not signed in still need stable, country-aware and gradually
personalised shelves. This module generates a signed, HttpOnly first-party
``ws_visitor_id`` cookie and keeps all detailed activity server-side, keyed by
the random visitor id. Raw IP addresses are never stored: only the resolved
country is persisted.

The cookie value is ``<visitor_id>.<hmac>`` so a forged or tampered id is
rejected before any database work happens.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import Request, Response

COOKIE_NAME = "ws_visitor_id"
COOKIE_MAX_AGE_SECONDS = 90 * 24 * 60 * 60
VISITOR_ID_BYTES = 16
SEARCH_RETENTION_DAYS = 90
EVENT_RETENTION_DAYS = 365

_VISITOR_RE = re.compile(r"^[a-f0-9]{16,64}$")

_READY = False


def _signature(secret: str, visitor_id: str) -> str:
    return hmac.new(secret.encode("utf-8"), visitor_id.encode("ascii"), hashlib.sha256).hexdigest()


def new_visitor_id() -> str:
    return secrets.token_hex(VISITOR_ID_BYTES)


def sign_visitor_id(visitor_id: str, secret: str) -> str:
    return f"{visitor_id}.{_signature(secret, visitor_id)}"


def verify_visitor_id(value: str, secret: str) -> str:
    raw = str(value or "").strip()
    if not raw or "." not in raw:
        return ""
    visitor_id, provided = raw.rsplit(".", 1)
    if not _VISITOR_RE.match(visitor_id):
        return ""
    expected = _signature(secret, visitor_id)
    if not hmac.compare_digest(expected, provided):
        return ""
    return visitor_id


def visitor_from_request(request: Request, secret: str) -> str:
    return verify_visitor_id(request.cookies.get(COOKIE_NAME, ""), secret)


def set_visitor_cookie(response: Response, visitor_id: str, secret: str, request: Request) -> str:
    scheme = (
        request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        or request.url.scheme
    )
    value = sign_visitor_id(visitor_id, secret)
    response.set_cookie(
        COOKIE_NAME,
        value,
        max_age=COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        secure=(scheme == "https"),
        samesite="lax",
        path="/",
    )
    return value


def clear_visitor_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def _table_sql(use_sqlite: bool) -> list[str]:
    if use_sqlite:
        return [
            """
            CREATE TABLE IF NOT EXISTS visitor_profiles (
                visitor_id TEXT PRIMARY KEY,
                country_code TEXT NOT NULL DEFAULT '',
                country_name TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT '',
                consent_analytics INTEGER NOT NULL DEFAULT 0,
                consent_personalization INTEGER NOT NULL DEFAULT 0,
                merged_user_id INTEGER NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS visitor_reading_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                book_id INTEGER NOT NULL DEFAULT 0,
                event_type TEXT NOT NULL,
                genre TEXT NOT NULL DEFAULT '',
                tag TEXT NOT NULL DEFAULT '',
                chapter_number INTEGER NOT NULL DEFAULT 0,
                progress_percent INTEGER NOT NULL DEFAULT 0,
                weight REAL NOT NULL DEFAULT 0,
                event_day TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(visitor_id, book_id, event_type, chapter_number, event_day, genre, tag)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS visitor_search_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'title',
                term TEXT NOT NULL,
                searched_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(visitor_id, scope, term)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS recommendation_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL DEFAULT '',
                user_id INTEGER NOT NULL DEFAULT 0,
                book_id INTEGER NOT NULL DEFAULT 0,
                event_type TEXT NOT NULL,
                section TEXT NOT NULL DEFAULT '',
                event_day TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(visitor_id, user_id, book_id, event_type, section, event_day)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS recommendation_exposures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 0,
                visitor_id TEXT NOT NULL DEFAULT '',
                story_id INTEGER NOT NULL,
                feed_session_id TEXT NOT NULL DEFAULT '',
                request_id TEXT NOT NULL DEFAULT '',
                generation_id TEXT NOT NULL DEFAULT '',
                section_key TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT '',
                served_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT NOT NULL,
                visible_at TEXT NULL,
                UNIQUE(user_id, visitor_id, feed_session_id, generation_id, story_id, section_key)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_reco_exposure_user_session
            ON recommendation_exposures(user_id, feed_session_id, served_at)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_reco_exposure_visitor_session
            ON recommendation_exposures(visitor_id, feed_session_id, served_at)
            """,
            """
            CREATE TABLE IF NOT EXISTS recommendation_model_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                users_count INTEGER NOT NULL DEFAULT 0,
                stories_count INTEGER NOT NULL DEFAULT 0,
                interactions_count INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                started_at TEXT DEFAULT CURRENT_TIMESTAMP,
                finished_at TEXT NULL
            )
            """,
        ]
    return [
        """
        CREATE TABLE IF NOT EXISTS visitor_profiles (
            visitor_id VARCHAR(64) PRIMARY KEY,
            country_code VARCHAR(2) NOT NULL DEFAULT '',
            country_name VARCHAR(96) NOT NULL DEFAULT '',
            language VARCHAR(32) NOT NULL DEFAULT '',
            consent_analytics TINYINT NOT NULL DEFAULT 0,
            consent_personalization TINYINT NOT NULL DEFAULT 0,
            merged_user_id INT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS visitor_reading_events (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            visitor_id VARCHAR(64) NOT NULL,
            book_id INT NOT NULL DEFAULT 0,
            event_type VARCHAR(32) NOT NULL,
            genre VARCHAR(128) NOT NULL DEFAULT '',
            tag VARCHAR(128) NOT NULL DEFAULT '',
            chapter_number INT NOT NULL DEFAULT 0,
            progress_percent INT NOT NULL DEFAULT 0,
            weight DECIMAL(8,3) NOT NULL DEFAULT 0,
            event_day VARCHAR(10) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_visitor_event
                (visitor_id, book_id, event_type, chapter_number, event_day, genre, tag),
            INDEX idx_visitor_events (visitor_id, created_at)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS visitor_search_events (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            visitor_id VARCHAR(64) NOT NULL,
            scope VARCHAR(16) NOT NULL DEFAULT 'title',
            term VARCHAR(120) NOT NULL,
            searched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_visitor_search (visitor_id, scope, term),
            INDEX idx_visitor_search_time (visitor_id, searched_at)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS recommendation_events (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            visitor_id VARCHAR(64) NOT NULL DEFAULT '',
            user_id INT NOT NULL DEFAULT 0,
            book_id INT NOT NULL DEFAULT 0,
            event_type VARCHAR(24) NOT NULL,
            section VARCHAR(64) NOT NULL DEFAULT '',
            event_day VARCHAR(10) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_reco_event (visitor_id, user_id, book_id, event_type, section, event_day),
            INDEX idx_reco_event_day (event_day)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS recommendation_exposures (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL DEFAULT 0,
            visitor_id VARCHAR(64) NOT NULL DEFAULT '',
            story_id INT NOT NULL,
            feed_session_id VARCHAR(64) NOT NULL DEFAULT '',
            request_id VARCHAR(64) NOT NULL DEFAULT '',
            generation_id VARCHAR(64) NOT NULL DEFAULT '',
            section_key VARCHAR(64) NOT NULL DEFAULT '',
            language VARCHAR(64) NOT NULL DEFAULT '',
            served_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL,
            visible_at TIMESTAMP NULL,
            UNIQUE KEY uq_reco_exposure_generation
                (user_id, visitor_id, feed_session_id, generation_id, story_id, section_key),
            INDEX idx_reco_exposure_user_session (user_id, feed_session_id, served_at),
            INDEX idx_reco_exposure_visitor_session (visitor_id, feed_session_id, served_at)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS recommendation_model_runs (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            model_version VARCHAR(96) NOT NULL DEFAULT '',
            status VARCHAR(24) NOT NULL DEFAULT '',
            users_count INT NOT NULL DEFAULT 0,
            stories_count INT NOT NULL DEFAULT 0,
            interactions_count INT NOT NULL DEFAULT 0,
            -- MySQL strict mode rejects defaults on TEXT/BLOB columns.
            error VARCHAR(1000) NOT NULL DEFAULT '',
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP NULL
        )
        """,
    ]


def ensure_tables(execute_write: Callable[..., Any], use_sqlite: bool, logger) -> None:
    global _READY
    if _READY:
        return
    failed: list[str] = []
    for sql in _table_sql(use_sqlite):
        try:
            execute_write(sql, ())
        except Exception as exc:  # pragma: no cover - schema best effort
            # One bad table must not prevent the others from being created.
            failed.append(str(exc)[:160])
    if failed:
        logger.warning("visitor tables: %s", "; ".join(failed))
    else:
        _READY = True


def _rows(fetch_all: Callable[..., Any], sql: str, params: tuple) -> list[dict]:
    try:
        return list(fetch_all(sql, params) or [])
    except Exception:
        return []


def get_profile(visitor_id: str, fetch_all, execute_write, use_sqlite: bool, logger) -> dict[str, Any] | None:
    if not visitor_id:
        return None
    ensure_tables(execute_write, use_sqlite, logger)
    rows = _rows(
        fetch_all,
        "SELECT * FROM visitor_profiles WHERE visitor_id=%s LIMIT 1",
        (visitor_id,),
    )
    return rows[0] if rows else None


def upsert_profile(
    visitor_id: str,
    *,
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
    country_code: str | None = None,
    country_name: str | None = None,
    language: str | None = None,
    consent_analytics: bool | None = None,
    consent_personalization: bool | None = None,
    merged_user_id: int | None = None,
) -> dict[str, Any]:
    ensure_tables(execute_write, use_sqlite, logger)
    existing = get_profile(visitor_id, fetch_all, execute_write, use_sqlite, logger) or {}
    values = {
        "country_code": (existing.get("country_code") or "") if country_code is None else country_code,
        "country_name": (existing.get("country_name") or "") if country_name is None else country_name,
        "language": (existing.get("language") or "") if language is None else language,
        "consent_analytics": int(existing.get("consent_analytics", 0) if consent_analytics is None else bool(consent_analytics)),
        "consent_personalization": int(
            existing.get("consent_personalization", 0)
            if consent_personalization is None
            else bool(consent_personalization)
        ),
        "merged_user_id": existing.get("merged_user_id") if merged_user_id is None else merged_user_id,
    }
    if existing:
        if use_sqlite:
            execute_write(
                """
                UPDATE visitor_profiles
                SET country_code=%s, country_name=%s, language=%s,
                    consent_analytics=%s, consent_personalization=%s,
                    merged_user_id=%s, last_seen=CURRENT_TIMESTAMP
                WHERE visitor_id=%s
                """,
                (
                    values["country_code"], values["country_name"], values["language"],
                    values["consent_analytics"], values["consent_personalization"],
                    values["merged_user_id"], visitor_id,
                ),
            )
        else:
            execute_write(
                """
                UPDATE visitor_profiles
                SET country_code=%s, country_name=%s, language=%s,
                    consent_analytics=%s, consent_personalization=%s,
                    merged_user_id=%s, last_seen=CURRENT_TIMESTAMP
                WHERE visitor_id=%s
                """,
                (
                    values["country_code"], values["country_name"], values["language"],
                    values["consent_analytics"], values["consent_personalization"],
                    values["merged_user_id"], visitor_id,
                ),
            )
    else:
        execute_write(
            """
            INSERT INTO visitor_profiles
                (visitor_id, country_code, country_name, language,
                 consent_analytics, consent_personalization, merged_user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                visitor_id, values["country_code"], values["country_name"], values["language"],
                values["consent_analytics"], values["consent_personalization"], values["merged_user_id"],
            ),
        )
    return {"visitor_id": visitor_id, **values}


def _book_genre(fetch_all, book_id: int) -> str:
    rows = _rows(
        fetch_all,
        "SELECT COALESCE(NULLIF(primary_genre, ''), genre, '') AS genre FROM books WHERE id=%s LIMIT 1",
        (int(book_id),),
    )
    return str(rows[0].get("genre") or "").strip() if rows else ""


def invalidate_visitor_cache(visitor_id: str, execute_write, logger) -> None:
    """Drop cached shelves for this visitor after new activity arrives."""
    if not visitor_id:
        return
    try:
        execute_write(
            "DELETE FROM recommendation_cache WHERE cache_key LIKE %s",
            (f"reco:v{visitor_id}:%",),
        )
    except Exception as exc:
        logger.debug("visitor recommendation cache invalidate skipped: %s", exc)


def record_reading_event(
    visitor_id: str,
    book_id: int,
    event_type: str,
    *,
    chapter_number: int = 0,
    progress_percent: int = 0,
    genre: str = "",
    weight: float = 1.0,
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
) -> bool:
    """Store one de-duplicated guest interaction; consent is checked by caller."""
    if not visitor_id:
        return False
    ensure_tables(execute_write, use_sqlite, logger)
    resolved_genre = str(genre or "").strip()[:128] or (
        _book_genre(fetch_all, book_id) if book_id > 0 else ""
    )
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        values = (
            visitor_id, int(book_id or 0), str(event_type or "view")[:32],
            resolved_genre, max(0, int(chapter_number or 0)),
            max(0, min(100, int(progress_percent or 0))),
            min(8.0, max(0.0, float(weight or 0))), day,
        )
        if event_type == "chapter_read":
            if use_sqlite:
                sql = """
                    INSERT INTO visitor_reading_events
                        (visitor_id, book_id, event_type, genre, tag, chapter_number,
                         progress_percent, weight, event_day)
                    VALUES (%s, %s, %s, %s, '', %s, %s, %s, %s)
                    ON CONFLICT(visitor_id, book_id, event_type, chapter_number, event_day, genre, tag)
                    DO UPDATE SET
                        weight=MIN(8.0, visitor_reading_events.weight + excluded.weight),
                        progress_percent=MAX(visitor_reading_events.progress_percent, excluded.progress_percent),
                        created_at=CURRENT_TIMESTAMP
                """
            else:
                sql = """
                    INSERT INTO visitor_reading_events
                        (visitor_id, book_id, event_type, genre, tag, chapter_number,
                         progress_percent, weight, event_day)
                    VALUES (%s, %s, %s, %s, '', %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        weight=LEAST(8.0, weight + VALUES(weight)),
                        progress_percent=GREATEST(progress_percent, VALUES(progress_percent)),
                        created_at=CURRENT_TIMESTAMP
                """
        else:
            insert = "INSERT OR IGNORE" if use_sqlite else "INSERT IGNORE"
            sql = f"""
                {insert} INTO visitor_reading_events
                    (visitor_id, book_id, event_type, genre, tag, chapter_number,
                     progress_percent, weight, event_day)
                VALUES (%s, %s, %s, %s, '', %s, %s, %s, %s)
            """
        _, affected = execute_write(
            sql,
            values,
        )
        if affected:
            invalidate_visitor_cache(visitor_id, execute_write, logger)
        return bool(affected)
    except Exception as exc:
        logger.debug("visitor reading event skipped: %s", exc)
        return False


def record_search(
    visitor_id: str,
    term: str,
    scope: str = "title",
    *,
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
) -> bool:
    cleaned = re.sub(r"\s+", " ", str(term or "").strip())[:120]
    if not visitor_id or not cleaned:
        return False
    ensure_tables(execute_write, use_sqlite, logger)
    scope = scope if scope in {"title", "tag", "profile", "genre", "author", "language"} else "title"
    if use_sqlite:
        upsert = """
            INSERT INTO visitor_search_events (visitor_id, scope, term, searched_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT(visitor_id, scope, term) DO UPDATE SET
                searched_at=CURRENT_TIMESTAMP
        """
    else:
        upsert = """
            INSERT INTO visitor_search_events (visitor_id, scope, term, searched_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            ON DUPLICATE KEY UPDATE searched_at=CURRENT_TIMESTAMP
        """
    try:
        execute_write(
            upsert,
            (visitor_id, scope, cleaned.casefold()),
        )
        # Retain enough short-lived search history for its language signal to
        # taper under the recommender's 14-day half-life instead of vanishing
        # after a small number of later searches.
        execute_write(
            "DELETE FROM visitor_search_events WHERE visitor_id=%s AND searched_at < %s",
            (
                visitor_id,
                (datetime.now(timezone.utc) - timedelta(days=SEARCH_RETENTION_DAYS)).replace(tzinfo=None),
            ),
        )
        # Bound storage while preserving a broad, decaying recent-interest mix.
        keep_ids = [
            int(row.get("id") or 0)
            for row in _rows(
                fetch_all,
                "SELECT id FROM visitor_search_events WHERE visitor_id=%s "
                "ORDER BY searched_at DESC, id DESC LIMIT 200",
                (visitor_id,),
            )
        ]
        if keep_ids:
            placeholders = ", ".join(["%s"] * len(keep_ids))
            execute_write(
                f"DELETE FROM visitor_search_events WHERE visitor_id=%s AND id NOT IN ({placeholders})",
                (visitor_id, *keep_ids),
            )
        # Repeating an earlier search updates its timestamp and must replace a
        # previously cached feed just like a newly inserted search does.
        invalidate_visitor_cache(visitor_id, execute_write, logger)
        return True
    except Exception as exc:
        logger.debug("visitor search event skipped: %s", exc)
        return False


def record_recommendation_event(
    *,
    visitor_id: str = "",
    user_id: int = 0,
    book_id: int,
    event_type: str,
    section: str = "",
    execute_write,
    use_sqlite: bool,
    logger,
) -> bool:
    kind = str(event_type or "").strip().lower()
    if kind not in {"impression", "click", "read"}:
        return False
    if not visitor_id and not user_id:
        return False
    ensure_tables(execute_write, use_sqlite, logger)
    insert = "INSERT OR IGNORE" if use_sqlite else "INSERT IGNORE"
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        _, affected = execute_write(
            f"""
            {insert} INTO recommendation_events
                (visitor_id, user_id, book_id, event_type, section, event_day)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (visitor_id or "", int(user_id or 0), int(book_id or 0), kind, str(section or "")[:64], day),
        )
        return bool(affected)
    except Exception as exc:
        logger.debug("recommendation event skipped: %s", exc)
        return False


def record_recommendation_exposures(
    *,
    visitor_id: str = "",
    user_id: int = 0,
    feed_session_id: str,
    request_id: str,
    generation_id: str,
    exposures: list[dict[str, Any]],
    execute_write,
    use_sqlite: bool,
    logger,
    retention_days: int = 7,
) -> int:
    if not visitor_id and not user_id:
        return 0
    identity_user_id = int(user_id or 0)
    identity_visitor_id = visitor_id if not identity_user_id else ""
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=max(1, int(retention_days)))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    visible_at = now.strftime("%Y-%m-%d %H:%M:%S")
    rows: list[tuple[Any, ...]] = []
    for exposure in exposures:
        try:
            story_id = int(exposure.get("story_id") or exposure.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if story_id <= 0:
            continue
        rows.append((
            identity_user_id,
            identity_visitor_id,
            story_id,
            str(feed_session_id or "")[:64],
            str(request_id or "")[:64],
            str(generation_id or "")[:64],
            str(exposure.get("section_key") or "")[:64],
            str(exposure.get("language") or "")[:64],
            expires_at,
            visible_at,
        ))
    if not rows:
        return 0

    ensure_tables(execute_write, use_sqlite, logger)
    insert = "INSERT OR IGNORE" if use_sqlite else "INSERT IGNORE"
    columns = (
        "user_id, visitor_id, story_id, feed_session_id, request_id, "
        "generation_id, section_key, language, expires_at, visible_at"
    )
    recorded = 0
    try:
        for start in range(0, len(rows), 100):
            batch = rows[start:start + 100]
            row_placeholders = "(" + ", ".join(["%s"] * 10) + ")"
            values = ", ".join([row_placeholders] * len(batch))
            params = tuple(value for row in batch for value in row)
            _, affected = execute_write(
                f"{insert} INTO recommendation_exposures ({columns}) VALUES {values}",
                params,
            )
            recorded += max(0, int(affected or 0))
        return recorded
    except Exception as exc:
        logger.warning("recommendation exposure write failed: %s", exc)
        return recorded


def mark_recommendation_visible(
    *,
    visitor_id: str = "",
    user_id: int = 0,
    story_id: int = 0,
    execute_write,
    use_sqlite: bool,
    logger,
) -> None:
    """Record when a served card was actually seen/clicked by the reader."""
    if (not visitor_id and not user_id) or int(story_id or 0) <= 0:
        return
    try:
        ensure_tables(execute_write, use_sqlite, logger)
        if user_id:
            execute_write(
                "UPDATE recommendation_exposures SET visible_at=CURRENT_TIMESTAMP "
                "WHERE user_id=%s AND story_id=%s AND visible_at IS NULL",
                (int(user_id), int(story_id)),
            )
        else:
            execute_write(
                "UPDATE recommendation_exposures SET visible_at=CURRENT_TIMESTAMP "
                "WHERE visitor_id=%s AND story_id=%s AND visible_at IS NULL",
                (visitor_id, int(story_id)),
            )
    except Exception as exc:
        logger.debug("recommendation visible_at update skipped: %s", exc)


def recent_recommendation_exposures(
    *,
    user_id: int = 0,
    visitor_id: str = "",
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
    retention_days: int = 7,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    if not user_id and not visitor_id:
        return []
    ensure_tables(execute_write, use_sqlite, logger)
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=max(1, int(retention_days)))
    ).strftime("%Y-%m-%d %H:%M:%S")
    try:
        return list(fetch_all(
            """
            SELECT story_id, feed_session_id, served_at
            FROM recommendation_exposures
            WHERE expires_at > CURRENT_TIMESTAMP
              AND served_at >= %s
              AND (
                  (%s > 0 AND user_id=%s)
                  OR (%s <> '' AND visitor_id=%s)
              )
            ORDER BY served_at DESC, id DESC
            LIMIT %s
            """,
            (
                cutoff,
                int(user_id or 0), int(user_id or 0),
                visitor_id or "", visitor_id or "",
                max(1, int(limit or 5000)),
            ),
        ) or [])
    except Exception as exc:
        logger.warning("recommendation exposure query failed: %s", exc)
        return []


def visitor_country(visitor_id: str, fetch_all, execute_write, use_sqlite: bool, logger) -> str:
    profile = get_profile(visitor_id, fetch_all, execute_write, use_sqlite, logger)
    return str((profile or {}).get("country_code") or "")


def merge_visitor_into_user(
    visitor_id: str,
    user_id: int,
    *,
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
    interaction_weights: dict[str, float] | None = None,
) -> dict[str, int]:
    """Copy a guest's permitted signals to the account once, without duplicates."""
    if not visitor_id or not user_id:
        return {"events": 0, "searches": 0, "already_merged": 0}
    profile = get_profile(visitor_id, fetch_all, execute_write, use_sqlite, logger)
    if not profile:
        return {"events": 0, "searches": 0, "already_merged": 0}
    merged_user_id = int(profile.get("merged_user_id") or 0)
    if merged_user_id:
        return {"events": 0, "searches": 0, "already_merged": 1}
    weights = dict(interaction_weights or {})
    event_map = {
        "view": "view", "chapter_read": "chapter_read", "bookmark": "library",
        "library": "library", "like": "like", "review": "review",
        "completed": "completed", "complete": "completed",
    }
    moved_events = 0
    insert = "INSERT OR IGNORE" if use_sqlite else "INSERT IGNORE"
    for row in _rows(
        fetch_all,
        "SELECT book_id, event_type, genre, tag, chapter_number, progress_percent, weight, event_day "
        "FROM visitor_reading_events WHERE visitor_id=%s LIMIT 2000",
        (visitor_id,),
    ):
        mapped = event_map.get(str(row.get("event_type") or ""), "view")
        try:
            recorded_weight = min(8.0, max(0.0, float(row.get("weight") or 0)))
        except (TypeError, ValueError):
            recorded_weight = 0.0
        weight = (
            max(float(weights.get(mapped, 1.0)), recorded_weight)
            if mapped == "chapter_read"
            else float(weights.get(mapped, 1.0))
        )
        try:
            _, affected = execute_write(
                f"""
                {insert} INTO user_reading_events
                    (user_id, book_id, event_type, genre, tag, chapter_number,
                     progress_percent, weight, event_day)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    int(user_id), int(row.get("book_id") or 0), mapped,
                    str(row.get("genre") or "")[:128], str(row.get("tag") or "")[:128],
                    int(row.get("chapter_number") or 0),
                    int(row.get("progress_percent") or 0),
                    weight, str(row.get("event_day") or ""),
                ),
            )
            moved_events += 1 if affected else 0
        except Exception as exc:
            logger.debug("visitor event merge skipped: %s", exc)

    moved_searches = 0
    for row in _rows(
        fetch_all,
        "SELECT scope, term FROM visitor_search_events WHERE visitor_id=%s LIMIT 200",
        (visitor_id,),
    ):
        try:
            _, affected = execute_write(
                f"""
                {insert} INTO user_search_history (user_id, scope, term, display_term, searched_at)
                VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                """,
                (
                    int(user_id),
                    str(row.get("scope") or "title")[:16],
                    str(row.get("term") or "")[:120],
                    str(row.get("term") or "")[:120],
                ),
            )
            moved_searches += 1 if affected else 0
        except Exception as exc:
            logger.debug("visitor search merge skipped: %s", exc)

    try:
        execute_write(
            "UPDATE visitor_profiles SET merged_user_id=%s, last_seen=CURRENT_TIMESTAMP WHERE visitor_id=%s",
            (int(user_id), visitor_id),
        )
    except Exception as exc:
        logger.debug("visitor merge marker skipped: %s", exc)
    try:
        from . import recommendation_store as reco_store

        reco_store.invalidate_user_cache(int(user_id), execute_write, logger)
    except Exception:
        pass
    return {"events": moved_events, "searches": moved_searches, "already_merged": 0}
