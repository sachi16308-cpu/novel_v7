
"""Genre listing + books-by-genre (real DB data for Discover / hashtag-style hubs)."""
from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import HTTPException

LOGGER = logging.getLogger("novel_app.genre_routes")


def register_genre_routes(
    app,
    *,
    fetch_all: Callable,
    fetch_one: Callable | None = None,
    serialize_book: Callable | None = None,
    is_public_status: Callable | None = None,
) -> None:
    def _serialize(row):
        if serialize_book is not None:
            return serialize_book(row)
        if isinstance(row, dict):
            return dict(row)
        try:
            return dict(row)
        except Exception:
            return row

    def _public_clause():
        return """
            LOWER(TRIM(COALESCE(status_text, ''))) IN
            ('ongoing', 'completed', 'complete', 'finished', 'published',
             'publish', 'live', 'public', 'submitted')
        """

    @app.get("/api/genres")
    def list_genres():
        """Distinct official genres from public books + genres table."""
        from .genre_taxonomy import canonical_genre

        names: list[str] = []
        seen = set()
        try:
            rows = fetch_all(
                f"""
                SELECT name FROM genres
                WHERE COALESCE(name, '') <> ''
                ORDER BY name LIMIT 200
                """
            ) or []
            for r in rows:
                n = canonical_genre((r.get("name") if isinstance(r, dict) else r[0]) or "")
                if n and n.casefold() not in seen:
                    seen.add(n.casefold())
                    names.append(n)
        except Exception as exc:
            LOGGER.warning("genres table list: %s", exc)
        try:
            rows = fetch_all(
                f"""
                SELECT g AS name, COUNT(*) AS c FROM (
                  SELECT NULLIF(TRIM(primary_genre), '') AS g FROM books
                  WHERE {_public_clause()}
                  UNION ALL
                  SELECT NULLIF(TRIM(genre), '') FROM books WHERE {_public_clause()}
                  UNION ALL
                  SELECT NULLIF(TRIM(secondary_genre), '') FROM books WHERE {_public_clause()}
                ) x
                WHERE g IS NOT NULL AND g <> ''
                GROUP BY g
                ORDER BY c DESC, g ASC
                LIMIT 100
                """
            ) or []
            for r in rows:
                n = canonical_genre((r.get("name") if isinstance(r, dict) else r[0]) or "")
                if n and n.casefold() not in seen:
                    seen.add(n.casefold())
                    names.append(n)
        except Exception as exc:
            LOGGER.warning("genres from books: %s", exc)
        return {"items": names}

    @app.get("/api/genres/counts")
    def list_genre_story_counts():
        """Return uncached public-story counts grouped by canonical genre."""
        from .genre_taxonomy import canonical_genre

        try:
            rows = fetch_all(
                f"""
                SELECT id,
                       TRIM(COALESCE(NULLIF(primary_genre, ''),
                                     NULLIF(genre, ''), '')) AS primary_genre,
                       TRIM(COALESCE(secondary_genre, '')) AS secondary_genre
                FROM books
                WHERE {_public_clause()}
                """
            ) or []
        except Exception as exc:
            LOGGER.exception("genre story counts failed: %s", exc)
            raise HTTPException(status_code=500, detail="Could not load genre story counts") from exc
        story_ids_by_genre: dict[str, set] = {}
        for row in rows:
            book_id = row.get("id")
            for raw in (row.get("primary_genre"), row.get("secondary_genre")):
                name = canonical_genre(raw)
                if not name:
                    continue
                story_ids_by_genre.setdefault(name, set()).add(book_id)
        items = [
            {"name": name, "story_count": len(ids)}
            for name, ids in story_ids_by_genre.items()
        ]
        items.sort(key=lambda item: (-item["story_count"], item["name"].casefold()))
        return {"items": items}

    @app.get("/api/genres/{genre_name:path}/books")
    def list_books_by_genre(genre_name: str, sort: str | None = None):
        from urllib.parse import unquote
        from .content_quality import is_junk_story
        from .genre_taxonomy import canonical_genre, genre_variants
        clean = unquote(genre_name or "").strip()
        if not clean:
            raise HTTPException(status_code=400, detail="Genre required")
        display = canonical_genre(clean) or clean
        variants = genre_variants(display) or [clean.lower()]
        marks = ", ".join(["%s"] * len(variants))
        params = tuple(variants + variants)
        order = "COALESCE(b.rating, 0) DESC, b.id DESC"
        s = (sort or "top").strip().lower()
        if s in ("recent", "new"):
            order = "b.id DESC"
        elif s in ("trending", "views"):
            order = "COALESCE(b.view_count, 0) DESC, b.id DESC"
        try:
            rows = fetch_all(
                f"""
                SELECT b.* FROM books b
                WHERE {_public_clause()}
                  AND (
                    LOWER(TRIM(COALESCE(NULLIF(b.primary_genre, ''),
                                        NULLIF(b.genre, ''), ''))) IN ({marks})
                    OR LOWER(TRIM(COALESCE(b.secondary_genre, ''))) IN ({marks})
                  )
                ORDER BY {order}
                LIMIT 100
                """,
                params,
            ) or []
        except Exception as exc:
            LOGGER.warning("books by genre: %s", exc)
            rows = []
        rows = [r for r in rows if not is_junk_story(r)]
        return {
            "genre": display,
            "items": [_serialize(r) for r in rows],
            "count": len(rows),
        }

    LOGGER.info("genre routes registered")
