"""Read-only data access for training and regional ranking.

The service never writes to the Wingsaga database. It reads the existing
interaction tables (reading events, library, likes, reviews) plus anonymous
visitor events and story metadata (genres, tags, language).
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from .config import settings


def _connect():
    if settings.db_type == "sqlite":
        connection = sqlite3.connect(settings.sqlite_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection
    try:
        import mysql.connector as mysql_connector
    except ModuleNotFoundError as exc:  # pragma: no cover - deployment dependency
        raise RuntimeError("mysql-connector-python is required for DB_TYPE=mysql") from exc
    return mysql_connector.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_database,
        connection_timeout=10,
        autocommit=True,
    )


def query(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    connection = _connect()
    try:
        if settings.db_type == "sqlite":
            cursor = connection.cursor()
        else:
            cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(sql.replace("%s", "?") if settings.db_type == "sqlite" else sql, params)
            rows = cursor.fetchall()
        finally:
            cursor.close()
        if settings.db_type == "sqlite":
            return [dict(row) for row in rows or []]
        return list(rows or [])
    finally:
        connection.close()


def _safe_query(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    try:
        return query(sql, params)
    except Exception:
        return []


def load_interactions() -> list[tuple[str, int, float]]:
    """Return ``[(user_key, book_id, weight)]`` from existing behaviour data."""
    weights: dict[tuple[str, int], float] = defaultdict(float)

    def add(rows: list[dict], weight_column: str, user_column: str = "user_id") -> None:
        for row in rows:
            try:
                book_id = int(row.get("book_id") or 0)
            except (TypeError, ValueError):
                continue
            user_key = str(row.get(user_column) or "").strip()
            if book_id <= 0 or not user_key:
                continue
            try:
                weight = float(row.get(weight_column) or 1.0)
            except (TypeError, ValueError):
                weight = 1.0
            key = (f"u{user_key}" if user_column == "user_id" else f"v{user_key}", book_id)
            weights[key] += max(0.0, min(10.0, weight))

    add(_safe_query(
        "SELECT user_id, book_id, SUM(weight) AS weight FROM user_reading_events "
        "WHERE book_id>0 AND user_id>0 GROUP BY user_id, book_id"
    ), "weight")
    add(_safe_query(
        "SELECT user_id, book_id, "
        "CASE WHEN COALESCE(reading_progress_percent,0)>=80 THEN 4.0 "
        "WHEN COALESCE(reading_progress_percent,0)>=30 THEN 2.5 ELSE 1.5 END AS weight "
        "FROM library_entries WHERE book_id>0"
    ), "weight")
    add(_safe_query(
        "SELECT user_id, book_id, 3.0 AS weight FROM book_likes WHERE book_id>0"
    ), "weight")
    add(_safe_query(
        "SELECT user_id, book_id, COALESCE(rating,0) AS weight FROM book_reviews "
        "WHERE book_id>0 AND COALESCE(rating,0)>=3"
    ), "weight")
    add(_safe_query(
        "SELECT e.visitor_id, e.book_id, SUM(e.weight) AS weight "
        "FROM visitor_reading_events e "
        "JOIN visitor_profiles p ON p.visitor_id=e.visitor_id "
        "WHERE e.book_id>0 AND COALESCE(p.consent_personalization,0)=1 "
        "GROUP BY e.visitor_id, e.book_id"
    ), "weight", user_column="visitor_id")

    # A single user/book pair is capped so repeated clicks cannot dominate.
    return [
        (key[0], key[1], min(12.0, value))
        for key, value in weights.items()
    ][: settings.max_interaction_rows]


def load_stories() -> dict[int, dict[str, Any]]:
    rows = _safe_query(
        """
        SELECT id, COALESCE(primary_genre, genre, '') AS genre,
               COALESCE(secondary_genre, '') AS secondary_genre,
               COALESCE(language, '') AS language,
               COALESCE(view_count, 0) AS view_count,
               COALESCE(status_text, '') AS status_text
        FROM books
        """
    )
    stories: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            book_id = int(row.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if book_id <= 0:
            continue
        status = str(row.get("status_text") or "").strip().lower()
        if status.startswith("draft") or status.startswith("unpublish") or status in {"private", "unlisted"}:
            continue
        stories[book_id] = {
            "genres": {
                value for value in (
                    str(row.get("genre") or "").strip().casefold(),
                    str(row.get("secondary_genre") or "").strip().casefold(),
                ) if value
            },
            "language": str(row.get("language") or "").strip().casefold(),
            "tags": set(),
            "view_count": int(row.get("view_count") or 0),
        }
    tags_by_book: dict[int, set[str]] = defaultdict(set)
    for row in _safe_query(
        "SELECT bt.book_id, t.name FROM book_tags bt JOIN tags t ON t.id=bt.tag_id"
    ):
        try:
            book_id = int(row.get("book_id") or 0)
        except (TypeError, ValueError):
            continue
        name = str(row.get("name") or "").strip().casefold()
        if book_id in stories and name:
            tags_by_book[book_id].add(name)
    for book_id, tags in tags_by_book.items():
        stories[book_id]["tags"] = tags
    return stories


def load_user_countries() -> dict[str, str]:
    rows = _safe_query("SELECT id, COALESCE(country, '') AS country FROM app_users")
    out: dict[str, str] = {}
    for row in rows:
        try:
            uid = int(row.get("id") or 0)
        except (TypeError, ValueError):
            continue
        country = str(row.get("country") or "").strip().upper()
        if uid > 0:
            out[f"u{uid}"] = country
    for row in _safe_query(
        "SELECT visitor_id, COALESCE(country_code, '') AS country FROM visitor_profiles "
        "WHERE COALESCE(consent_personalization,0)=1"
    ):
        visitor_id = str(row.get("visitor_id") or "").strip()
        country = str(row.get("country") or "").strip().upper()
        if visitor_id:
            out[f"v{visitor_id}"] = country
    return out


def load_visitor_languages() -> dict[str, str]:
    rows = _safe_query(
        "SELECT visitor_id, COALESCE(language, '') AS language FROM visitor_profiles "
        "WHERE COALESCE(consent_personalization,0)=1"
    )
    return {
        f"v{str(row.get('visitor_id') or '').strip()}": str(row.get("language") or "").strip().casefold()
        for row in rows
        if row.get("visitor_id")
    }


def regional_popularity(country_code: str = "", language: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Country/language popularity ranking independent of the LightFM model."""
    conditions = ["b.id>0"]
    params: list[Any] = []
    if country_code:
        conditions.append("(UPPER(COALESCE(u.country,''))=UPPER(%s) OR LOWER(COALESCE(u.country,''))=LOWER(%s))")
        params.extend([country_code, country_code])
    if language:
        conditions.append("LOWER(COALESCE(b.language,''))=LOWER(%s)")
        params.append(language)
    params.append(max(1, min(100, int(limit))))
    rows = _safe_query(
        f"""
        SELECT b.id AS book_id, b.title, COALESCE(b.language,'') AS language,
               COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre,
               COALESCE(SUM(e.weight), 0) AS engagement,
               COALESCE(b.view_count, 0) AS view_count
        FROM books b
        LEFT JOIN user_reading_events e ON e.book_id=b.id
        LEFT JOIN app_users u ON u.id=e.user_id
        WHERE {" AND ".join(conditions)}
          AND LOWER(TRIM(COALESCE(b.status_text,''))) NOT LIKE 'draft%%'
          AND LOWER(TRIM(COALESCE(b.status_text,''))) NOT IN ('private','unlisted')
        GROUP BY b.id, b.title, b.language, b.primary_genre, b.genre, b.view_count
        ORDER BY engagement DESC, view_count DESC, b.id DESC
        LIMIT %s
        """,
        tuple(params),
    )
    return rows


def counts() -> dict[str, int]:
    users = _safe_query("SELECT COUNT(*) AS n FROM app_users")
    stories = _safe_query(
        "SELECT COUNT(*) AS n FROM books WHERE LOWER(TRIM(COALESCE(status_text,''))) "
        "NOT LIKE 'draft%%' AND LOWER(TRIM(COALESCE(status_text,''))) NOT IN ('private','unlisted')"
    )
    events = _safe_query("SELECT COUNT(*) AS n FROM user_reading_events")
    visitors = _safe_query(
        "SELECT COUNT(*) AS n FROM visitor_reading_events e "
        "JOIN visitor_profiles p ON p.visitor_id=e.visitor_id "
        "WHERE COALESCE(p.consent_personalization,0)=1"
    )
    def value(rows):
        return int(rows[0].get("n") or 0) if rows else 0
    return {
        "users": value(users),
        "stories": value(stories),
        "reading_events": value(events),
        "visitor_events": value(visitors),
    }
