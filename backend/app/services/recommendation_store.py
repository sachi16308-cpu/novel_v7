"""MySQL/SQLite persistence for the "Recommended for You" engine.

Keeps recommendation state out of the request handlers:

* ``user_reading_events``   – meaningful interactions (chapter reads, likes,
  bookmarks, ratings, guest preference signals).
* ``user_genre_preferences`` – computed genre affinity per user.
* ``user_tag_preferences``   – computed tag affinity per user.
* ``user_reco_state``        – when preferences were last recomputed.
* ``recommendation_cache``   – short-lived rendered responses shared by all
  backend workers, so a burst of readers does not re-run ranking each time.

All helpers accept the ``fetch_all`` / ``execute_write`` callables from the
application so this module stays importable without touching app startup.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

RECOMMENDATION_CACHE_TTL_SECONDS = 15 * 60
PREFERENCES_TTL_SECONDS = 60 * 60
MAX_ENGAGED_BOOKS = 300

EVENT_WEIGHTS = {
    "chapter_read": 1.0,
    "completed": 4.0,
    "bookmark": 2.5,
    "like": 3.0,
    "view": 0.5,
    "preference": 1.5,
}

DEFAULT_TIME_DECAY_HALF_LIFE_DAYS = 14

_READY = False


def _decayed_weight(weight, event_day, half_life_days: int) -> float:
    """Halve a behavioural weight every ``half_life_days`` days.

    Recent activity (the past week or two) therefore counts far more than
    reading from months ago. Unknown/invalid dates keep their full weight.
    """
    try:
        value = float(weight or 0.0)
    except (TypeError, ValueError):
        return 0.0
    raw_day = str(event_day or "").strip()[:10]
    if not raw_day:
        return value
    try:
        when = datetime.strptime(raw_day, "%Y-%m-%d")
    except ValueError:
        return value
    days = max(0, (datetime.now(timezone.utc).replace(tzinfo=None) - when).days)
    half_life = max(1, int(half_life_days or DEFAULT_TIME_DECAY_HALF_LIFE_DAYS))
    return value * (0.5 ** (days / half_life))


def ensure_tables(fetch_all, execute_write, use_sqlite: bool, logger) -> None:
    global _READY
    if _READY:
        return
    try:
        if use_sqlite:
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_reading_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    book_id INTEGER NOT NULL DEFAULT 0,
                    event_type TEXT NOT NULL,
                    genre TEXT NOT NULL DEFAULT '',
                    tag TEXT NOT NULL DEFAULT '',
                    chapter_number INTEGER NOT NULL DEFAULT 0,
                    progress_percent INTEGER NOT NULL DEFAULT 0,
                    weight REAL NOT NULL DEFAULT 0,
                    event_day TEXT NOT NULL DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, book_id, event_type, chapter_number, event_day, genre, tag)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_genre_preferences (
                    user_id INTEGER NOT NULL,
                    genre TEXT NOT NULL,
                    weight REAL NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, genre)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_tag_preferences (
                    user_id INTEGER NOT NULL,
                    tag TEXT NOT NULL,
                    weight REAL NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, tag)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_reco_state (
                    user_id INTEGER PRIMARY KEY,
                    prefs_updated_at INTEGER NOT NULL DEFAULT 0
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS recommendation_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                )
                """,
                (),
            )
        else:
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_reading_events (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    book_id INT NOT NULL DEFAULT 0,
                    event_type VARCHAR(32) NOT NULL,
                    genre VARCHAR(128) NOT NULL DEFAULT '',
                    tag VARCHAR(128) NOT NULL DEFAULT '',
                    chapter_number INT NOT NULL DEFAULT 0,
                    progress_percent INT NOT NULL DEFAULT 0,
                    weight DECIMAL(8,3) NOT NULL DEFAULT 0,
                    event_day VARCHAR(10) NOT NULL DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE KEY uq_reading_event (user_id, book_id, event_type, chapter_number, event_day, genre, tag),
                    INDEX idx_reading_events_user (user_id, created_at),
                    INDEX idx_reading_events_book (book_id)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_genre_preferences (
                    user_id INT NOT NULL,
                    genre VARCHAR(128) NOT NULL,
                    weight DECIMAL(10,3) NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, genre)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_tag_preferences (
                    user_id INT NOT NULL,
                    tag VARCHAR(128) NOT NULL,
                    weight DECIMAL(10,3) NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, tag)
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS user_reco_state (
                    user_id INT PRIMARY KEY,
                    prefs_updated_at BIGINT NOT NULL DEFAULT 0
                )
                """,
                (),
            )
            execute_write(
                """
                CREATE TABLE IF NOT EXISTS recommendation_cache (
                    cache_key VARCHAR(191) PRIMARY KEY,
                    payload LONGTEXT NOT NULL,
                    expires_at BIGINT NOT NULL,
                    INDEX idx_reco_cache_expiry (expires_at)
                )
                """,
                (),
            )
        _READY = True
    except Exception as exc:  # pragma: no cover - schema best effort
        logger.warning("recommendation tables ensure failed: %s", exc)


def _rows(fetch_all, sql: str, params: tuple) -> list[dict]:
    try:
        return list(fetch_all(sql, params) or [])
    except Exception:
        return []


def book_genre(fetch_all, book_id: int) -> str:
    rows = _rows(
        fetch_all,
        "SELECT COALESCE(NULLIF(primary_genre, ''), genre, '') AS genre FROM books WHERE id=%s LIMIT 1",
        (int(book_id),),
    )
    return str(rows[0].get("genre") or "").strip() if rows else ""


def record_reading_event(
    user_id: int,
    book_id: int,
    event_type: str,
    *,
    chapter_number: int = 0,
    progress_percent: int = 0,
    weight: float | None = None,
    tag: str = "",
    genre: str = "",
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
) -> bool:
    """Insert one de-duplicated interaction and expire cached results.

    Events are unique per user/book/type/chapter/day, so repeated progress
    saves do not inflate taste weights. Returns True when a new row landed.
    """
    ensure_tables(fetch_all, execute_write, use_sqlite, logger)
    event_type = str(event_type or "").strip().lower()
    if event_type not in EVENT_WEIGHTS:
        event_type = "view"
    uid = int(user_id or 0)
    bid = int(book_id or 0)
    if uid <= 0:
        return False
    resolved_genre = str(genre or "").strip()[:128] or (book_genre(fetch_all, bid) if bid > 0 else "")
    event_weight = EVENT_WEIGHTS[event_type] if weight is None else max(0.0, float(weight))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    recorded = False
    try:
        if event_type == "chapter_read":
            if use_sqlite:
                insert = """
                    INSERT INTO user_reading_events
                        (user_id, book_id, event_type, genre, tag, chapter_number,
                         progress_percent, weight, event_day)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(user_id, book_id, event_type, chapter_number, event_day, genre, tag)
                    DO UPDATE SET
                        weight=MIN(8.0, user_reading_events.weight + excluded.weight),
                        progress_percent=MAX(user_reading_events.progress_percent, excluded.progress_percent),
                        created_at=CURRENT_TIMESTAMP
                """
            else:
                insert = """
                    INSERT INTO user_reading_events
                        (user_id, book_id, event_type, genre, tag, chapter_number,
                         progress_percent, weight, event_day)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        weight=LEAST(8.0, weight + VALUES(weight)),
                        progress_percent=GREATEST(progress_percent, VALUES(progress_percent)),
                        created_at=CURRENT_TIMESTAMP
                """
        else:
            insert = "INSERT OR IGNORE" if use_sqlite else "INSERT IGNORE"
        _, affected = execute_write(
            insert if event_type == "chapter_read" else f"""
                {insert} INTO user_reading_events
                    (user_id, book_id, event_type, genre, tag, chapter_number, progress_percent, weight, event_day)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                uid,
                bid,
                event_type,
                resolved_genre,
                str(tag or "").strip()[:128],
                max(0, int(chapter_number or 0)),
                max(0, min(100, int(progress_percent or 0))),
                event_weight,
                day,
            ),
        )
        recorded = bool(affected)
    except Exception as exc:
        logger.warning("reading event insert failed for user %s: %s", uid, exc)
        return False
    if recorded:
        _touch_state(uid, 0, execute_write, use_sqlite)
        invalidate_user_cache(uid, execute_write, logger)
    return recorded


def _touch_state(user_id: int, updated_at: int, execute_write, use_sqlite: bool) -> None:
    try:
        if use_sqlite:
            execute_write(
                """
                INSERT INTO user_reco_state (user_id, prefs_updated_at) VALUES (%s, %s)
                ON CONFLICT(user_id) DO UPDATE SET prefs_updated_at=excluded.prefs_updated_at
                """,
                (user_id, int(updated_at)),
            )
        else:
            execute_write(
                """
                INSERT INTO user_reco_state (user_id, prefs_updated_at) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE prefs_updated_at=VALUES(prefs_updated_at)
                """,
                (user_id, int(updated_at)),
            )
    except Exception:
        pass


def _preferences_fresh(user_id: int, fetch_all) -> bool:
    rows = _rows(
        fetch_all,
        "SELECT prefs_updated_at FROM user_reco_state WHERE user_id=%s LIMIT 1",
        (int(user_id),),
    )
    if not rows:
        return False
    try:
        return int(rows[0].get("prefs_updated_at") or 0) >= int(time.time()) - PREFERENCES_TTL_SECONDS
    except (TypeError, ValueError):
        return False


def _engaged_books(user_id: int, fetch_all) -> dict[int, float]:
    """Book ids the user interacted with, mapped to a tag-signal weight."""
    engaged: dict[int, float] = {}

    def add(rows, weight: float) -> None:
        for row in rows:
            try:
                bid = int(row.get("book_id") or 0)
            except (TypeError, ValueError):
                bid = 0
            if bid > 0:
                engaged[bid] = max(engaged.get(bid, 0.0), weight)

    add(
        _rows(
            fetch_all,
            "SELECT book_id FROM library_entries WHERE user_id=%s ORDER BY id DESC LIMIT %s",
            (int(user_id), MAX_ENGAGED_BOOKS),
        ),
        1.5,
    )
    add(
        _rows(
            fetch_all,
            "SELECT book_id FROM book_likes WHERE user_id=%s ORDER BY id DESC LIMIT %s",
            (int(user_id), MAX_ENGAGED_BOOKS),
        ),
        1.5,
    )
    add(
        _rows(
            fetch_all,
            "SELECT book_id FROM book_reviews WHERE user_id=%s AND rating>=4 ORDER BY id DESC LIMIT %s",
            (int(user_id), MAX_ENGAGED_BOOKS),
        ),
        2.0,
    )
    add(
        _rows(
            fetch_all,
            "SELECT book_id FROM user_reading_events WHERE user_id=%s AND book_id>0 ORDER BY id DESC LIMIT %s",
            (int(user_id), MAX_ENGAGED_BOOKS),
        ),
        1.0,
    )
    return engaged


def _recompute_preferences(user_id: int, fetch_all, execute_write, use_sqlite: bool, logger) -> None:
    uid = int(user_id)
    genre_weights: dict[str, float] = {}
    tag_weights: dict[str, float] = {}

    def add_genre(name, weight) -> None:
        key = str(name or "").strip()[:128]
        if not key:
            return
        try:
            genre_weights[key.casefold()] = genre_weights.get(key.casefold(), 0.0) + float(weight or 0)
        except (TypeError, ValueError):
            pass

    def add_tag(name, weight) -> None:
        key = str(name or "").strip()[:128].casefold()
        if not key:
            return
        try:
            tag_weights[key] = tag_weights.get(key, 0.0) + float(weight or 0)
        except (TypeError, ValueError):
            pass

    # 1. Explicit / recorded events (chapter reads, likes, bookmarks, guest hints).
    # Weights decay with time so recent reading outweighs old reading.
    half_life = DEFAULT_TIME_DECAY_HALF_LIFE_DAYS
    try:
        from . import regional_config

        config = regional_config.load_config(
            fetch_all, execute_write, use_sqlite, logger
        )
        half_life = int(
            config.get("time_decay_half_life_days")
            or DEFAULT_TIME_DECAY_HALF_LIFE_DAYS
        )
    except Exception:
        half_life = DEFAULT_TIME_DECAY_HALF_LIFE_DAYS
    for row in _rows(
        fetch_all,
        "SELECT genre, weight, event_day FROM user_reading_events "
        "WHERE user_id=%s AND genre<>''",
        (uid,),
    ):
        add_genre(
            row.get("genre"),
            _decayed_weight(row.get("weight"), row.get("event_day"), half_life),
        )
    for row in _rows(
        fetch_all,
        "SELECT tag, weight, event_day FROM user_reading_events "
        "WHERE user_id=%s AND tag<>''",
        (uid,),
    ):
        add_tag(
            row.get("tag"),
            _decayed_weight(row.get("weight"), row.get("event_day"), half_life),
        )

    # 2. Library entries weighted by reading progress.
    for row in _rows(
        fetch_all,
        """
        SELECT COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre,
               CASE
                   WHEN COALESCE(le.reading_progress_percent, 0) >= 80 THEN 4.0
                   WHEN COALESCE(le.reading_progress_percent, 0) >= 30 THEN 2.5
                   WHEN COALESCE(le.chapters_read, 0) > 0 THEN 2.0
                   ELSE 1.0
               END AS w
        FROM library_entries le
        JOIN books b ON b.id=le.book_id
        WHERE le.user_id=%s
        ORDER BY le.updated_at DESC
        LIMIT 100
        """,
        (uid,),
    ):
        add_genre(row.get("genre"), row.get("w"))

    # 3. Likes and positive reviews.
    for row in _rows(
        fetch_all,
        """
        SELECT COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre, 2.5 AS w
        FROM book_likes bl JOIN books b ON b.id=bl.book_id
        WHERE bl.user_id=%s ORDER BY bl.id DESC LIMIT 100
        """,
        (uid,),
    ):
        add_genre(row.get("genre"), row.get("w"))
    for row in _rows(
        fetch_all,
        """
        SELECT COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre, 3.0 AS w
        FROM book_reviews br JOIN books b ON b.id=br.book_id
        WHERE br.user_id=%s AND br.rating>=4 ORDER BY br.id DESC LIMIT 100
        """,
        (uid,),
    ):
        add_genre(row.get("genre"), row.get("w"))

    # 4. Tags of engaged books.
    engaged = _engaged_books(uid, fetch_all)
    if engaged:
        ids = list(engaged.keys())[:MAX_ENGAGED_BOOKS]
        placeholders = ",".join(["%s"] * len(ids))
        for row in _rows(
            fetch_all,
            f"""
            SELECT bt.book_id, t.name
            FROM book_tags bt JOIN tags t ON t.id=bt.tag_id
            WHERE bt.book_id IN ({placeholders})
            """,
            tuple(ids),
        ):
            try:
                bid = int(row.get("book_id") or 0)
            except (TypeError, ValueError):
                continue
            add_tag(row.get("name"), engaged.get(bid, 1.0))

    try:
        execute_write("DELETE FROM user_genre_preferences WHERE user_id=%s", (uid,))
        execute_write("DELETE FROM user_tag_preferences WHERE user_id=%s", (uid,))
        genre_items = [
            (uid, genre, round(weight, 3))
            for genre, weight in genre_weights.items() if weight > 0
        ][:60]
        if genre_items:
            placeholders = ",".join(["(%s, %s, %s)"] * len(genre_items))
            execute_write(
                f"INSERT INTO user_genre_preferences (user_id, genre, weight) VALUES {placeholders}",
                tuple(value for item in genre_items for value in item),
            )
        tag_items = [
            (uid, tag, round(weight, 3))
            for tag, weight in tag_weights.items() if weight > 0
        ][:80]
        if tag_items:
            placeholders = ",".join(["(%s, %s, %s)"] * len(tag_items))
            execute_write(
                f"INSERT INTO user_tag_preferences (user_id, tag, weight) VALUES {placeholders}",
                tuple(value for item in tag_items for value in item),
            )
        _touch_state(uid, int(time.time()), execute_write, use_sqlite)
    except Exception as exc:
        logger.warning("preference recompute failed for user %s: %s", uid, exc)


def get_user_preferences(
    user_id: int,
    *,
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
) -> tuple[dict[str, float], dict[str, float]]:
    """Return ``(genre_weights, tag_weights)`` recomputing at most hourly."""
    uid = int(user_id or 0)
    if uid <= 0:
        return {}, {}
    ensure_tables(fetch_all, execute_write, use_sqlite, logger)
    if not _preferences_fresh(uid, fetch_all):
        _recompute_preferences(uid, fetch_all, execute_write, use_sqlite, logger)

    genres: dict[str, float] = {}
    for row in _rows(fetch_all, "SELECT genre, weight FROM user_genre_preferences WHERE user_id=%s", (uid,)):
        try:
            genres[str(row.get("genre") or "")] = float(row.get("weight") or 0)
        except (TypeError, ValueError):
            continue
    tags: dict[str, float] = {}
    for row in _rows(fetch_all, "SELECT tag, weight FROM user_tag_preferences WHERE user_id=%s", (uid,)):
        try:
            tags[str(row.get("tag") or "")] = float(row.get("weight") or 0)
        except (TypeError, ValueError):
            continue
    return genres, tags


def completed_book_ids(user_id: int, fetch_all) -> set[int]:
    rows = _rows(
        fetch_all,
        """
        SELECT book_id FROM library_entries
        WHERE user_id=%s AND (
            LOWER(COALESCE(reading_status, '')) IN ('completed', 'complete', 'finished', 'done', 'history')
            OR COALESCE(reading_progress_percent, 0) >= 95
        )
        """,
        (int(user_id),),
    )
    out: set[int] = set()
    for row in rows:
        try:
            out.add(int(row.get("book_id") or 0))
        except (TypeError, ValueError):
            continue
    return out


def cache_get(cache_key: str, fetch_all, logger) -> dict | None:
    rows = _rows(
        fetch_all,
        "SELECT payload, expires_at FROM recommendation_cache WHERE cache_key=%s LIMIT 1",
        (cache_key,),
    )
    if not rows:
        return None
    try:
        if int(rows[0].get("expires_at") or 0) < int(time.time()):
            return None
        payload = rows[0].get("payload")
        data = json.loads(payload) if isinstance(payload, str) else payload
        return data if isinstance(data, dict) else None
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        logger.debug("recommendation cache decode failed: %s", exc)
        return None


def cache_set(cache_key: str, payload: dict, execute_write, logger, ttl_seconds: int | None = None) -> None:
    ttl = RECOMMENDATION_CACHE_TTL_SECONDS if ttl_seconds is None else max(0, int(ttl_seconds))
    expires_at = int(time.time()) + ttl
    try:
        execute_write("DELETE FROM recommendation_cache WHERE cache_key=%s", (cache_key,))
        execute_write(
            "INSERT INTO recommendation_cache (cache_key, payload, expires_at) VALUES (%s, %s, %s)",
            (cache_key, json.dumps(payload, default=str), expires_at),
        )
    except Exception as exc:
        logger.debug("recommendation cache write skipped: %s", exc)


def invalidate_user_cache(user_id: int, execute_write, logger) -> None:
    try:
        execute_write(
            "DELETE FROM recommendation_cache WHERE cache_key LIKE %s",
            (f"reco:u{int(user_id)}:%",),
        )
    except Exception as exc:
        logger.debug("recommendation cache invalidate skipped: %s", exc)
