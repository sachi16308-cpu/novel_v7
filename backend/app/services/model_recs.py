"""Model-based recommendations stored in the application database.

This is the WingSaga recommendation pipeline ported from the Laravel/PHP
reference implementation to the FastAPI/MySQL backend. It runs alongside the
existing ranking engine (``reco_engine``) and the optional LightFM
microservice in ``recommendation/`` instead of replacing them:

* ``reco_user_interactions``  weighted user <-> story scores with time decay
* ``reco_user_profiles``      genre and language affinity per reader
* ``reco_story_popularity``   30-day engagement popularity per story
* ``reco_user_recommendations`` nightly LightFM output (per reader)
* ``reco_similar_stories``     nightly item-embedding neighbours
* ``reco_similar_readers``     nightly user-embedding neighbours (internal)
* ``reco_model_meta``          timestamps for the batch jobs

The hourly aggregation is written in Python (not raw SQL) so the same code
works for MySQL and SQLite. The nightly training itself lives in
``backend/scripts/train_recommendation_model.py`` because it needs LightFM,
numpy, pandas and scikit-learn, which are intentionally not runtime
dependencies of the API.

All helpers accept the ``fetch_all`` / ``execute_write`` callables from
``main.py`` so this module stays importable without touching app startup, and
every failure degrades to "no model signal" so the home page always renders.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
import threading
import time
from typing import Any, Callable

INTERACTIONS_TABLE = "reco_user_interactions"
PROFILES_TABLE = "reco_user_profiles"
POPULARITY_TABLE = "reco_story_popularity"
RECOMMENDATIONS_TABLE = "reco_user_recommendations"
SIMILAR_STORIES_TABLE = "reco_similar_stories"
SIMILAR_READERS_TABLE = "reco_similar_readers"
META_TABLE = "reco_model_meta"

# Event weights follow the reference implementation: a completed story is a
# much stronger signal than an opening, and engagement caps at 30 so one very
# active reader cannot dominate the collaborative model.
EVENT_WEIGHTS = {
    "view": 1.0,
    "chapter_read": 1.0,   # multiplied by the stored duration weight below
    "bookmark": 5.0,
    "like": 3.0,
    "completed": 8.0,
}
POPULARITY_EVENT_WEIGHTS = {
    "view": 1.0,
    "chapter_read": 1.0,
    "bookmark": 5.0,
    "like": 3.0,
    "completed": 8.0,
}
INTERACTION_CAP = 30.0
SCORE_HALF_LIFE_DAYS = 60.0

_READY = False
_AGGREGATE_LOCK = threading.Lock()
_AGGREGATE_STATE = {"last_attempt": 0.0, "running": False}


def _rows(fetch_all: Callable[..., Any], sql: str, params: tuple = ()) -> list[dict]:
    try:
        return list(fetch_all(sql, params) or [])
    except Exception:
        return []


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip()
    if not text:
        return None
    for candidate in (text, text.replace(" ", "T"), text[:19].replace(" ", "T")):
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _decay(created_at: Any, half_life_days: float = SCORE_HALF_LIFE_DAYS) -> float:
    when = _parse_dt(created_at)
    if when is None:
        return 1.0
    age_days = max(0.0, (datetime.now(timezone.utc) - when).total_seconds() / 86400.0)
    return math.exp(-age_days / max(1.0, half_life_days))


def _age_days(created_at: Any) -> float:
    when = _parse_dt(created_at)
    if when is None:
        return 0.0
    return max(0.0, (datetime.now(timezone.utc) - when).total_seconds() / 86400.0)


# --------------------------------------------------------------------- schema
_TABLE_DDL = {
    INTERACTIONS_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INT NOT NULL,
            book_id INT NOT NULL,
            score FLOAT NOT NULL DEFAULT 0,
            last_interaction_at TIMESTAMP NULL,
            PRIMARY KEY (user_id, book_id),
            INDEX idx_reco_interaction_book (book_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INTEGER NOT NULL,
            book_id INTEGER NOT NULL,
            score REAL NOT NULL DEFAULT 0,
            last_interaction_at TEXT NULL,
            PRIMARY KEY (user_id, book_id)
        )
        """,
    ),
    PROFILES_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INT PRIMARY KEY,
            genre_affinity TEXT NULL,
            language_pref TEXT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INTEGER PRIMARY KEY,
            genre_affinity TEXT NULL,
            language_pref TEXT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    POPULARITY_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            book_id INT PRIMARY KEY,
            score DOUBLE NOT NULL DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_reco_popularity_score (score)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            book_id INTEGER PRIMARY KEY,
            score REAL NOT NULL DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    RECOMMENDATIONS_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INT NOT NULL,
            book_id INT NOT NULL,
            `rank` SMALLINT NOT NULL,
            score FLOAT NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, book_id),
            INDEX idx_reco_recs_rank (user_id, `rank`)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INTEGER NOT NULL,
            book_id INTEGER NOT NULL,
            `rank` INTEGER NOT NULL,
            score REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, book_id)
        )
        """,
    ),
    SIMILAR_STORIES_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            book_id INT NOT NULL,
            similar_book_id INT NOT NULL,
            `rank` SMALLINT NOT NULL,
            score FLOAT NOT NULL DEFAULT 0,
            PRIMARY KEY (book_id, similar_book_id),
            INDEX idx_reco_similar_rank (book_id, `rank`)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            book_id INTEGER NOT NULL,
            similar_book_id INTEGER NOT NULL,
            `rank` INTEGER NOT NULL,
            score REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (book_id, similar_book_id)
        )
        """,
    ),
    SIMILAR_READERS_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INT NOT NULL,
            similar_user_id INT NOT NULL,
            `rank` SMALLINT NOT NULL,
            score FLOAT NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, similar_user_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            user_id INTEGER NOT NULL,
            similar_user_id INTEGER NOT NULL,
            `rank` INTEGER NOT NULL,
            score REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, similar_user_id)
        )
        """,
    ),
    META_TABLE: (
        """
        CREATE TABLE IF NOT EXISTS {table} (
            key_name VARCHAR(64) PRIMARY KEY,
            key_value VARCHAR(255) NOT NULL DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS {table} (
            key_name TEXT PRIMARY KEY,
            key_value TEXT NOT NULL DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
}


def ensure_tables(execute_write, use_sqlite: bool, logger) -> None:
    """Create the model tables once per process (best effort)."""
    global _READY
    if _READY:
        return
    try:
        for table, (mysql_ddl, sqlite_ddl) in _TABLE_DDL.items():
            execute_write(
                (sqlite_ddl if use_sqlite else mysql_ddl).format(table=table), ()
            )
        _READY = True
    except Exception as exc:  # pragma: no cover - schema best effort
        logger.warning("recommendation model tables ensure failed: %s", exc)


# ---------------------------------------------------------------------- write
def _insert_many(execute_write, table: str, columns: list[str], rows: list[tuple]) -> int:
    if not rows:
        return 0
    placeholders = "(" + ", ".join(["%s"] * len(columns)) + ")"
    column_sql = ", ".join(f"`{name}`" for name in columns)
    written = 0
    chunk_size = 250
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start:start + chunk_size]
        values_sql = ", ".join([placeholders] * len(chunk))
        params: list[Any] = [value for row in chunk for value in row]
        execute_write(
            f"INSERT INTO {table} ({column_sql}) VALUES {values_sql}", tuple(params)
        )
        written += len(chunk)
    return written


def _replace_table(execute_write, table: str, columns: list[str], rows: list[tuple]) -> int:
    execute_write(f"DELETE FROM {table}", ())
    return _insert_many(execute_write, table, columns, rows)


def _set_meta(execute_write, key: str, value: str) -> None:
    try:
        execute_write(f"DELETE FROM {META_TABLE} WHERE key_name=%s", (key,))
        execute_write(
            f"INSERT INTO {META_TABLE} (key_name, key_value) VALUES (%s, %s)",
            (key, value[:255]),
        )
    except Exception:
        pass


# ------------------------------------------------------------------ aggregate
def _event_score(event_type: str, weight: float) -> float:
    base = EVENT_WEIGHTS.get(str(event_type or "").strip().lower())
    if base is None:
        return 0.0
    if str(event_type).strip().lower() == "chapter_read":
        # ``weight`` already includes the reading-duration bonus (1.0 - 3.0);
        # map it onto the reference "minutes read, capped at 10" scale.
        return min(10.0, 3.0 * max(0.0, weight))
    return base


def _book_meta(fetch_all) -> dict[int, dict[str, Any]]:
    rows = _rows(
        fetch_all,
        """
        SELECT b.id,
               COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS primary_genre,
               COALESCE(b.secondary_genre, '') AS secondary_genre,
               COALESCE(b.language, '') AS language,
               COALESCE(b.view_count, 0) AS view_count,
               COALESCE(b.rating, 0) AS rating,
               COALESCE(b.status_text, '') AS status_text,
               COALESCE((
                   SELECT MIN(c.created_at) FROM chapters c WHERE c.story_id=b.id
               ), '') AS first_chapter_at,
               COALESCE((
                   SELECT COUNT(*) FROM chapters c WHERE c.story_id=b.id
               ), 0) AS chapters_count
        FROM books b
        WHERE TRIM(COALESCE(b.title, '')) <> ''
        """,
    )
    books: dict[int, dict[str, Any]] = {}
    for row in rows:
        book_id = _as_int(_row_get(row, "id"))
        if book_id <= 0:
            continue
        books[book_id] = {
            "primary_genre": str(_row_get(row, "primary_genre") or "").strip(),
            "secondary_genre": str(_row_get(row, "secondary_genre") or "").strip(),
            "language": str(_row_get(row, "language") or "").strip(),
            "view_count": _as_float(_row_get(row, "view_count")),
            "rating": _as_float(_row_get(row, "rating")),
            "status_text": str(_row_get(row, "status_text") or "").strip().casefold(),
            "first_chapter_at": _row_get(row, "first_chapter_at"),
            "chapters_count": _as_int(_row_get(row, "chapters_count")),
        }
    return books


def _is_public(book: dict[str, Any]) -> bool:
    status = book.get("status_text") or ""
    if not status:
        return True
    if any(token in status for token in ("draft", "unpublish", "delet", "remov", "hidden", "private")):
        return False
    return True


def aggregate(fetch_all, execute_write, use_sqlite: bool, logger) -> dict[str, int]:
    """Rebuild interaction scores, taste profiles and story popularity.

    This is the hourly job. It is deliberately incremental-free: a full rebuild
    of the small aggregate tables keeps the code simple and idempotent.
    """
    ensure_tables(execute_write, use_sqlite, logger)
    books = _book_meta(fetch_all)
    now = datetime.now(timezone.utc)
    cutoff = now.replace(microsecond=0)
    cutoff_text = (cutoff.timestamp() - 180 * 86400)
    try:
        cutoff_day = datetime.fromtimestamp(cutoff_text, tz=timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        cutoff_day = ""

    # 1) user <-> story scores, weighted and time-decayed.
    scores: dict[tuple[int, int], float] = {}
    last_seen: dict[tuple[int, int], datetime] = {}
    recent_activity: dict[int, float] = {}
    thirty_days_ago = now.timestamp() - 30 * 86400

    events = _rows(
        fetch_all,
        """
        SELECT user_id, book_id, event_type, weight, created_at
        FROM user_reading_events
        WHERE user_id>0 AND book_id>0 AND event_type<>'preference'
          AND COALESCE(event_day, '') >= %s
        """,
        (cutoff_day,),
    )
    for row in events:
        uid = _as_int(_row_get(row, "user_id"))
        bid = _as_int(_row_get(row, "book_id"))
        if uid <= 0 or bid <= 0 or bid not in books:
            continue
        event_type = str(_row_get(row, "event_type") or "").strip().lower()
        weight = _event_score(event_type, _as_float(_row_get(row, "weight"), 1.0))
        if weight == 0:
            continue
        created = _row_get(row, "created_at")
        decayed = weight * _decay(created)
        key = (uid, bid)
        scores[key] = scores.get(key, 0.0) + decayed
        when = _parse_dt(created)
        if when and (key not in last_seen or when > last_seen[key]):
            last_seen[key] = when
        when_ts = when.timestamp() if when else now.timestamp()
        if when_ts >= thirty_days_ago:
            recent_activity[bid] = recent_activity.get(bid, 0.0) + POPULARITY_EVENT_WEIGHTS.get(
                event_type, 0.0
            )

    # Library saves and likes are also stored outside the event table (the
    # direct routes write them without a recommendation event), so fold them in
    # unless an equivalent event already exists for that pair.
    for row in _rows(
        fetch_all,
        "SELECT user_id, book_id FROM library_entries WHERE user_id>0 AND book_id>0",
    ):
        uid = _as_int(_row_get(row, "user_id"))
        bid = _as_int(_row_get(row, "book_id"))
        if uid <= 0 or bid <= 0 or bid not in books:
            continue
        key = (uid, bid)
        if key in scores:
            continue
        scores[key] = scores.get(key, 0.0) + 5.0
        last_seen[key] = now
        recent_activity[bid] = recent_activity.get(bid, 0.0) + 5.0

    for row in _rows(
        fetch_all,
        "SELECT user_id, book_id, created_at FROM book_likes WHERE user_id>0 AND book_id>0",
    ):
        uid = _as_int(_row_get(row, "user_id"))
        bid = _as_int(_row_get(row, "book_id"))
        if uid <= 0 or bid <= 0 or bid not in books:
            continue
        key = (uid, bid)
        if key in scores:
            continue
        scores[key] = scores.get(key, 0.0) + 3.0
        when = _parse_dt(_row_get(row, "created_at"))
        last_seen[key] = when or now
        if (when.timestamp() if when else now.timestamp()) >= thirty_days_ago:
            recent_activity[bid] = recent_activity.get(bid, 0.0) + 3.0

    interaction_rows: list[tuple] = []
    for (uid, bid), raw_score in scores.items():
        clamped = max(-INTERACTION_CAP, min(INTERACTION_CAP, raw_score))
        if abs(clamped) < 0.0001:
            continue
        interacted = last_seen.get((uid, bid))
        interaction_rows.append((
            uid,
            bid,
            round(clamped, 4),
            (interacted or now).strftime("%Y-%m-%d %H:%M:%S"),
        ))

    # 2) Taste profile: genre and language shares from positive signals only.
    genre_totals: dict[int, dict[str, float]] = {}
    language_totals: dict[int, dict[str, float]] = {}
    for (uid, bid), raw_score in scores.items():
        if raw_score <= 0:
            continue
        book = books.get(bid) or {}
        for name in (book.get("primary_genre"), book.get("secondary_genre")):
            name = str(name or "").strip()
            if name:
                bucket = genre_totals.setdefault(uid, {})
                bucket[name] = bucket.get(name, 0.0) + raw_score
        language = str(book.get("language") or "").strip()
        if language:
            bucket = language_totals.setdefault(uid, {})
            bucket[language] = bucket.get(language, 0.0) + raw_score

    def _shares(values: dict[str, float]) -> dict[str, float]:
        total = sum(max(0.0, value) for value in values.values()) or 1.0
        ranked = sorted(
            ((name, value / total) for name, value in values.items() if value > 0),
            key=lambda pair: pair[1],
            reverse=True,
        )
        return {name: round(share, 4) for name, share in ranked[:20]}

    profile_rows: list[tuple] = []
    for uid in sorted(set(genre_totals) | set(language_totals)):
        profile_rows.append((
            uid,
            json.dumps(_shares(genre_totals.get(uid, {}))),
            json.dumps(_shares(language_totals.get(uid, {}))),
        ))

    # 3) Global popularity: recent engagement, decayed for older catalogues.
    popularity_rows: list[tuple] = []
    for bid, book in books.items():
        if not _is_public(book) or int(book.get("chapters_count") or 0) < 3:
            continue
        activity = recent_activity.get(bid, 0.0)
        activity += 2.0 * math.log1p(max(0.0, _as_float(book.get("view_count"))))
        activity += max(0.0, _as_float(book.get("rating")))
        age = _age_days(book.get("first_chapter_at"))
        popularity = activity / math.pow(age + 2.0, 1.5)
        popularity_rows.append((bid, round(popularity, 6)))

    written = {
        "interactions": _replace_table(
            execute_write,
            INTERACTIONS_TABLE,
            ["user_id", "book_id", "score", "last_interaction_at"],
            interaction_rows,
        ),
        "profiles": _replace_table(
            execute_write,
            PROFILES_TABLE,
            ["user_id", "genre_affinity", "language_pref"],
            profile_rows,
        ),
        "popularity": _replace_table(
            execute_write,
            POPULARITY_TABLE,
            ["book_id", "score"],
            popularity_rows,
        ),
    }
    _set_meta(execute_write, "aggregated_at", now.strftime("%Y-%m-%d %H:%M:%S"))
    logger.info(
        "recommendation model aggregate: %s interactions, %s profiles, %s popular stories",
        written["interactions"],
        written["profiles"],
        written["popularity"],
    )
    return written


def maybe_refresh_async(
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
    interval_seconds: float | None = None,
) -> bool:
    """Kick off the hourly aggregation in a background thread when it is stale.

    Called from the home-feed route for signed-in readers. The feed itself never
    waits for the rebuild; this request (and every request until it finishes)
    keeps using the existing ranking. Set ``RECO_MODEL_AUTO_AGGREGATE=false``
    when a cron job runs ``scripts/train_recommendation_model.py`` instead.
    """
    if str(os.getenv("RECO_MODEL_AUTO_AGGREGATE", "true")).strip().lower() not in (
        "1", "true", "yes", "on",
    ):
        return False
    if interval_seconds is None:
        try:
            interval_seconds = float(
                os.getenv("RECO_MODEL_AGGREGATE_INTERVAL_SECONDS", "3600") or 3600
            )
        except (TypeError, ValueError):
            interval_seconds = 3600.0
    now = time.monotonic()
    with _AGGREGATE_LOCK:
        if _AGGREGATE_STATE["running"]:
            return False
        if now - float(_AGGREGATE_STATE["last_attempt"] or 0.0) < max(60.0, interval_seconds):
            return False
        _AGGREGATE_STATE["last_attempt"] = now
        _AGGREGATE_STATE["running"] = True

    def _run() -> None:
        try:
            ensure_tables(execute_write, use_sqlite, logger)
            aggregate(fetch_all, execute_write, use_sqlite, logger)
        except Exception as exc:  # pragma: no cover - background best effort
            logger.warning("recommendation model aggregate skipped: %s", exc)
        finally:
            with _AGGREGATE_LOCK:
                _AGGREGATE_STATE["running"] = False

    try:
        threading.Thread(
            target=_run, name="reco-model-aggregate", daemon=True
        ).start()
    except Exception as exc:
        with _AGGREGATE_LOCK:
            _AGGREGATE_STATE["running"] = False
        logger.debug("recommendation model aggregate thread skipped: %s", exc)
        return False
    return True


# ----------------------------------------------------------------------- read
def _normalise(scores: list[tuple[int, float]]) -> dict[int, float]:
    """Min-max the model scores and blend in rank position.

    LightFM scores are not comparable across users, and a model trained on a
    tiny catalogue can return near-identical values. Half of the signal comes
    from the raw score, half from the stored rank, so the shelf order stays
    stable even when the score spread is flat.
    """
    if not scores:
        return {}
    values = [value for _bid, value in scores]
    lo, hi = min(values), max(values)
    span = hi - lo
    total = len(scores)
    result: dict[int, float] = {}
    for index, (book_id, score) in enumerate(scores):
        position = 1.0 - (index / max(1, total - 1))
        spread = ((score - lo) / span) if span > 1e-9 else 1.0
        result[book_id] = round(0.5 * spread + 0.5 * position, 6)
    return result


def user_scores(fetch_all, user_id: int, limit: int = 200) -> dict[int, float]:
    """Per-reader model scores as ``{book_id: 0..1}`` (higher is better)."""
    uid = int(user_id or 0)
    if uid <= 0:
        return {}
    rows = _rows(
        fetch_all,
        f"""
        SELECT book_id, score, `rank`
        FROM {RECOMMENDATIONS_TABLE}
        WHERE user_id=%s
        ORDER BY `rank` ASC
        LIMIT {max(1, min(1000, int(limit)))}
        """,
        (uid,),
    )
    scores: list[tuple[int, float]] = []
    for row in rows:
        book_id = _as_int(_row_get(row, "book_id"))
        if book_id > 0:
            scores.append((book_id, _as_float(_row_get(row, "score"))))
    return _normalise(scores)


def similar_story_ids(fetch_all, book_id: int, limit: int = 20) -> list[int]:
    """Precomputed item-embedding neighbours for one story."""
    bid = int(book_id or 0)
    if bid <= 0:
        return []
    rows = _rows(
        fetch_all,
        f"""
        SELECT similar_book_id
        FROM {SIMILAR_STORIES_TABLE}
        WHERE book_id=%s
        ORDER BY `rank` ASC
        LIMIT {max(1, min(100, int(limit)))}
        """,
        (bid,),
    )
    out: list[int] = []
    for row in rows:
        candidate = _as_int(_row_get(row, "similar_book_id"))
        if candidate > 0 and candidate != bid and candidate not in out:
            out.append(candidate)
    return out


def similar_reader_scores(
    fetch_all, user_id: int, limit: int = 50
) -> dict[int, float]:
    """Trained LightFM reader neighbours as ``{user_id: 0..1}``.

    The nightly job stores the top neighbours per reader in
    ``reco_similar_readers``. Their cosine similarity is in ``-1..1``; only the
    positive part is used and it is normalised against the strongest neighbour
    so it can be blended with the live history-overlap similarity.
    """
    uid = int(user_id or 0)
    if uid <= 0:
        return {}
    rows = _rows(
        fetch_all,
        f"""
        SELECT similar_user_id, score
        FROM {SIMILAR_READERS_TABLE}
        WHERE user_id=%s AND score>0
        ORDER BY `rank` ASC
        LIMIT {max(1, min(200, int(limit)))}
        """,
        (uid,),
    )
    values = [
        (_as_int(_row_get(row, "similar_user_id")), _as_float(_row_get(row, "score")))
        for row in rows
    ]
    values = [(peer, score) for peer, score in values if peer > 0 and score > 0]
    if not values:
        return {}
    top = max(score for _peer, score in values) or 1.0
    return {peer: max(0.0, score) / top for peer, score in values}


def model_summary(fetch_all) -> dict[str, Any]:
    """Whether a trained model is published and how much output it produced."""
    meta: dict[str, str] = {}
    for row in _rows(
        fetch_all, f"SELECT key_name, key_value FROM {META_TABLE}"
    ):
        name = str(_row_get(row, "key_name") or "").strip()
        if name:
            meta[name] = str(_row_get(row, "key_value") or "")

    def count(table: str) -> int:
        rows = _rows(fetch_all, f"SELECT COUNT(*) AS total FROM {table}")
        if not rows:
            return 0
        return _as_int(_row_get(rows[0], "total"))

    recommendations = count(RECOMMENDATIONS_TABLE)
    similar_stories = count(SIMILAR_STORIES_TABLE)
    similar_readers = count(SIMILAR_READERS_TABLE)
    trained_at = meta.get("trained_at", "")
    return {
        "ready": bool(trained_at) or recommendations > 0,
        "trained_at": trained_at,
        "metrics": meta.get("training_metrics", ""),
        "recommendations": recommendations,
        "similar_stories": similar_stories,
        "similar_readers": similar_readers,
    }


def popularity_scores(fetch_all, limit: int = 2000) -> dict[int, float]:
    """Global popularity normalised to 0..1 for the ranking engine."""
    rows = _rows(
        fetch_all,
        f"""
        SELECT book_id, score
        FROM {POPULARITY_TABLE}
        ORDER BY score DESC
        LIMIT {max(1, min(5000, int(limit)))}
        """,
    )
    values = [
        (_as_int(_row_get(row, "book_id")), _as_float(_row_get(row, "score")))
        for row in rows
    ]
    values = [(bid, score) for bid, score in values if bid > 0]
    if not values:
        return {}
    top = max(score for _bid, score in values) or 1.0
    return {bid: max(0.0, score) / top for bid, score in values}
