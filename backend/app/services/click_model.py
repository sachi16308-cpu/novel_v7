"""Learned click-probability recommender for the home feed.

This is the port of the reference recommender in the ``Recommendation-system``
attachment. The reference project does not rank stories with hand-tuned
weights: it builds one feature row per (reader, item) pair, runs the trained
model over every candidate and sorts the resulting click probabilities:

    result = merge(reader_features, item_features)   # user x post
    preds  = model.predict_proba(result)[:, 1]
    return posts sorted by prediction

The same pipeline runs here, with two practical differences forced by this
backend:

* the attachment ships an XGBoost ``.pkl`` trained on an external Postgres
  dataset. That artefact is not part of this repository and XGBoost is not an
  API runtime dependency, so the click model is a small logistic regression
  (the same "user x item -> probability" model) trained in pure Python from
  the interactions already stored in the application database;
* training data comes from this product's own tables (``user_reading_events``,
  ``library_entries``, ``book_likes``, ``user_search_history``) instead of the
  attachment's ``artem_lesson_22_user_item_features`` table.

Published weights are stored in ``reco_click_model`` so every API container
serves the same model and keeps it across restarts. Everything degrades to
"no click model" (the existing heuristic ranking) when the table is missing or
there is not enough behaviour to train on.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

TABLE = "reco_click_model"

# The feature order is part of the stored payload: never reorder without
# retraining, or an old payload would be applied to the wrong columns.
FEATURE_NAMES = [
    "genre_match",
    "tag_match",
    "language_match",
    "search_match",
    "author_match",
    "popularity",
    "freshness",
    "quality",
]

# Keep the learned click model as a useful signal while it grows. It currently
# has less evidence than the collaborative, regional and content rankers.
MODEL_WEIGHT = 0.4

# Short on purpose: when one process publishes new weights, every other
# process must pick them up quickly instead of serving the previous model.
MODEL_TTL_SECONDS = 60.0
TRAIN_INTERVAL_SECONDS = 6 * 3600.0
MIN_SAMPLES = 40
NEGATIVE_RATIO = 3
MAX_POSITIVES_PER_READER = 120
MAX_TRAIN_ROWS = 20000

READING_EVENT_WEIGHTS = {
    "view": 1.0,
    "chapter_read": 2.0,
    "bookmark": 5.0,
    "like": 3.0,
    "completed": 4.0,
    "preference": 0.0,
}

_READY = False
_TRAIN_LOCK = threading.Lock()
_TRAIN_STATE = {"last_attempt": 0.0, "running": False}
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"payload": None, "loaded_at": 0.0}

_TABLE_DDL = {
    "mysql": """
        CREATE TABLE IF NOT EXISTS {table} (
            id INT PRIMARY KEY,
            payload MEDIUMTEXT NOT NULL,
            trained_at TIMESTAMP NULL,
            samples INT NOT NULL DEFAULT 0,
            positives INT NOT NULL DEFAULT 0,
            log_loss FLOAT NOT NULL DEFAULT 0,
            auc FLOAT NOT NULL DEFAULT 0
        )
    """,
    "sqlite": """
        CREATE TABLE IF NOT EXISTS {table} (
            id INTEGER PRIMARY KEY,
            payload TEXT NOT NULL,
            trained_at TEXT NULL,
            samples INTEGER NOT NULL DEFAULT 0,
            positives INTEGER NOT NULL DEFAULT 0,
            log_loss REAL NOT NULL DEFAULT 0,
            auc REAL NOT NULL DEFAULT 0
        )
    """,
}


# --------------------------------------------------------------------- helpers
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


def _sigmoid(value: float) -> float:
    if value >= 30.0:
        return 1.0
    if value <= -30.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-value))


def _age_days(value: Any) -> float:
    when: datetime | None = None
    if isinstance(value, datetime):
        when = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    else:
        text = str(value or "").strip()
        if text:
            for candidate in (text, text.replace(" ", "T"), text[:19].replace(" ", "T")):
                try:
                    parsed = datetime.fromisoformat(candidate)
                    when = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue
    if when is None:
        return 365.0
    return max(
        0.0, (datetime.now(timezone.utc) - when).total_seconds() / 86400.0
    )


def _scale(value: float, mean: float, std: float, bound: float = 3.0) -> float:
    """Standardise one feature and bound it.

    A story whose popularity sits far outside the training spread must not be
    able to flip the probability on its own; the reference tree model is
    naturally bounded, a linear one is not. Clipping keeps every feature inside
    three standard deviations of what the model was trained on.
    """
    scaled = (value - mean) / (std or 1.0)
    return max(-bound, min(bound, scaled))


def _normalize(weights: dict[str, float]) -> dict[str, float]:
    """Scale a preference dict so its strongest entry is 1.0."""
    positive = {name: value for name, value in weights.items() if value > 0}
    if not positive:
        return {}
    top = max(positive.values()) or 1.0
    return {name: value / top for name, value in positive.items()}


def _book_genres(book: dict[str, Any]) -> set[str]:
    return {
        str(book.get(key) or "").strip().casefold()
        for key in ("primary_genre", "secondary_genre", "genre")
    } - {""}


def _book_haystack(book: dict[str, Any], tags: Iterable[str]) -> str:
    return " ".join(
        (
            str(book.get("title") or ""),
            str(book.get("description") or ""),
            *sorted(_book_genres(book)),
            *sorted(tags),
        )
    ).casefold()


# ---------------------------------------------------------------------- schema
def ensure_tables(execute_write, use_sqlite: bool, logger) -> None:
    global _READY
    if _READY:
        return
    try:
        execute_write(
            _TABLE_DDL["sqlite" if use_sqlite else "mysql"].format(table=TABLE), ()
        )
        _READY = True
    except Exception as exc:  # pragma: no cover - schema best effort
        logger.warning("click model table ensure failed: %s", exc)


# ---------------------------------------------------------------- feature data
def book_catalogue(fetch_all) -> dict[int, dict[str, Any]]:
    """Public stories with the item-side features used by the model."""
    books: dict[int, dict[str, Any]] = {}
    for row in _rows(
        fetch_all,
        """
        SELECT b.id,
               b.user_id,
               COALESCE(b.title, '') AS title,
               COALESCE(b.description, '') AS description,
               COALESCE(b.primary_genre, b.genre, '') AS primary_genre,
               COALESCE(b.secondary_genre, '') AS secondary_genre,
               COALESCE(b.genre, '') AS genre,
               COALESCE(b.language, '') AS language,
               COALESCE(b.view_count, 0) AS view_count,
               COALESCE(b.rating, 0) AS rating,
               COALESCE(b.status_text, '') AS status_text,
               COALESCE((
                   SELECT MIN(c.created_at) FROM chapters c WHERE c.story_id=b.id
               ), '') AS first_chapter_at
        FROM books b
        WHERE TRIM(COALESCE(b.title, '')) <> ''
        """,
    ):
        book_id = _as_int(_row_get(row, "id"))
        if book_id <= 0:
            continue
        status = str(_row_get(row, "status_text") or "").strip().casefold()
        if any(
            token in status
            for token in ("draft", "unpublish", "delet", "remov", "hidden", "private")
        ):
            continue
        books[book_id] = {
            "id": book_id,
            "author": _as_int(_row_get(row, "user_id")),
            "title": str(_row_get(row, "title") or ""),
            "description": str(_row_get(row, "description") or "")[:400],
            "primary_genre": str(_row_get(row, "primary_genre") or ""),
            "secondary_genre": str(_row_get(row, "secondary_genre") or ""),
            "genre": str(_row_get(row, "genre") or ""),
            "language": str(_row_get(row, "language") or "").strip().casefold(),
            "views": _as_float(_row_get(row, "view_count")),
            "rating": _as_float(_row_get(row, "rating")),
            "age_days": _age_days(_row_get(row, "first_chapter_at")),
            "tags": set(),
        }

    likes = {
        _as_int(_row_get(row, "book_id")): _as_float(_row_get(row, "likes"))
        for row in _rows(
            fetch_all,
            "SELECT book_id, COUNT(*) AS likes FROM book_likes GROUP BY book_id",
        )
    }
    for book_id, count in likes.items():
        if book_id in books:
            books[book_id]["likes"] = count
    for book in books.values():
        book.setdefault("likes", 0.0)

    for row in _rows(
        fetch_all,
        """
        SELECT bt.book_id, t.name
        FROM book_tags bt JOIN tags t ON t.id=bt.tag_id
        """,
    ):
        book_id = _as_int(_row_get(row, "book_id"))
        name = str(_row_get(row, "name") or "").strip().casefold()
        if book_id in books and name:
            books[book_id]["tags"].add(name)
    return books


def interactions(fetch_all) -> dict[int, dict[int, float]]:
    """Weighted (reader -> story) positives, the labels of the click model."""
    out: dict[int, dict[int, float]] = {}

    def add(uid: int, book_id: int, weight: float) -> None:
        if uid <= 0 or book_id <= 0 or weight <= 0:
            return
        bucket = out.setdefault(uid, {})
        bucket[book_id] = bucket.get(book_id, 0.0) + weight

    for row in _rows(
        fetch_all,
        """
        SELECT user_id, book_id, event_type, weight
        FROM user_reading_events
        WHERE user_id>0 AND book_id>0
        """,
    ):
        event_type = str(_row_get(row, "event_type") or "").strip().casefold()
        base = READING_EVENT_WEIGHTS.get(event_type)
        if base is None:
            continue
        weight = base * max(0.5, _as_float(_row_get(row, "weight"), 1.0))
        add(_as_int(_row_get(row, "user_id")), _as_int(_row_get(row, "book_id")), weight)

    for row in _rows(
        fetch_all,
        "SELECT user_id, book_id FROM library_entries WHERE user_id>0 AND book_id>0",
    ):
        add(_as_int(_row_get(row, "user_id")), _as_int(_row_get(row, "book_id")), 4.0)

    for row in _rows(
        fetch_all,
        "SELECT user_id, book_id FROM book_likes WHERE user_id>0 AND book_id>0",
    ):
        add(_as_int(_row_get(row, "user_id")), _as_int(_row_get(row, "book_id")), 3.0)
    return out


def search_history(fetch_all) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for row in _rows(
        fetch_all,
        "SELECT user_id, term FROM user_search_history WHERE user_id>0",
    ):
        uid = _as_int(_row_get(row, "user_id"))
        term = str(_row_get(row, "term") or "").strip().casefold()
        if uid > 0 and term:
            bucket = out.setdefault(uid, [])
            if term not in bucket:
                bucket.append(term)
    return out


def reader_profile(
    *,
    genres: dict[str, float] | None = None,
    tags: dict[str, float] | None = None,
    languages: dict[str, float] | None = None,
    authors: Iterable[int] | None = None,
    search_terms: Iterable[str] | None = None,
) -> dict[str, Any]:
    """The user half of the user x item feature row."""
    return {
        "genres": _normalize(
            {
                str(name).strip().casefold(): _as_float(weight)
                for name, weight in (genres or {}).items()
            }
        ),
        "tags": _normalize(
            {
                str(name).strip().casefold(): _as_float(weight)
                for name, weight in (tags or {}).items()
            }
        ),
        "languages": _normalize(
            {
                str(name).strip().casefold(): _as_float(weight)
                for name, weight in (languages or {}).items()
            }
        ),
        "authors": {_as_int(value) for value in (authors or ()) if _as_int(value) > 0},
        "search_terms": tuple(
            str(term).strip().casefold() for term in (search_terms or ()) if str(term).strip()
        ),
        "sources": set(),
    }


def _profile_from_books(
    books: dict[int, dict[str, Any]],
    weights: dict[int, float],
    searches: Iterable[str] = (),
) -> dict[str, Any]:
    genres: dict[str, float] = {}
    tags: dict[str, float] = {}
    languages: dict[str, float] = {}
    authors: set[int] = set()
    sources: set[int] = set()
    for book_id, weight in weights.items():
        book = books.get(int(book_id))
        if not book or weight <= 0:
            continue
        sources.add(int(book_id))
        for name in _book_genres(book):
            genres[name] = genres.get(name, 0.0) + weight
        for name in book["tags"]:
            tags[name] = tags.get(name, 0.0) + weight
        language = book["language"]
        if language:
            languages[language] = languages.get(language, 0.0) + weight
        if book["author"] > 0:
            authors.add(book["author"])
    profile = reader_profile(
        genres=genres,
        tags=tags,
        languages=languages,
        authors=authors,
        search_terms=searches,
    )
    profile["sources"] = sources
    return profile


def book_signals(book: dict[str, Any]) -> dict[str, Any]:
    """The item half of the user x item feature row (engine-side shape)."""
    return {
        "genres": book.get("genres") or _book_genres(book),
        "tags": book.get("tags") or set(),
        "language": str(book.get("language") or "").strip().casefold(),
        "author": _as_int(book.get("author") or book.get("user_id")),
        "views": _as_float(book.get("views") or book.get("view_count")),
        "likes": _as_float(book.get("likes") or book.get("likes_count")),
        "rating": _as_float(book.get("rating")),
        "age_days": _as_float(book.get("age_days")),
        "title": str(book.get("title") or ""),
        "description": str(book.get("description") or ""),
    }


def build_features(
    profile: dict[str, Any],
    book: dict[str, Any],
    *,
    popularity_max: float,
) -> dict[str, float]:
    """One model row: the same fields at training and at request time."""
    signals = book_signals(book)
    genres = signals["genres"]
    tags = signals["tags"]

    genre_prefs = profile.get("genres") or {}
    genre_match = max(
        (genre_prefs.get(name, 0.0) for name in genres), default=0.0
    )
    tag_prefs = profile.get("tags") or {}
    tag_hits = sum(tag_prefs.get(name, 0.0) for name in tags)
    tag_match = min(1.0, tag_hits / max(1.0, min(3.0, float(len(tags) or 1))))

    language_match = (profile.get("languages") or {}).get(signals["language"], 0.0)

    sources = profile.get("sources") or set()
    search_terms = profile.get("search_terms") or ()
    search_match = 0.0
    if search_terms:
        haystack = _book_haystack(signals, tags)
        hits = sum(1 for term in search_terms if term and term in haystack)
        search_match = min(1.0, hits / 2.0)

    author_match = 1.0 if signals["author"] in (profile.get("authors") or set()) else 0.0

    popularity = 0.0
    if popularity_max > 0:
        raw = signals["views"] + 3.0 * signals["likes"]
        popularity = min(1.0, math.log1p(max(0.0, raw)) / math.log1p(popularity_max))

    freshness = max(0.0, 1.0 - min(signals["age_days"], 365.0) / 365.0)
    quality = min(1.0, max(0.0, signals["rating"]) / 5.0)

    return {
        "genre_match": min(1.0, max(0.0, genre_match)),
        "tag_match": tag_match,
        "language_match": min(1.0, max(0.0, language_match)),
        "search_match": search_match,
        "author_match": author_match,
        "popularity": popularity,
        "freshness": freshness,
        "quality": quality,
    }


def popularity_max(books: dict[int, dict[str, Any]]) -> float:
    return max(
        (
            _as_float(book.get("views")) + 3.0 * _as_float(book.get("likes"))
            for book in books.values()
        ),
        default=0.0,
    )


# --------------------------------------------------------------------- training
def build_dataset(
    books: dict[int, dict[str, Any]],
    activity: dict[int, dict[int, float]],
    searches: dict[int, list[str]],
    *,
    include_reader_ids: bool = False,
) -> list[tuple[Any, ...]]:
    """Labelled rows: real interactions (1) plus sampled non-interactions (0)."""
    top_popularity = popularity_max(books)
    public_ids = sorted(books)
    rows: list[tuple[Any, ...]] = []
    for uid in sorted(activity):
        weights = activity[uid] or {}
        positives = [
            book_id
            for book_id in weights
            if book_id in books and books[book_id]["author"] != uid
        ]
        if not positives:
            continue
        positives = positives[:MAX_POSITIVES_PER_READER]
        terms = searches.get(uid, [])
        # Leave-one-out profile for each positive so the label is never part of
        # the features that predict it.
        for book_id in positives:
            leave_one_out = {
                key: value for key, value in weights.items() if key != book_id
            }
            profile = _profile_from_books(books, leave_one_out, terms)
            features = build_features(
                profile, books[book_id], popularity_max=top_popularity
            )
            rows.append((uid, features, 1.0) if include_reader_ids else (features, 1.0))

        profile = _profile_from_books(books, weights, terms)
        seen = set(weights)
        candidates = [book_id for book_id in public_ids if book_id not in seen]
        rng = random.Random(f"neg:{uid}")
        wanted = min(len(candidates), max(4, NEGATIVE_RATIO * len(positives)))
        for book_id in rng.sample(candidates, wanted) if wanted else ():
            features = build_features(
                profile, books[book_id], popularity_max=top_popularity
            )
            rows.append((uid, features, 0.0) if include_reader_ids else (features, 0.0))
        if len(rows) >= MAX_TRAIN_ROWS:
            break
    return rows[:MAX_TRAIN_ROWS]


def fit_model(
    rows: list[tuple[dict[str, float], float]],
    *,
    evaluation_rows: list[tuple[dict[str, float], float]] | None = None,
    iterations: int = 400,
    learning_rate: float = 0.7,
    l2: float = 0.01,
) -> dict[str, Any]:
    """Fit the click model. Deterministic, pure Python, no numpy required."""
    if not rows:
        raise ValueError("no training rows")
    count = float(len(rows))
    positives = sum(1 for _features, label in rows if label >= 0.5)
    negatives = len(rows) - positives
    mean: dict[str, float] = {}
    std: dict[str, float] = {}
    for name in FEATURE_NAMES:
        values = [float(features.get(name, 0.0)) for features, _label in rows]
        avg = sum(values) / count
        variance = sum((value - avg) ** 2 for value in values) / count
        mean[name] = avg
        std[name] = math.sqrt(variance) or 1.0

    weights = {name: 0.0 for name in FEATURE_NAMES}
    prior = (positives + 1.0) / (len(rows) + 2.0)
    bias = math.log(prior / (1.0 - prior))

    for _ in range(max(1, iterations)):
        grad_bias = 0.0
        grad = {name: 0.0 for name in FEATURE_NAMES}
        for features, label in rows:
            z = bias
            scaled: dict[str, float] = {}
            for name in FEATURE_NAMES:
                value = _scale(
                    float(features.get(name, 0.0)), mean[name], std[name]
                )
                scaled[name] = value
                z += weights[name] * value
            error = _sigmoid(z) - float(label)
            grad_bias += error
            for name in FEATURE_NAMES:
                grad[name] += error * scaled[name]
        bias -= learning_rate * grad_bias / count
        for name in FEATURE_NAMES:
            weights[name] -= learning_rate * (
                grad[name] / count + l2 * weights[name]
            )

    scored_rows = evaluation_rows if evaluation_rows else rows
    predictions = [
        _sigmoid(
            bias
            + sum(
                weights[name]
                * _scale(float(features.get(name, 0.0)), mean[name], std[name])
                for name in FEATURE_NAMES
            )
        )
        for features, _label in scored_rows
    ]
    labels = [float(label) for _features, label in scored_rows]
    evaluation_count = float(len(scored_rows))
    eps = 1e-9
    log_loss = -sum(
        label * math.log(min(1.0 - eps, max(eps, pred)))
        + (1.0 - label) * math.log(min(1.0 - eps, max(eps, 1.0 - pred)))
        for pred, label in zip(predictions, labels)
    ) / evaluation_count
    auc = _auc(labels, predictions)

    return {
        "kind": "click-logistic",
        "features": list(FEATURE_NAMES),
        "weights": {name: round(value, 6) for name, value in weights.items()},
        "bias": round(bias, 6),
        "mean": {name: round(value, 6) for name, value in mean.items()},
        "std": {name: round(value, 6) for name, value in std.items()},
        "samples": len(rows),
        "positives": positives,
        "negatives": negatives,
        "validation_samples": len(evaluation_rows or []),
        "metrics_scope": "reader_holdout" if evaluation_rows else "training",
        "log_loss": round(log_loss, 6),
        "auc": round(auc, 6),
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "version": str(int(time.time())),
    }


def _auc(labels: list[float], scores: list[float]) -> float:
    """Rank-based AUC without external dependencies."""
    pairs = sorted(zip(scores, labels), key=lambda pair: pair[0])
    positives = sum(labels)
    negatives = len(labels) - positives
    if positives <= 0 or negatives <= 0:
        return 0.5
    rank_sum = 0.0
    index = 0
    while index < len(pairs):
        end = index
        while end + 1 < len(pairs) and pairs[end + 1][0] == pairs[index][0]:
            end += 1
        average_rank = (index + end) / 2.0 + 1.0
        for position in range(index, end + 1):
            if pairs[position][1] >= 0.5:
                rank_sum += average_rank
        index = end + 1
    return (rank_sum - positives * (positives + 1) / 2.0) / (positives * negatives)


# ------------------------------------------------------------------- publishing
def _write_model(execute_write, payload: dict[str, Any]) -> None:
    try:
        execute_write(f"DELETE FROM {TABLE}", ())
        execute_write(
            f"""
            INSERT INTO {TABLE} (id, payload, trained_at, samples, positives, log_loss, auc)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                1,
                json.dumps(payload, separators=(",", ":")),
                payload["trained_at"],
                int(payload["samples"]),
                int(payload["positives"]),
                float(payload["log_loss"]),
                float(payload["auc"]),
            ),
        )
    except Exception:
        # Some deployments keep a JSON payload as the only writable column.
        execute_write(f"DELETE FROM {TABLE}", ())
        execute_write(
            f"INSERT INTO {TABLE} (id, payload) VALUES (%s, %s)",
            (1, json.dumps(payload, separators=(",", ":"))),
        )


def train(fetch_all, execute_write, use_sqlite: bool, logger) -> dict[str, Any] | None:
    """Rebuild the click model from the live behaviour tables."""
    ensure_tables(execute_write, use_sqlite, logger)
    books = book_catalogue(fetch_all)
    if not books:
        return None
    activity = interactions(fetch_all)
    searches = search_history(fetch_all)
    labelled_rows = build_dataset(
        books, activity, searches, include_reader_ids=True
    )
    readers = sorted({int(row[0]) for row in labelled_rows})
    validation_readers = set(readers[::5]) if len(readers) >= 5 else set()
    if len(readers) >= 2 and not validation_readers:
        validation_readers.add(readers[-1])
    train_rows = [
        (features, label)
        for uid, features, label in labelled_rows
        if uid not in validation_readers
    ]
    validation_rows = [
        (features, label)
        for uid, features, label in labelled_rows
        if uid in validation_readers
    ]
    if len(train_rows) < MIN_SAMPLES:
        # Preserve the existing minimum-data behavior for tiny datasets; a
        # holdout is only useful when enough independent rows remain to fit.
        train_rows = [(features, label) for _uid, features, label in labelled_rows]
        validation_rows = []
        validation_readers = set()
    rows = train_rows
    if len(rows) < MIN_SAMPLES:
        logger.info(
            "click model not trained: %s samples below minimum %s",
            len(rows),
            MIN_SAMPLES,
        )
        return None
    iterations = 400 if len(rows) <= 8000 else (200 if len(rows) <= 15000 else 80)
    payload = fit_model(
        rows,
        evaluation_rows=validation_rows or None,
        iterations=iterations,
    )
    payload["popularity_max"] = round(popularity_max(books), 6)
    payload["books"] = len(books)
    payload["readers"] = len(activity)
    payload["validation_readers"] = len(validation_readers)
    _write_model(execute_write, payload)
    with _CACHE_LOCK:
        _CACHE["payload"] = payload
        _CACHE["loaded_at"] = time.monotonic()
    # New weights must not sit behind feed payloads cached with the old model.
    try:
        execute_write("DELETE FROM recommendation_cache", ())
    except Exception:
        pass
    logger.info(
        "click model trained: samples=%s positives=%s auc=%.3f log_loss=%.3f",
        payload["samples"],
        payload["positives"],
        payload["auc"],
        payload["log_loss"],
    )
    return payload


# ------------------------------------------------------------------------ read
def load_model(fetch_all, execute_write, use_sqlite: bool, logger) -> dict[str, Any] | None:
    """Published weights, cached per process for ``MODEL_TTL_SECONDS``."""
    now = time.monotonic()
    with _CACHE_LOCK:
        loaded_at = float(_CACHE.get("loaded_at") or 0.0)
        if now - loaded_at < MODEL_TTL_SECONDS:
            return _CACHE.get("payload")

    ensure_tables(execute_write, use_sqlite, logger)
    payload: dict[str, Any] | None = None
    rows = _rows(fetch_all, f"SELECT payload FROM {TABLE} WHERE id=1 LIMIT 1")
    if rows:
        raw = _row_get(rows[0], "payload")
        try:
            candidate = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(candidate, dict) and candidate.get("weights"):
                payload = candidate
        except (TypeError, ValueError) as exc:
            logger.warning("click model payload unreadable: %s", exc)
    with _CACHE_LOCK:
        _CACHE["payload"] = payload
        _CACHE["loaded_at"] = now
    return payload


def predict_proba(payload: dict[str, Any], features: dict[str, float]) -> float:
    """The port of ``model.predict_proba(...)[:, 1]`` for one candidate."""
    if not payload:
        return 0.0
    weights = payload.get("weights") or {}
    mean = payload.get("mean") or {}
    std = payload.get("std") or {}
    z = _as_float(payload.get("bias"), 0.0)
    for name in payload.get("features") or FEATURE_NAMES:
        value = _scale(
            _as_float(features.get(name), 0.0),
            _as_float(mean.get(name), 0.0),
            _as_float(std.get(name), 1.0),
        )
        z += _as_float(weights.get(name), 0.0) * value
    return _sigmoid(z)


def maybe_train_async(
    fetch_all,
    execute_write,
    use_sqlite: bool,
    logger,
    interval_seconds: float | None = None,
) -> bool:
    """Retrain in the background when the published model is stale.

    Called from the signed-in home-feed route. Requests never wait for the
    rebuild; they keep using the current ranking until it finishes. Set
    ``RECO_CLICK_MODEL_AUTO_TRAIN=false`` when a cron job runs
    ``scripts/train_click_model.py`` instead.
    """
    if str(os.getenv("RECO_CLICK_MODEL_AUTO_TRAIN", "true")).strip().lower() not in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return False
    if interval_seconds is None:
        try:
            interval_seconds = float(
                os.getenv("RECO_CLICK_MODEL_TRAIN_INTERVAL_SECONDS", TRAIN_INTERVAL_SECONDS)
                or TRAIN_INTERVAL_SECONDS
            )
        except (TypeError, ValueError):
            interval_seconds = TRAIN_INTERVAL_SECONDS
    now = time.monotonic()
    with _TRAIN_LOCK:
        if _TRAIN_STATE["running"]:
            return False
        if now - float(_TRAIN_STATE["last_attempt"] or 0.0) < max(60.0, interval_seconds):
            return False
        _TRAIN_STATE["last_attempt"] = now
        _TRAIN_STATE["running"] = True

    def _run() -> None:
        try:
            train(fetch_all, execute_write, use_sqlite, logger)
        except Exception as exc:  # pragma: no cover - background best effort
            logger.warning("click model training skipped: %s", exc)
        finally:
            with _TRAIN_LOCK:
                _TRAIN_STATE["running"] = False

    try:
        threading.Thread(target=_run, name="reco-click-model", daemon=True).start()
    except Exception as exc:
        with _TRAIN_LOCK:
            _TRAIN_STATE["running"] = False
        logger.debug("click model training thread skipped: %s", exc)
        return False
    return True


def version(payload: dict[str, Any] | None) -> str:
    """Short model version for cache keys and diagnostics."""
    if not payload:
        return "0"
    raw = str(payload.get("version") or payload.get("trained_at") or "0")
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
