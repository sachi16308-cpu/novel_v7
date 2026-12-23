"""Story report routes: user report + admin list.

- POST /api/books/{book_id}/report  (auth) — one report per user per book
- GET  /api/admin/reports            (admin) — aggregated by book

After 3 unique reporters, flagged_for_admin becomes true.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, HTTPException
from pydantic import BaseModel


DEFAULT_AUTO_DISABLE_REPORT_THRESHOLD = 20


class StoryReportCreateRequest(BaseModel):
    reason: str = ""


def auto_disable_report_threshold() -> int:
    """Number of reports after which a reported account is disabled."""
    try:
        threshold = int(os.getenv("AUTO_DISABLE_REPORT_THRESHOLD", str(DEFAULT_AUTO_DISABLE_REPORT_THRESHOLD)))
    except (TypeError, ValueError):
        threshold = DEFAULT_AUTO_DISABLE_REPORT_THRESHOLD
    return threshold if threshold > 0 else 0


def count_reports_against_user(fetch_all, user_id: int) -> int:
    """Count distinct reports against an account or the stories it owns."""
    total = 0
    try:
        rows = fetch_all(
            """
            SELECT COUNT(*) AS c
            FROM story_reports r
            JOIN books b ON b.id = r.book_id
            WHERE b.user_id=%s
            """,
            (user_id,),
        )
        if rows:
            total += int(rows[0].get("c") or 0)
    except Exception:
        pass
    try:
        rows = fetch_all(
            """
            SELECT COUNT(*) AS c
            FROM user_moderation_actions
            WHERE target_user_id=%s AND action='report'
            """,
            (user_id,),
        )
        if rows:
            total += int(rows[0].get("c") or 0)
    except Exception:
        pass
    return total


def maybe_auto_disable_reported_user(user_id: int, *, fetch_all, execute_write, LOGGER) -> bool:
    """Disable (ban) an account once reports against it reach the env threshold.

    A disabled account can only be re-enabled by an admin through the unban
    endpoint. Already-banned accounts are left untouched.
    """
    threshold = auto_disable_report_threshold()
    if not user_id or threshold <= 0:
        return False
    try:
        rows = fetch_all(
            "SELECT COALESCE(is_banned,0) AS is_banned FROM app_users WHERE id=%s LIMIT 1",
            (user_id,),
        )
        if not rows or int(rows[0].get("is_banned") or 0) == 1:
            return False
    except Exception as exc:
        LOGGER.warning("auto-disable check failed for user %s: %s", user_id, exc)
        return False

    total = count_reports_against_user(fetch_all, user_id)
    if total < threshold:
        return False

    try:
        execute_write("UPDATE app_users SET is_banned=1 WHERE id=%s", (user_id,))
    except Exception as exc:
        LOGGER.warning("auto-disable ban failed for user %s: %s", user_id, exc)
        return False
    try:
        execute_write(
            "UPDATE app_users SET token_version=COALESCE(token_version,0)+1 WHERE id=%s",
            (user_id,),
        )
    except Exception:
        pass
    LOGGER.info("User %s auto-disabled after %s reports (threshold %s)", user_id, total, threshold)
    return True


def register_story_report_routes(
    app,
    *,
    require_user,
    require_admin,
    fetch_all,
    execute_write,
    bump_content_version,
    LOGGER,
    USE_SQLITE: bool,
):
    def _ensure_story_reports_table() -> None:
        try:
            if USE_SQLITE:
                execute_write(
                    """
                    CREATE TABLE IF NOT EXISTS story_reports (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        book_id INTEGER NOT NULL,
                        user_id INTEGER NOT NULL,
                        reason TEXT NOT NULL DEFAULT '',
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(book_id, user_id)
                    )
                    """,
                    (),
                )
            else:
                execute_write(
                    """
                    CREATE TABLE IF NOT EXISTS story_reports (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        book_id INT NOT NULL,
                        user_id INT NOT NULL,
                        reason TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY uq_story_report (book_id, user_id),
                        INDEX (book_id),
                        INDEX (user_id)
                    )
                    """,
                    (),
                )
        except Exception as exc:
            LOGGER.warning("story_reports ensure failed: %s", exc)

    @app.post("/api/books/{book_id}/report")
    def report_book(
        book_id: int,
        payload: StoryReportCreateRequest | None = None,
        user: dict[str, Any] = Depends(require_user),
    ):
        """Record a unique user report. Returns flagged_for_admin when count >= 3."""
        _ensure_story_reports_table()
        books = fetch_all("SELECT id, user_id FROM books WHERE id=%s LIMIT 1", (book_id,))
        if not books:
            raise HTTPException(status_code=404, detail="Book not found")
        owner_id = int(books[0].get("user_id") or 0) if isinstance(books[0], dict) else 0
        if owner_id and owner_id == int(user["user_id"]):
            return {"ok": False, "self": True, "detail": "You cannot report your own story"}

        reason = ""
        if payload is not None:
            reason = (payload.reason or "").strip()[:500]

        existing = fetch_all(
            "SELECT id FROM story_reports WHERE book_id=%s AND user_id=%s LIMIT 1",
            (book_id, user["user_id"]),
        )
        if not existing:
            try:
                if USE_SQLITE:
                    execute_write(
                        """
                        INSERT OR IGNORE INTO story_reports (book_id, user_id, reason)
                        VALUES (%s, %s, %s)
                        """,
                        (book_id, user["user_id"], reason),
                    )
                else:
                    execute_write(
                        """
                        INSERT IGNORE INTO story_reports (book_id, user_id, reason)
                        VALUES (%s, %s, %s)
                        """,
                        (book_id, user["user_id"], reason),
                    )
            except Exception as exc:
                LOGGER.warning("story_report insert failed: %s", exc)
                # Fallback without IGNORE
                try:
                    execute_write(
                        """
                        INSERT INTO story_reports (book_id, user_id, reason)
                        VALUES (%s, %s, %s)
                        """,
                        (book_id, user["user_id"], reason),
                    )
                except Exception:
                    pass  # likely unique conflict — treat as already reported

        count_rows = fetch_all(
            "SELECT COUNT(*) AS c FROM story_reports WHERE book_id=%s",
            (book_id,),
        )
        count = int(count_rows[0]["c"]) if count_rows else 0
        flagged = count >= 3
        unpublished = False
        # Auto-unpublish / hide after 3 unique reports
        if flagged:
            try:
                execute_write(
                    """
                    UPDATE books
                    SET status_text = 'Unpublished'
                    WHERE id = %s
                      AND LOWER(COALESCE(status_text, '')) NOT IN ('unpublished', 'private', 'draft')
                    """,
                    (book_id,),
                )
                unpublished = True
                LOGGER.info("Book %s auto-unpublished after %s reports", book_id, count)
            except Exception as up_exc:
                LOGGER.warning("auto-unpublish failed for book %s: %s", book_id, up_exc)
        auto_disabled = False
        if owner_id:
            auto_disabled = maybe_auto_disable_reported_user(
                owner_id,
                fetch_all=fetch_all,
                execute_write=execute_write,
                LOGGER=LOGGER,
            )
        try:
            bump_content_version()
        except Exception:
            pass
        return {
            "ok": True,
            "report_count": count,
            "flagged_for_admin": flagged,
            "auto_unpublished": unpublished,
            "auto_disabled": auto_disabled,
            "already_reported": bool(existing),
        }

    @app.get("/api/admin/reports")
    def admin_list_story_reports(_: dict[str, Any] = Depends(require_admin)):
        """Aggregated reports per book for Admin → Reports."""
        _ensure_story_reports_table()
        rows = fetch_all(
            """
            SELECT r.book_id,
                   COUNT(*) AS report_count,
                   MAX(r.created_at) AS last_report_at,
                   b.title,
                   b.author,
                   b.status_text,
                   b.cover_path
            FROM story_reports r
            LEFT JOIN books b ON b.id = r.book_id
            GROUP BY r.book_id
            ORDER BY report_count DESC, last_report_at DESC
            LIMIT 200
            """
        )
        items = []
        for row in rows:
            items.append(
                {
                    "book_id": row.get("book_id"),
                    "report_count": int(row.get("report_count") or 0),
                    "last_report_at": str(row.get("last_report_at") or ""),
                    "title": row.get("title") or "",
                    "author": row.get("author") or "",
                    "status_text": row.get("status_text") or "",
                    "cover_path": row.get("cover_path") or "",
                    "flagged_for_admin": int(row.get("report_count") or 0) >= 3,
                }
            )
        return {"items": items}


    @app.post("/api/admin/books/{book_id}/republish")
    def admin_republish_story(book_id: int, _: dict[str, Any] = Depends(require_admin)):
        """Admin override: re-activate a story after report review."""
        books = fetch_all("SELECT id, status_text FROM books WHERE id=%s LIMIT 1", (book_id,))
        if not books:
            raise HTTPException(status_code=404, detail="Book not found")
        execute_write(
            "UPDATE books SET status_text=%s, section_name=%s WHERE id=%s",
            ("Published", "recently_updated", book_id),
        )
        try:
            bump_content_version()
        except Exception:
            pass
        return {"ok": True, "book_id": book_id, "status_text": "Published"}
