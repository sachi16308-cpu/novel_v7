"""Country/language popularity ranking (independent of LightFM)."""
from __future__ import annotations

from . import data_loader


def calculate(country_code: str = "", language: str = "", limit: int = 20) -> dict:
    rows = data_loader.regional_popularity(
        country_code=country_code, language=language, limit=limit
    )
    items = []
    for row in rows:
        try:
            book_id = int(row.get("book_id") or 0)
        except (TypeError, ValueError):
            continue
        if book_id <= 0:
            continue
        items.append({
            "book_id": book_id,
            "title": row.get("title") or "",
            "language": row.get("language") or "",
            "genre": row.get("genre") or "",
            "engagement": float(row.get("engagement") or 0),
            "view_count": int(row.get("view_count") or 0),
        })
    return {
        "country_code": country_code,
        "language": language,
        "items": items,
    }
