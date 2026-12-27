"""Server-rendered SEO pages for crawlers plus a dynamic sitemap.

Regular readers still get the React app. Search engine crawlers are routed by
nginx to ``/bot/<path>`` so they see real titles, descriptions, JSON-LD and
chapter lists without running JavaScript.
"""
from __future__ import annotations

from html import escape
import re
from typing import Any, Callable
from urllib.parse import quote

from fastapi import Response

from .content_quality import is_junk_story
from .genre_taxonomy import canonical_genre, genre_variants

ORIGIN = "https://wingsaga.com"

STATIC_PAGES = {
    "": ("Wingsaga | Read and Write Free Stories", "Read free novels and stories on Wingsaga. Discover trending books, follow authors, and start writing."),
    "about": ("About Wingsaga | Our Story", "Wingsaga is a home for original stories where readers discover new voices and writers grow their audience."),
    "privacy": ("Privacy Policy | Wingsaga", "How Wingsaga collects, uses, shares and protects your information."),
    "privacy-policy": ("Privacy Policy | Wingsaga", "How Wingsaga collects, uses, shares and protects your information."),
    "terms": ("Terms of Service | Wingsaga", "The rules, rights and responsibilities that keep Wingsaga a safe place to read and write."),
    "terms-of-service": ("Terms of Service | Wingsaga", "The rules, rights and responsibilities that keep Wingsaga a safe place to read and write."),
    "cookies": ("Cookie Policy | Wingsaga", "How Wingsaga uses cookies and local storage."),
    "cookie-policy": ("Cookie Policy | Wingsaga", "How Wingsaga uses cookies and local storage."),
    "help": ("Help Centre | Wingsaga", "Answers and support for readers and writers on Wingsaga."),
    "contact": ("Contact Us | Wingsaga", "Send a question, bug report or story issue to the Wingsaga team."),
    "content-guidelines": ("Content Guidelines | Wingsaga", "The content rules for stories published on Wingsaga."),
    "contests": ("Writing Contests | Wingsaga", "Writing contests and community events on Wingsaga."),
    "genres": ("Browse Genres | Wingsaga", "Browse free stories by genre on Wingsaga."),
}


def slugify(value: object) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().casefold())
    return text.strip("-")[:80] or "story"


def _public_clause() -> str:
    return """(
        LOWER(TRIM(COALESCE(status_text, ''))) NOT LIKE 'draft%'
        AND LOWER(TRIM(COALESCE(status_text, ''))) NOT LIKE 'unpublish%'
        AND LOWER(TRIM(COALESCE(status_text, ''))) NOT IN ('private', 'unlisted', 'hidden')
    )"""


def _abs_asset(path: object) -> str:
    raw = str(path or "").strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    return f"{ORIGIN}/{raw.lstrip('/')}"


def _story_url(story_id: object, title: object) -> str:
    identifier = int(story_id or 0)
    slug = slugify(title)
    if slug == "story":
        # Non-Latin titles have no ASCII characters. Use a unique, readable
        # fallback instead of sending every Sinhala/Tamil story to "/story".
        slug = f"story-{identifier}" if identifier > 0 else "story"
    return f"{ORIGIN}/stories/{identifier}/{slug}"


def _json_ld(payload: Any) -> str:
    import json
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def _page(
    *,
    title: str,
    description: str,
    canonical: str,
    body: str,
    image: str = "",
    structured: Any = None,
    language: str = "en",
    status_code: int = 200,
) -> Response:
    hreflang = "\n".join(
        f'    <link rel="alternate" hreflang="{code}" href="{escape(canonical)}" />'
        for code in ("en", "si", "ta", "x-default")
    )
    image_tags = ""
    if image:
        image_tags = (
            f'\n    <meta property="og:image" content="{escape(image)}" />'
            f'\n    <meta name="twitter:image" content="{escape(image)}" />'
            f'\n    <meta name="twitter:card" content="summary_large_image" />'
        )
    else:
        image_tags = '\n    <meta name="twitter:card" content="summary" />'
    schema = ""
    if structured is not None:
        schema = (
            '\n    <script type="application/ld+json">'
            + _json_ld(structured)
            + "</script>"
        )
    html = f"""<!DOCTYPE html>
<html lang="{escape(language)}">
<head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{escape(title)}</title>
    <meta name="description" content="{escape(description)}" />
    <meta name="robots" content="{'noindex,follow' if status_code == 404 else 'index,follow'}" />
    <link rel="canonical" href="{escape(canonical)}" />
{hreflang}
    <meta property="og:site_name" content="Wingsaga" />
    <meta property="og:title" content="{escape(title)}" />
    <meta property="og:description" content="{escape(description)}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{escape(canonical)}" />
    <meta name="twitter:title" content="{escape(title)}" />
    <meta name="twitter:description" content="{escape(description)}" />{image_tags}{schema}
</head>
<body>
<header><a href="{ORIGIN}/">Wingsaga</a> — read and write free stories</header>
<main>
{body}
</main>
<footer><a href="{ORIGIN}/about">About</a> · <a href="{ORIGIN}/privacy-policy">Privacy</a> · <a href="{ORIGIN}/terms">Terms</a></footer>
</body>
</html>"""
    return Response(content=html, status_code=status_code, media_type="text/html; charset=utf-8")


def _book_card(row: dict[str, Any]) -> str:
    title = str(row.get("title") or "Story")
    url = _story_url(row.get("id"), title)
    author = str(row.get("author") or "Wingsaga author")
    genre = canonical_genre(row.get("primary_genre") or row.get("genre") or "") or str(row.get("primary_genre") or row.get("genre") or "")
    description = str(row.get("description") or "")[:180]
    return (
        f'<article><h3><a href="{escape(url)}">{escape(title)}</a></h3>'
        f"<p>by {escape(author)}" + (f" · {escape(genre)}" if genre else "") + "</p>"
        + (f"<p>{escape(description)}</p>" if description else "")
        + "</article>"
    )


def _fetch_public_books(fetch_all: Callable, *, limit: int = 60, where: str = "", params: tuple = ()) -> list[dict[str, Any]]:
    sql = f"""
        SELECT b.id, b.title, b.author, b.description, b.cover_path,
               COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS primary_genre,
               COALESCE(b.language, 'en') AS language,
               COALESCE(b.view_count, 0) AS view_count,
               COALESCE(b.rating, 0) AS rating
        FROM books b
        WHERE {_public_clause()}
        {where}
        ORDER BY COALESCE(b.view_count, 0) DESC, COALESCE(b.rating, 0) DESC, b.id DESC
        LIMIT %s
    """
    try:
        rows = fetch_all(sql, tuple(params) + (limit,)) or []
    except Exception:
        rows = []
    return [row for row in rows if not is_junk_story(row)]


def register_seo_routes(app, *, fetch_all: Callable) -> None:
    @app.get("/sitemap.xml")
    def sitemap_xml():
        urls: list[tuple[str, str]] = []
        # List one canonical URL per legal page. The short aliases still work,
        # but must not duplicate the same page in the sitemap.
        skipped_aliases = {"privacy", "terms-of-service", "cookies"}
        for path, (title, _desc) in STATIC_PAGES.items():
            if path in skipped_aliases:
                continue
            urls.append((f"{ORIGIN}/{path}", ""))
        for genre in ("Romance", "Fantasy", "Thriller", "Mystery", "Sci-Fi", "Drama", "Horror", "LGBTQ+", "Young Adult", "Werewolves & Shifters"):
            urls.append((f"{ORIGIN}/genres/{quote(genre)}", ""))
        try:
            rows = fetch_all(
                f"""
                SELECT b.id, b.title,
                       COALESCE(MAX(c.created_at), '') AS lastmod
                FROM books b
                LEFT JOIN chapters c ON c.story_id=b.id
                WHERE {_public_clause()}
                GROUP BY b.id, b.title
                ORDER BY b.id DESC
                LIMIT 5000
                """,
                (),
            ) or []
        except Exception:
            rows = []
        for row in rows:
            if is_junk_story(row):
                continue
            lastmod = str(row.get("lastmod") or "").strip()[:10]
            urls.append((_story_url(row.get("id"), row.get("title")), lastmod))
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for loc, lastmod in urls:
            lines.append("  <url>")
            lines.append(f"    <loc>{escape(loc)}</loc>")
            if lastmod:
                lines.append(f"    <lastmod>{escape(lastmod)}</lastmod>")
            lines.append("  </url>")
        lines.append("</urlset>")
        return Response(content="\n".join(lines), media_type="application/xml; charset=utf-8")

    @app.get("/bot/{path:path}")
    def bot_page(path: str = ""):
        clean = "/" + str(path or "").strip("/")
        if clean == "/":
            title, description = STATIC_PAGES[""]
            books = _fetch_public_books(fetch_all, limit=40, where="AND LOWER(COALESCE(b.language, '')) IN ('english', 'en')")
            body = (
                f"<h1>{escape(title)}</h1><p>{escape(description)}</p>"
                + "<section><h2>Popular stories</h2>"
                + "".join(_book_card(book) for book in books)
                + "</section>"
            )
            structured = {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "Wingsaga",
                "url": ORIGIN,
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": f"{ORIGIN}/?q={{search_term_string}}",
                    "query-input": "required name=search_term_string",
                },
            }
            return _page(title=title, description=description, canonical=ORIGIN + "/", body=body, structured=structured)

        parts = [part for part in clean.split("/") if part]
        first = parts[0] if parts else ""

        if first == "stories" and len(parts) >= 2:
            match = re.match(r"(\d+)", parts[1])
            story_id = int(match.group(1)) if match else 0
            if story_id <= 0:
                return _not_found()
            try:
                rows = fetch_all(
                    f"""
                    SELECT b.id, b.title, b.author, b.description, b.cover_path,
                           COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS primary_genre,
                           COALESCE(b.secondary_genre, '') AS secondary_genre,
                           COALESCE(b.language, 'en') AS language,
                           b.user_id, COALESCE(b.is_completed, 0) AS is_completed,
                           COALESCE(b.rating, 0) AS rating, COALESCE(b.view_count, 0) AS view_count
                    FROM books b
                    WHERE b.id=%s AND {_public_clause()}
                    LIMIT 1
                    """,
                    (story_id,),
                ) or []
            except Exception:
                rows = []
            if not rows or is_junk_story(rows[0]):
                return _not_found()
            book = rows[0]
            title = str(book.get("title") or "Story")
            author = str(book.get("author") or "Wingsaga author")
            description = str(book.get("description") or f"Read {title} by {author} on Wingsaga.")[:300]
            genre = canonical_genre(book.get("primary_genre") or "") or str(book.get("primary_genre") or "")
            lang_raw = str(book.get("language") or "en").lower()
            lang_code = "si" if lang_raw in {"si", "sinhala", "sinhalese"} else ("ta" if lang_raw in {"ta", "tamil"} else "en")
            canonical = _story_url(book.get("id"), title)
            try:
                chapters = fetch_all(
                    "SELECT id, title, chapter_number FROM chapters WHERE story_id=%s "
                    "AND LOWER(TRIM(COALESCE(submission_status, 'published'))) IN "
                    "('published', 'submitted', 'ongoing', 'completed') "
                    "ORDER BY chapter_number ASC, id ASC LIMIT 100",
                    (story_id,),
                ) or []
            except Exception:
                chapters = []
            chapter_html = "".join(
                f'<li><a href="{ORIGIN}/stories/{story_id}/chapters/{int(ch.get("id") or 0)}">'
                f'Chapter {int(ch.get("chapter_number") or index + 1)}: {escape(str(ch.get("title") or ""))}</a></li>'
                for index, ch in enumerate(chapters)
            )
            cover = _abs_asset(book.get("cover_path"))
            body = (
                f"<article><h1>{escape(title)}</h1><p>by {escape(author)}"
                + (f" · {escape(genre)}" if genre else "")
                + f"</p><p>{escape(description)}</p>"
                + (f'<img src="{escape(cover)}" alt="{escape(title)} cover" />' if cover else "")
                + (f"<h2>Chapters</h2><ol>{chapter_html}</ol>" if chapter_html else "")
                + "</article>"
            )
            structured = {
                "@context": "https://schema.org",
                "@type": "Book",
                "name": title,
                "author": {"@type": "Person", "name": author},
                "description": description,
                "url": canonical,
                "bookFormat": "https://schema.org/EBook",
                "inLanguage": lang_code,
                "genre": genre,
                "image": cover,
                "aggregateRating": (
                    {"@type": "AggregateRating", "ratingValue": float(book.get("rating") or 0), "bestRating": 5}
                    if float(book.get("rating") or 0) > 0 else None
                ),
                "interactionStatistic": {
                    "@type": "InteractionCounter",
                    "interactionType": "https://schema.org/ReadAction",
                    "userInteractionCount": int(book.get("view_count") or 0),
                },
            }
            return _page(
                title=f"{title} by {author} | Wingsaga",
                description=description,
                canonical=canonical,
                body=body,
                image=cover,
                structured=structured,
                language=lang_code,
            )

        if first == "genres" and len(parts) >= 2:
            from urllib.parse import unquote
            genre_name = unquote(parts[1])
            display = canonical_genre(genre_name) or genre_name.title()
            variants = genre_variants(display) or [genre_name.lower()]
            marks = ",".join(["%s"] * len(variants))
            books = _fetch_public_books(
                fetch_all,
                limit=60,
                where=(
                    f"AND (LOWER(TRIM(COALESCE(NULLIF(b.primary_genre, ''), NULLIF(b.genre, ''), ''))) IN ({marks}) "
                    f"OR LOWER(TRIM(COALESCE(b.secondary_genre, ''))) IN ({marks}))"
                ),
                params=tuple(variants + variants),
            )
            canonical = f"{ORIGIN}/genres/{quote(display)}"
            body = (
                f"<h1>{escape(display)} stories</h1>"
                + (f"<p>{len(books)} free {escape(display)} stories on Wingsaga.</p>"
                   + "".join(_book_card(book) for book in books) if books else "<p>No stories in this genre yet.</p>")
            )
            return _page(title=f"{display} Stories | Wingsaga", description=f"Read free {display} stories on Wingsaga.", canonical=canonical, body=body)

        if first == "authors" and len(parts) >= 2:
            try:
                author_id = int(parts[1])
            except ValueError:
                return _not_found()
            try:
                users = fetch_all(
                    "SELECT id, display_name, username, bio, photo_url FROM app_users "
                    "WHERE id=%s AND COALESCE(is_deactivated, 0)=0 LIMIT 1",
                    (author_id,),
                ) or []
            except Exception:
                users = []
            if not users:
                return _not_found()
            user = users[0]
            name = str(user.get("display_name") or user.get("username") or "Author")
            bio = str(user.get("bio") or "")
            try:
                stories = fetch_all(
                    f"SELECT id, title, author, description, primary_genre, cover_path FROM books "
                    f"WHERE user_id=%s AND {_public_clause()} ORDER BY id DESC LIMIT 50",
                    (author_id,),
                ) or []
            except Exception:
                stories = []
            stories = [row for row in stories if not is_junk_story(row)]
            canonical = f"{ORIGIN}/authors/{author_id}"
            body = f"<h1>{escape(name)}</h1>" + (f"<p>{escape(bio)}</p>" if bio else "") + "".join(_book_card(s) for s in stories)
            structured = {
                "@context": "https://schema.org",
                "@type": "ProfilePage",
                "mainEntity": {"@type": "Person", "name": name, "url": canonical, "description": bio},
            }
            return _page(title=f"{name} | Wingsaga Author", description=bio or f"Read stories by {name} on Wingsaga.", canonical=canonical, body=body, structured=structured)

        key = "/".join(parts)
        if key in STATIC_PAGES:
            title, description = STATIC_PAGES[key]
            canonical_key = {
                "privacy": "privacy-policy",
                "terms-of-service": "terms",
                "cookies": "cookie-policy",
            }.get(key, key)
            canonical = f"{ORIGIN}/{canonical_key}"
            body = f"<h1>{escape(title.split(' | ')[0])}</h1><p>{escape(description)}</p>"
            return _page(title=title, description=description, canonical=canonical, body=body)

        return _not_found()

    def _not_found() -> Response:
        return _page(
            title="Page not found | Wingsaga",
            description="The page you requested does not exist.",
            canonical=f"{ORIGIN}/404",
            body="<h1>Page not found</h1><p>The page you requested does not exist. <a href='https://wingsaga.com/'>Go to the homepage</a>.</p>",
            status_code=404,
        )
