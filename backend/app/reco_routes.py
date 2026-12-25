"""HTTP routes for the recommendation system.

The ranking engine (``services.reco_engine``), the behaviour store
(``services.recommendation_store``) and the anonymous visitor service
(``services.visitor``) are wired here. The website home page and the Flutter
app call these endpoints:

* ``GET  /api/home/feed``                ranked home shelves (hero + sections)
* ``GET  /api/recommendations/sections``  legacy shelf endpoint used by the app
* ``POST /api/recommendations/event``     impression / click / read events
* ``POST /api/reading-events``            signed-in reading signals
* ``GET/PUT /api/visitor/preferences``    consent, country and language
* ``POST /api/visitor/init``              create the signed visitor cookie
* ``POST /api/visitor/search``            guest search signals
* ``POST /api/visitor/events``            guest reading signals
* ``POST /api/visitor/merge``             copy guest signals after sign-in
* ``POST /api/me/preference-signals``     explicit genre/tag choices

Every route degrades gracefully: failures log and return an empty payload so
the home page keeps rendering with its existing fallback data.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Body, Depends, HTTPException, Query, Request, Response

from .core.config import get_settings
from .services import click_model, geoip, model_recs, regional_config, reco_service
from .services import recommendation_store as reco_store
from .services import visitor as visitor_store
from .services.reco_engine import LANGUAGE_LABELS, RecommendationEngine

DEFAULT_CACHE_SECONDS = 900


def register_recommendation_routes(main_mod) -> None:
    app = main_mod.app
    fetch_all = main_mod.fetch_all
    execute_write = main_mod.execute_write
    logger = main_mod.LOGGER
    optional_user = main_mod.optional_user
    require_user = main_mod.require_user
    require_admin = main_mod.require_admin
    visitor_secret = str(getattr(main_mod, "JWT_SECRET", "") or "dev-visitor-secret")

    def _use_sqlite() -> bool:
        try:
            return bool(main_mod._live_use_sqlite())
        except Exception:
            return False

    def _cache_seconds() -> int:
        try:
            return max(0, int(os.getenv("RECOMMENDATION_CACHE_SECONDS", DEFAULT_CACHE_SECONDS)))
        except (TypeError, ValueError):
            return DEFAULT_CACHE_SECONDS

    def _engine() -> RecommendationEngine:
        return RecommendationEngine(
            fetch_all=fetch_all,
            execute_write=execute_write,
            use_sqlite=_use_sqlite(),
            logger=logger,
            settings=get_settings(),
        )

    # ------------------------------------------------------------------ helpers
    def _profile(visitor_id: str) -> dict[str, Any] | None:
        if not visitor_id:
            return None
        try:
            return visitor_store.get_profile(
                visitor_id, fetch_all, execute_write, _use_sqlite(), logger
            )
        except Exception as exc:
            logger.debug("visitor profile unavailable: %s", exc)
            return None

    def _touch_visitor(
        request: Request, response: Response
    ) -> tuple[str, dict[str, Any] | None]:
        """Return the signed visitor id, creating the cookie/profile once."""
        visitor_id = visitor_store.visitor_from_request(request, visitor_secret)
        profile = _profile(visitor_id) if visitor_id else None
        if visitor_id and profile:
            return visitor_id, profile
        if not visitor_id:
            visitor_id = visitor_store.new_visitor_id()
            visitor_store.set_visitor_cookie(response, visitor_id, visitor_secret, request)
        try:
            country_name, country_code, _source = geoip.resolve_country(request)
            profile = visitor_store.upsert_profile(
                visitor_id,
                fetch_all=fetch_all,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
                country_code=country_code,
                country_name=country_name,
            )
        except Exception as exc:
            logger.debug("visitor init skipped: %s", exc)
            profile = _profile(visitor_id)
        return visitor_id, profile

    def _country(
        request: Request, profile: dict[str, Any] | None
    ) -> tuple[str, str]:
        preferred = str((profile or {}).get("country_code") or "")
        name, code = geoip.normalize_country(preferred)
        if code:
            return code, name or str((profile or {}).get("country_name") or "")
        try:
            name, code, _source = geoip.resolve_country(request)
        except Exception:
            return "", ""
        return code, name

    def _language(profile: dict[str, Any] | None) -> str:
        return regional_config.normalize_language(str((profile or {}).get("language") or ""))

    def _consent(profile: dict[str, Any] | None) -> dict[str, bool]:
        return {
            "personalization": int((profile or {}).get("consent_personalization") or 0) == 1,
            "analytics": int((profile or {}).get("consent_analytics") or 0) == 1,
        }

    def _preferences_payload(profile: dict[str, Any] | None) -> dict[str, Any]:
        initialized = bool(profile)
        try:
            config = regional_config.load_config(
                fetch_all, execute_write, _use_sqlite(), logger
            )
            countries = config.get("countries") or {}
        except Exception:
            countries = regional_config.DEFAULT_COUNTRIES
        country_options = sorted(
            (
                {"code": code, "name": str(data.get("name") or code)}
                for code, data in countries.items()
                if isinstance(data, dict) and data.get("enabled", True)
            ),
            key=lambda item: item["name"],
        )
        language_options = sorted(
            language for language in LANGUAGE_LABELS if language != "other"
        )
        return {
            "initialized": initialized,
            "visitor_id": (profile or {}).get("visitor_id", ""),
            "country_code": (profile or {}).get("country_code", ""),
            "country_name": (profile or {}).get("country_name", ""),
            "language": (profile or {}).get("language", ""),
            "consent": _consent(profile),
            "country_options": country_options,
            "language_options": language_options,
        }

    def _cached(key: str, compute, should_cache=None) -> dict[str, Any]:
        try:
            cached = reco_store.cache_get(key, fetch_all, logger)
        except Exception:
            cached = None
        if cached is not None:
            return cached
        payload = compute()
        cacheable = True
        if should_cache is not None:
            try:
                cacheable = bool(should_cache(payload))
            except Exception:
                cacheable = True
        if cacheable:
            try:
                reco_store.cache_set(key, payload, execute_write, logger, _cache_seconds())
            except Exception as exc:
                logger.debug("recommendation cache write skipped: %s", exc)
        return payload

    def _feed_context(
        request: Request,
        response: Response,
        supplied_session_id: str | None,
        supplied_generation_id: str | None,
    ) -> tuple[str, str, str]:
        pattern = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
        session_id = str(supplied_session_id or "").strip()
        if not pattern.fullmatch(session_id):
            session_id = str(request.cookies.get("ws_reco_session") or "").strip()
        if not pattern.fullmatch(session_id):
            session_id = visitor_store.new_visitor_id()
        cookie_session = str(request.cookies.get("ws_reco_session") or "")
        if cookie_session != session_id:
            scheme = (
                request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
                or request.url.scheme
            )
            response.set_cookie(
                "ws_reco_session",
                session_id,
                max_age=24 * 60 * 60,
                httponly=True,
                secure=(scheme == "https"),
                samesite="lax",
                path="/",
            )

        generation_id = str(supplied_generation_id or "").strip()
        if generation_id != "initial" and not pattern.fullmatch(generation_id):
            generation_id = "initial"
        request_id = secrets.token_hex(16)
        return session_id, generation_id, request_id

    def _exposure_windows() -> tuple[int, int]:
        def configured(name: str, default: int, minimum: int, maximum: int) -> int:
            try:
                return min(maximum, max(minimum, int(os.getenv(name, str(default)))))
            except (TypeError, ValueError):
                return default

        return (
            configured("RECOMMENDATION_EXPOSURE_WINDOW_HOURS", 24, 1, 168),
            configured("RECOMMENDATION_EXPOSURE_RETENTION_DAYS", 7, 1, 30),
        )

    def _exposure_history(
        uid: int,
        visitor_id: str,
        profile: dict[str, Any] | None,
        retention_days: int,
    ) -> list[dict[str, Any]]:
        if not uid and not _consent(profile)["personalization"]:
            return []
        return visitor_store.recent_recommendation_exposures(
            user_id=uid,
            visitor_id=visitor_id if not uid else "",
            fetch_all=fetch_all,
            execute_write=execute_write,
            use_sqlite=_use_sqlite(),
            logger=logger,
            retention_days=retention_days,
        )

    def _record_feed_exposures(
        payload: dict[str, Any],
        *,
        uid: int,
        visitor_id: str,
        profile: dict[str, Any] | None,
        session_id: str,
        request_id: str,
        generation_id: str,
        retention_days: int,
    ) -> None:
        if not uid and not _consent(profile)["personalization"]:
            return
        rows: list[dict[str, Any]] = []
        for item in payload.get("hero") or []:
            if isinstance(item, dict):
                rows.append({
                    "id": item.get("id"),
                    "language": item.get("language"),
                    "section_key": "hero",
                })
        for section in payload.get("sections") or []:
            if not isinstance(section, dict):
                continue
            section_key = str(section.get("key") or "section")[:64]
            books = section.get("books")
            if not isinstance(books, list):
                books = section.get("items")
            for item in books or []:
                if isinstance(item, dict):
                    rows.append({
                        "id": item.get("id"),
                        "language": item.get("language"),
                        "section_key": section_key,
                    })
        if isinstance(payload.get("items"), list):
            section_key = str(payload.get("section") or "personalized")[:64]
            for item in payload["items"]:
                if isinstance(item, dict):
                    rows.append({
                        "id": item.get("id"),
                        "language": item.get("language"),
                        "section_key": section_key,
                    })
        visitor_store.record_recommendation_exposures(
            visitor_id=visitor_id if not uid else "",
            user_id=uid,
            feed_session_id=session_id,
            request_id=request_id,
            generation_id=generation_id,
            exposures=rows,
            execute_write=execute_write,
            use_sqlite=_use_sqlite(),
            logger=logger,
            retention_days=retention_days,
        )

    def _feed_cache_subject(uid: int, visitor_id: str) -> str:
        identity = f"u:{int(uid)}" if uid else f"v:{visitor_id}"
        return hashlib.sha256(
            f"{visitor_secret}:{identity}".encode("utf-8")
        ).hexdigest()[:24]

    def _decorate_feed(
        payload: dict[str, Any],
        *,
        request_id: str,
        generation_id: str,
        profile_version: str,
    ) -> dict[str, Any]:
        result = dict(payload)
        result.update({
            "feed_request_id": request_id,
            "generation_id": generation_id,
            "profile_version": profile_version,
        })
        return result

    def _model_version() -> str:
        """Version of the published nightly LightFM output for cache keys."""
        try:
            summary = model_recs.model_summary(fetch_all)
        except Exception as exc:
            logger.debug("recommendation model version unavailable: %s", exc)
            return "0"
        return str(summary.get("trained_at") or "0")

    def _click_model_version(uid: int) -> str:
        """Include the published click model in signed-in feed cache keys.

        Without it a feed rendered just before a model is published would keep
        serving the pre-model order for the whole cache TTL.
        """
        if not uid:
            return "0"
        try:
            return click_model.version(
                click_model.load_model(
                    fetch_all, execute_write, _use_sqlite(), logger
                )
            )
        except Exception as exc:
            logger.debug("click model version unavailable: %s", exc)
            return "0"

    def _signal_version(uid: int, visitor_id: str) -> str:
        """Fingerprint of the reader's latest behaviour.

        Including it in the cache key means every shelf is rebuilt after a
        search, a read, a library save, a like or a preference change instead
        of serving the feed cached before that signal (direct writes such as
        the library and like endpoints do not go through the recommendation
        store).
        """
        parts: list[str] = []

        def count(row: dict[str, Any], name: str) -> str:
            try:
                return str(int(row.get(name) or 0))
            except (TypeError, ValueError, AttributeError):
                return "0"

        if uid:
            # "reads" is a reserved word on MySQL 8, so the alias must stay
            # usable on every backend database.
            try:
                rows = fetch_all(
                    """
                    SELECT
                        (SELECT COALESCE(MAX(id), 0) FROM user_search_history WHERE user_id=%s) AS searches,
                        (SELECT COALESCE(MAX(id), 0) FROM user_reading_events WHERE user_id=%s) AS read_events,
                        (SELECT COALESCE(MAX(id), 0) FROM library_entries WHERE user_id=%s) AS library,
                        (SELECT COALESCE(MAX(id), 0) FROM book_likes WHERE user_id=%s) AS likes,
                        (SELECT COALESCE(MAX(id), 0) FROM book_reviews WHERE user_id=%s) AS reviews,
                        (SELECT COALESCE(MAX(id), 0) FROM chapter_comments WHERE user_id=%s) AS comments,
                        (SELECT COALESCE(MAX(id), 0) FROM recommendation_events WHERE user_id=%s) AS reco_events,
                        (SELECT COALESCE(MAX(searched_at), '') FROM user_search_history WHERE user_id=%s) AS latest_search
                    """,
                    (int(uid), int(uid), int(uid), int(uid), int(uid), int(uid), int(uid), int(uid)),
                )
            except Exception as exc:
                logger.debug("signal version unavailable: %s", exc)
                rows = []
            if rows:
                for name in ("searches", "read_events", "library", "likes", "reviews", "comments", "reco_events"):
                    parts.append(count(rows[0], name))
                parts.append(str(rows[0].get("latest_search") or ""))
            # Account preferences always belong in the fingerprint, even when a
            # behaviour table is unavailable, so changing the feed language
            # rebuilds the shelves immediately instead of waiting for the TTL.
            try:
                preference_rows = fetch_all(
                    "SELECT prefs_json FROM user_preferences WHERE user_id=%s LIMIT 1",
                    (int(uid),),
                )
                raw_preferences = (
                    preference_rows[0].get("prefs_json") if preference_rows else ""
                ) or ""
                parts.append(
                    hashlib.sha256(str(raw_preferences).encode("utf-8")).hexdigest()
                )
            except Exception as exc:
                logger.debug("account preference version unavailable: %s", exc)
            # Following or unfollowing a hashtag changes the taste profile.
            try:
                rows = fetch_all(
                    "SELECT COUNT(*) AS total FROM tag_follows WHERE user_id=%s",
                    (int(uid),),
                )
                if rows:
                    parts.append(count(rows[0], "total"))
            except Exception as exc:
                logger.debug("hashtag follow version unavailable: %s", exc)
            return ".".join(parts) or "0"

        if not visitor_id:
            return "0"
        try:
            rows = fetch_all(
                """
                SELECT
                    (SELECT COALESCE(MAX(id), 0) FROM visitor_search_events WHERE visitor_id=%s) AS searches,
                    (SELECT COALESCE(MAX(id), 0) FROM visitor_reading_events WHERE visitor_id=%s) AS read_events,
                    (SELECT COALESCE(MAX(id), 0) FROM recommendation_events WHERE visitor_id=%s) AS reco_events,
                    (SELECT COALESCE(MAX(searched_at), '') FROM visitor_search_events WHERE visitor_id=%s) AS latest_search,
                    (SELECT COUNT(*) FROM visitor_profiles WHERE visitor_id=%s) AS profile
                """,
                (visitor_id, visitor_id, visitor_id, visitor_id, visitor_id),
            )
        except Exception as exc:
            logger.debug("signal version unavailable: %s", exc)
            return "0"
        if not rows:
            return "0"
        for name in ("searches", "read_events", "reco_events", "profile"):
            parts.append(count(rows[0], name))
        parts.append(str(rows[0].get("latest_search") or ""))
        return ".".join(parts) or "0"

    def _duration_weight(event_type: str, seconds: float) -> float:
        try:
            base = float(reco_store.EVENT_WEIGHTS.get(event_type, 1.0))
        except Exception:
            base = 1.0
        bonus = 1.0 + min(2.0, max(0.0, float(seconds or 0)) / 120.0)
        return base * bonus

    # -------------------------------------------------------------- home feed
    @app.get("/api/home/feed")
    @app.get("/api/recommendations/home")
    def home_feed(
        request: Request,
        response: Response,
        generation_id: str | None = Query(default=None, max_length=64),
        feed_session_id: str | None = Query(default=None, max_length=64),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        session_id, generation, request_id = _feed_context(
            request, response, feed_session_id, generation_id
        )
        exposure_window_hours, exposure_retention_days = _exposure_windows()
        exposure_history = _exposure_history(
            uid, visitor_id, profile, exposure_retention_days
        )
        country_code, country_name = _country(request, profile)
        language = _language(profile)
        if uid:
            # Refresh the model aggregates in the background (at most hourly).
            # The response never waits for the rebuild.
            try:
                model_recs.maybe_refresh_async(
                    fetch_all, execute_write, _use_sqlite(), logger
                )
            except Exception as exc:
                logger.debug("recommendation model refresh skipped: %s", exc)
            # Same pattern for the learned click model that ranks the shelves
            # for signed-in readers.
            try:
                click_model.maybe_train_async(
                    fetch_all, execute_write, _use_sqlite(), logger
                )
            except Exception as exc:
                logger.debug("click model training skipped: %s", exc)
        profile_version = hashlib.sha256(
            f"{_signal_version(uid, visitor_id)}:{language}".encode("utf-8")
        ).hexdigest()[:16]
        model_version = _model_version()
        click_version = _click_model_version(uid)
        session_version = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
        key = (
            f"reco:{_feed_cache_subject(uid, visitor_id)}:home-v7:"
            f"{country_code}:{language}:{bool(user)}:{profile_version}:"
            f"{click_version}:{model_version}:{session_version}:{generation}"
        )

        def compute() -> dict[str, Any]:
            try:
                return _engine().build_home_feed(
                    uid=uid,
                    visitor_id=visitor_id,
                    country_code=country_code,
                    country_name=country_name,
                    language_preference=language,
                    exposure_history=exposure_history,
                    feed_session_id=session_id,
                    exposure_window_hours=exposure_window_hours,
                )
            except Exception as exc:
                logger.exception("home feed ranking failed: %s", exc)
                return {
                    "hero": [],
                    "sections": [],
                    "ranked_ids": [],
                    "personalized": False,
                    "error": True,
                    "country": country_name,
                    "country_code": country_code,
                }

        # Never cache an empty or errored feed: a transient failure must not
        # hide recommendations for the whole cache TTL.
        result = _cached(
            key,
            compute,
            should_cache=lambda payload: bool(
                (payload or {}).get("sections") or (payload or {}).get("hero")
            ) and not (payload or {}).get("error"),
        )
        _record_feed_exposures(
            result,
            uid=uid,
            visitor_id=visitor_id,
            profile=profile,
            session_id=session_id,
            request_id=request_id,
            generation_id=generation,
            retention_days=exposure_retention_days,
        )
        return _decorate_feed(
            result,
            request_id=request_id,
            generation_id=generation,
            profile_version=profile_version,
        )

    @app.get("/api/me/home/recommendations")
    def account_home_recommendations(
        request: Request,
        response: Response,
        generation_id: str | None = Query(default=None, max_length=64),
        feed_session_id: str | None = Query(default=None, max_length=64),
        user: dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["user_id"])
        visitor_id, profile = _touch_visitor(request, response)
        session_id, generation, request_id = _feed_context(
            request, response, feed_session_id, generation_id
        )
        exposure_window_hours, exposure_retention_days = _exposure_windows()
        exposure_history = _exposure_history(
            uid, visitor_id, profile, exposure_retention_days
        )
        language = _language(profile)
        profile_version = hashlib.sha256(
            f"{_signal_version(uid, '')}:{language}".encode("utf-8")
        ).hexdigest()[:16]
        key = (
            f"reco:{_feed_cache_subject(uid, '')}:global-home-v7:{language}:"
            f"{profile_version}:{_click_model_version(uid)}:{_model_version()}:"
            f"{hashlib.sha256(session_id.encode('utf-8')).hexdigest()[:16]}:{generation}"
        )

        def compute() -> dict[str, Any]:
            try:
                # Account recommendations share one global story pool. Country
                # location is deliberately not passed to the ranker.
                return _engine().build_sections(
                    uid=uid,
                    visitor_id="",
                    country_code="",
                    country_name="",
                    language_preference=language,
                    limit=30,
                    exposure_history=exposure_history,
                    feed_session_id=session_id,
                    exposure_window_hours=exposure_window_hours,
                )
            except Exception as exc:
                logger.exception("account home recommendations failed: %s", exc)
                return {
                    "sections": [],
                    "ranked_ids": [],
                    "country": "",
                    "country_code": "",
                    "personalized": False,
                }

        result = _cached(key, compute)
        _record_feed_exposures(
            result,
            uid=uid,
            visitor_id="",
            profile=profile,
            session_id=session_id,
            request_id=request_id,
            generation_id=generation,
            retention_days=exposure_retention_days,
        )
        return _decorate_feed(
            result,
            request_id=request_id,
            generation_id=generation,
            profile_version=profile_version,
        )

    @app.get("/api/recommendations/sections")
    def recommendation_sections(
        request: Request,
        response: Response,
        limit: int = Query(default=15, ge=1, le=60),
        book_id: int | None = Query(default=None, ge=1),
        generation_id: str | None = Query(default=None, max_length=64),
        feed_session_id: str | None = Query(default=None, max_length=64),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        session_id, generation, request_id = _feed_context(
            request, response, feed_session_id, generation_id
        )
        exposure_window_hours, exposure_retention_days = _exposure_windows()
        exposure_history = _exposure_history(
            uid, visitor_id, profile, exposure_retention_days
        )
        country_code, country_name = _country(request, profile)
        language = _language(profile)
        profile_version = hashlib.sha256(
            f"{_signal_version(uid, visitor_id)}:{language}".encode("utf-8")
        ).hexdigest()[:16]
        key = (
            f"reco:{_feed_cache_subject(uid, visitor_id)}:sections-v5:"
            f"{country_code}:{language}:{limit}:{book_id or 0}:{profile_version}:"
            f"{hashlib.sha256(session_id.encode('utf-8')).hexdigest()[:16]}:{generation}"
        )

        def compute() -> dict[str, Any]:
            try:
                return _engine().build_sections(
                    uid=uid,
                    visitor_id=visitor_id,
                    country_code=country_code,
                    country_name=country_name,
                    language_preference=language,
                    limit=limit,
                    book_id=book_id,
                    exposure_history=exposure_history,
                    feed_session_id=session_id,
                    exposure_window_hours=exposure_window_hours,
                )
            except Exception as exc:
                logger.exception("recommendation sections failed: %s", exc)
                return {
                    "sections": [],
                    "ranked_ids": [],
                    "country": country_name,
                    "country_code": country_code,
                    "personalized": False,
                }

        result = _cached(key, compute)
        _record_feed_exposures(
            result,
            uid=uid,
            visitor_id=visitor_id,
            profile=profile,
            session_id=session_id,
            request_id=request_id,
            generation_id=generation,
            retention_days=exposure_retention_days,
        )
        return _decorate_feed(
            result,
            request_id=request_id,
            generation_id=generation,
            profile_version=profile_version,
        )

    @app.get("/api/recommendations/personalized")
    def personalized_recommendations(
        request: Request,
        response: Response,
        limit: int = Query(default=15, ge=1, le=60),
        generation_id: str | None = Query(default=None, max_length=64),
        feed_session_id: str | None = Query(default=None, max_length=64),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        """Flat personalized list with a clear personalization flag and reason.

        Ordered: ``for_you`` when the reader has signals, otherwise the
        country/language/gobal-popular shelf. Callers that need the full page
        should use ``GET /api/recommendations/home``.
        """
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        session_id, generation, request_id = _feed_context(
            request, response, feed_session_id, generation_id
        )
        exposure_window_hours, exposure_retention_days = _exposure_windows()
        exposure_history = _exposure_history(
            uid, visitor_id, profile, exposure_retention_days
        )
        country_code, country_name = _country(request, profile)
        language = _language(profile)
        profile_version = hashlib.sha256(
            f"{_signal_version(uid, visitor_id)}:{language}".encode("utf-8")
        ).hexdigest()[:16]
        key = (
            f"reco:{_feed_cache_subject(uid, visitor_id)}:personalized-v3:"
            f"{country_code}:{language}:{limit}:{profile_version}:"
            f"{hashlib.sha256(session_id.encode('utf-8')).hexdigest()[:16]}:{generation}"
        )

        def compute() -> dict[str, Any]:
            empty = {
                "items": [],
                "section": "",
                "title": "",
                "reason": "",
                "personalized": False,
                "fallback": True,
                "country": country_name,
                "country_code": country_code,
            }
            try:
                payload = _engine().build_sections(
                    uid=uid,
                    visitor_id=visitor_id,
                    country_code=country_code,
                    country_name=country_name,
                    language_preference=language,
                    limit=limit,
                    exposure_history=exposure_history,
                    feed_session_id=session_id,
                    exposure_window_hours=exposure_window_hours,
                )
            except Exception as exc:
                logger.exception("personalized recommendations failed: %s", exc)
                return empty
            sections = payload.get("sections") or []
            preferred_keys = (
                "for_you",
                "readers_like_you",
                "trending_country",
                "trending_global",
                "global_popular_english",
                "discover",
            )
            chosen = None
            for wanted in preferred_keys:
                chosen = next(
                    (section for section in sections if section.get("key") == wanted),
                    None,
                )
                if chosen:
                    break
            if not chosen:
                return empty
            items = list(chosen.get("items") or [])[:limit]
            # ``for_you`` is also emitted for cold-start visitors (ranked by
            # country/language), so only claim personalization when the reader
            # actually has behaviour signals feeding the ranking.
            personalized = bool(payload.get("personalized")) and str(
                chosen.get("key") or ""
            ) in {"for_you", "because_you_read"}
            return {
                "items": items,
                "section": str(chosen.get("key") or ""),
                "title": str(chosen.get("title") or ""),
                "reason": str(chosen.get("subtitle") or ""),
                "source": str(chosen.get("source") or ""),
                "personalized": personalized,
                "fallback": not personalized,
                "country": country_name,
                "country_code": country_code,
            }

        result = _cached(key, compute)
        _record_feed_exposures(
            result,
            uid=uid,
            visitor_id=visitor_id,
            profile=profile,
            session_id=session_id,
            request_id=request_id,
            generation_id=generation,
            retention_days=exposure_retention_days,
        )
        return _decorate_feed(
            result,
            request_id=request_id,
            generation_id=generation,
            profile_version=profile_version,
        )

    @app.get("/api/recommendations/trending")
    def trending_recommendations(
        request: Request,
        response: Response,
        limit: int = Query(default=15, ge=1, le=60),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        """Recent-engagement velocity shelf, country-first then global."""
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        country_code, country_name = _country(request, profile)
        language = _language(profile)
        key = (
            f"reco:{'u' + str(uid) if uid else 'v' + visitor_id}:trending:"
            f"{country_code}:{language}:{limit}:"
            f"{_signal_version(uid, visitor_id)}"
        )

        def compute() -> dict[str, Any]:
            empty = {
                "items": [],
                "section": "",
                "title": "Trending stories",
                "subtitle": "",
                "country": country_name,
                "country_code": country_code,
            }
            try:
                payload = _engine().build_sections(
                    uid=uid,
                    visitor_id=visitor_id,
                    country_code=country_code,
                    country_name=country_name,
                    language_preference=language,
                    limit=limit,
                )
            except Exception as exc:
                logger.exception("trending recommendations failed: %s", exc)
                return empty
            sections = payload.get("sections") or []
            chosen = next(
                (
                    section for section in sections
                    if str(section.get("key") or "").startswith("trending")
                ),
                None,
            )
            if not chosen:
                return empty
            return {
                "items": list(chosen.get("items") or [])[:limit],
                "section": str(chosen.get("key") or ""),
                "title": str(chosen.get("title") or empty["title"]),
                "subtitle": str(chosen.get("subtitle") or ""),
                "country": country_name,
                "country_code": country_code,
            }

        return _cached(key, compute)

    @app.get("/api/recommendations/click-model")
    def click_model_status(user: dict[str, Any] = Depends(require_admin)):
        """Published weights and metrics of the learned click model.

        The reference project exposed its model through
        ``GET /post/recommendations/``; this endpoint reports the same model's
        state for the home-feed shelves (the ranking itself is served by
        ``GET /api/home/feed``).
        """
        try:
            payload = click_model.load_model(
                fetch_all, execute_write, _use_sqlite(), logger
            )
        except Exception as exc:
            logger.debug("click model status unavailable: %s", exc)
            payload = None
        if not payload:
            return {"trained": False, "model": "click-logistic"}
        return {
            "trained": True,
            "model": str(payload.get("kind") or ""),
            "version": click_model.version(payload),
            "trained_at": str(payload.get("trained_at") or ""),
            "samples": int(payload.get("samples") or 0),
            "positives": int(payload.get("positives") or 0),
            "log_loss": float(payload.get("log_loss") or 0),
            "auc": float(payload.get("auc") or 0),
            "weights": payload.get("weights") or {},
        }

    # ------------------------------------------------------- admin management
    @app.get("/api/admin/recommendations/config")
    def admin_recommendation_config(_: dict[str, Any] = Depends(require_admin)):
        config = regional_config.load_config(
            fetch_all, execute_write, _use_sqlite(), logger
        )
        return {"config": config}

    @app.put("/api/admin/recommendations/config")
    def admin_update_recommendation_config(
        payload: dict[str, Any] = Body(default={}),
        _: dict[str, Any] = Depends(require_admin),
    ):
        config = payload.get("config")
        if not isinstance(config, dict):
            raise HTTPException(status_code=422, detail="A recommendation config object is required")
        saved = regional_config.save_config(
            config, execute_write, _use_sqlite(), logger
        )
        try:
            visitor_store.ensure_tables(execute_write, _use_sqlite(), logger)
            execute_write("DELETE FROM recommendation_cache", ())
        except Exception as exc:
            logger.debug("recommendation config cache clear skipped: %s", exc)
        return {"ok": True, "config": saved}

    @app.get("/api/admin/recommendations/analytics")
    def admin_recommendation_analytics(
        days: int = Query(default=30, ge=1, le=90),
        _: dict[str, Any] = Depends(require_admin),
    ):
        visitor_store.ensure_tables(execute_write, _use_sqlite(), logger)
        reco_store.ensure_tables(fetch_all, execute_write, _use_sqlite(), logger)
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
        event_counts = {"impression": 0, "click": 0, "read": 0}
        most_recommended: list[dict[str, Any]] = []
        most_clicked: list[dict[str, Any]] = []
        genres_by_country: dict[str, dict[str, int]] = {}
        languages_by_country: dict[str, dict[str, int]] = {}
        try:
            for row in fetch_all(
                "SELECT event_type, COUNT(*) AS total FROM recommendation_events "
                "WHERE event_day >= %s GROUP BY event_type",
                (cutoff,),
            ) or []:
                kind = str(row.get("event_type") or "").casefold()
                if kind in event_counts:
                    event_counts[kind] = int(row.get("total") or 0)
            for kind, target in (("impression", most_recommended), ("click", most_clicked)):
                target.extend(fetch_all(
                    "SELECT e.book_id, COALESCE(b.title, '') AS title, COUNT(*) AS count "
                    "FROM recommendation_events e LEFT JOIN books b ON b.id=e.book_id "
                    "WHERE e.event_type=%s AND e.book_id>0 AND e.event_day >= %s "
                    "GROUP BY e.book_id, b.title ORDER BY count DESC LIMIT 10",
                    (kind, cutoff),
                ) or [])

            def add_country_total(target, country, value, count):
                country = str(country or "Unknown").strip() or "Unknown"
                value = str(value or "").strip()
                if not value:
                    return
                bucket = target.setdefault(country, {})
                bucket[value] = bucket.get(value, 0) + int(count or 0)

            for row in fetch_all(
                "SELECT COALESCE(NULLIF(u.country, ''), 'Unknown') AS country, "
                "COALESCE(NULLIF(e.genre, ''), NULLIF(b.primary_genre, ''), b.genre, '') AS genre, "
                "COUNT(*) AS count FROM user_reading_events e "
                "JOIN app_users u ON u.id=e.user_id LEFT JOIN books b ON b.id=e.book_id "
                "WHERE e.event_day >= %s GROUP BY country, genre ORDER BY count DESC LIMIT 500",
                (cutoff,),
            ) or []:
                add_country_total(genres_by_country, row.get("country"), row.get("genre"), row.get("count"))
            for row in fetch_all(
                "SELECT COALESCE(NULLIF(p.country_name, ''), NULLIF(p.country_code, ''), 'Unknown') AS country, "
                "COALESCE(NULLIF(e.genre, ''), NULLIF(b.primary_genre, ''), b.genre, '') AS genre, "
                "COUNT(*) AS count FROM visitor_reading_events e "
                "JOIN visitor_profiles p ON p.visitor_id=e.visitor_id "
                "LEFT JOIN books b ON b.id=e.book_id "
                "WHERE e.event_day >= %s AND COALESCE(p.consent_analytics, 0)=1 "
                "GROUP BY country, genre ORDER BY count DESC LIMIT 500",
                (cutoff,),
            ) or []:
                add_country_total(genres_by_country, row.get("country"), row.get("genre"), row.get("count"))
            for row in fetch_all(
                "SELECT COALESCE(NULLIF(u.country, ''), 'Unknown') AS country, "
                "COALESCE(NULLIF(b.language, ''), 'English') AS language, COUNT(*) AS count "
                "FROM user_reading_events e JOIN app_users u ON u.id=e.user_id "
                "JOIN books b ON b.id=e.book_id WHERE e.event_day >= %s "
                "GROUP BY country, language ORDER BY count DESC LIMIT 500",
                (cutoff,),
            ) or []:
                add_country_total(languages_by_country, row.get("country"), row.get("language"), row.get("count"))
            for row in fetch_all(
                "SELECT COALESCE(NULLIF(p.country_name, ''), NULLIF(p.country_code, ''), 'Unknown') AS country, "
                "COALESCE(NULLIF(b.language, ''), 'English') AS language, COUNT(*) AS count "
                "FROM visitor_reading_events e JOIN visitor_profiles p ON p.visitor_id=e.visitor_id "
                "JOIN books b ON b.id=e.book_id WHERE e.event_day >= %s "
                "AND COALESCE(p.consent_analytics, 0)=1 "
                "GROUP BY country, language ORDER BY count DESC LIMIT 500",
                (cutoff,),
            ) or []:
                add_country_total(languages_by_country, row.get("country"), row.get("language"), row.get("count"))
        except Exception as exc:
            logger.exception("recommendation analytics unavailable: %s", exc)

        def top_country_items(values, field):
            return {
                country: [
                    {field: name, "count": count}
                    for name, count in sorted(items.items(), key=lambda pair: pair[1], reverse=True)[:10]
                ]
                for country, items in values.items()
            }

        impressions = event_counts["impression"]
        clicks = event_counts["click"]
        return {
            "days": days,
            "conversion": {
                "impressions": impressions,
                "clicks": clicks,
                "rate": clicks / impressions if impressions else 0.0,
            },
            "most_recommended": most_recommended,
            "most_clicked": most_clicked,
            "popular_genres_by_country": top_country_items(genres_by_country, "genre"),
            "popular_languages_by_country": top_country_items(languages_by_country, "language"),
        }

    @app.get("/api/admin/recommendations/model")
    def admin_recommendation_model(_: dict[str, Any] = Depends(require_admin)):
        service = reco_service.status(get_settings)
        raw_counts = service.get("database_counts") or {}
        service_payload = {
            "available": bool(service.get("available")),
            "detail": str(service.get("detail") or ""),
            "status": str(service.get("status") or ("ready" if service.get("model_loaded") else "not_trained")),
            "model_version": str(service.get("model_version") or ""),
            "users_count": int(service.get("users_in_model") or service.get("users_count") or raw_counts.get("users") or 0),
            "stories_count": int(service.get("stories_in_model") or service.get("stories_count") or raw_counts.get("stories") or 0),
            "interactions_count": int(service.get("interactions_count") or raw_counts.get("reading_events") or 0),
            "model_loaded": bool(service.get("model_loaded")),
        }
        try:
            visitor_store.ensure_tables(execute_write, _use_sqlite(), logger)
            runs = fetch_all(
                "SELECT id, model_version, status, users_count, stories_count, "
                "interactions_count, started_at, finished_at FROM recommendation_model_runs "
                "ORDER BY id DESC LIMIT 10",
                (),
            ) or []
        except Exception as exc:
            logger.debug("recommendation model runs unavailable: %s", exc)
            runs = []
        try:
            database_model = model_recs.model_summary(fetch_all)
        except Exception as exc:
            logger.debug("database recommendation model summary unavailable: %s", exc)
            database_model = {}
        return {
            "service": service_payload,
            "database_model": database_model,
            "runs": runs,
        }

    @app.post("/api/admin/recommendations/train")
    def admin_train_recommendation_model(_: dict[str, Any] = Depends(require_admin)):
        result = reco_service.trigger_training(get_settings)
        return {
            "ok": bool(result.get("ok")),
            "status": str(result.get("status") or "unavailable"),
            "detail": str(result.get("detail") or ""),
        }

    @app.get("/api/recommendations/pipeline")
    def recommendation_pipeline(
        request: Request,
        response: Response,
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        """Discovery stage, behaviour counters, model state and sources.

        Implements the staged theory explicitly: first visit (IP country +
        language + popular stories), behaviour tracking, basic personalisation,
        LightFM machine learning once enough data exists, then advanced
        recommendations from similar readers and similar stories.
        """
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        country_code, country_name = _country(request, profile)
        language = _language(profile)
        key = (
            f"reco:{'u' + str(uid) if uid else 'v' + visitor_id}:pipeline:"
            f"{country_code}:{language}:{_signal_version(uid, visitor_id)}:"
            f"{_model_version()}"
        )

        def compute() -> dict[str, Any]:
            try:
                report = _engine().pipeline_report(
                    uid=uid,
                    visitor_id=visitor_id,
                    country_code=country_code,
                    language_preference=language,
                )
            except Exception as exc:
                logger.exception("recommendation pipeline report failed: %s", exc)
                report = {
                    "stage": {"key": "first_visit", "label": "First visit"},
                    "active_sources": [],
                }
            report["country"] = country_name
            return report

        return _cached(key, compute)

    # --------------------------------------------------------------- tracking
    # Server-side throttle for first-party behaviour events. The MySQL unique
    # keys already de-duplicate per day; this stops heartbeat bursts and rapid
    # double clicks from inflating a reader's profile between writes.
    _TRACK_MIN_INTERVAL = {
        "view": 60.0,
        "chapter_read": 10.0,
        "bookmark": 3.0,
        "like": 3.0,
        "completed": 5.0,
        "preference": 3.0,
        "search": 2.0,
    }
    _track_seen: dict[str, float] = {}

    def _track_allowed(subject: str, kind: str, *parts: Any) -> bool:
        import time as _time

        key = ":".join([subject, kind, *(str(part) for part in parts)])
        now = _time.monotonic()
        last = _track_seen.get(key, 0.0)
        interval = _TRACK_MIN_INTERVAL.get(kind, 2.0)
        if now - last < interval:
            return False
        if len(_track_seen) > 5000:
            cutoff = now - 3600.0
            for stale in [k for k, ts in _track_seen.items() if ts < cutoff]:
                _track_seen.pop(stale, None)
        _track_seen[key] = now
        return True

    def _record_account_search(uid: int, term: str, scope: str) -> bool:
        ensure = getattr(main_mod, "_ensure_search_history_table", None)
        try:
            if callable(ensure):
                ensure()
            params = (int(uid), scope, term.casefold(), term)
            if _use_sqlite():
                execute_write(
                    """
                    INSERT INTO user_search_history (user_id, scope, term, display_term, searched_at)
                    VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, scope, term) DO UPDATE SET
                        display_term=excluded.display_term,
                        searched_at=CURRENT_TIMESTAMP,
                        search_count=user_search_history.search_count + 1
                    """,
                    params,
                )
            else:
                execute_write(
                    """
                    INSERT INTO user_search_history (user_id, scope, term, display_term, searched_at)
                    VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON DUPLICATE KEY UPDATE
                        display_term=VALUES(display_term),
                        searched_at=CURRENT_TIMESTAMP,
                        search_count=search_count + 1
                    """,
                    params,
                )
            reco_store.invalidate_user_cache(int(uid), execute_write, logger)
            return True
        except Exception as exc:
            logger.debug("account search signal skipped: %s", exc)
            return False

    @app.post("/api/events/track")
    def track_event(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        """First-party behaviour intake (signed-in user or signed visitor).

        Accepts ``search``, ``story_view``, ``reading_duration``,
        ``library_add``, ``like``, ``story_complete``, ``genre_interaction``
        and ``language_interaction``. Raw IPs and other PII are never stored;
        an unauthenticated caller only records after analytics consent.
        """
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        if not uid and not _consent(profile)["analytics"]:
            return {"ok": True, "recorded": 0, "reason": "consent-required"}

        subject = f"u{uid}" if uid else f"v{visitor_id}"
        event = str(payload.get("event_type") or payload.get("event") or "").strip().lower()
        reading_map = {
            "story_view": "view",
            "view": "view",
            "reading_duration": "chapter_read",
            "chapter_read": "chapter_read",
            "library_add": "bookmark",
            "bookmark": "bookmark",
            "library": "bookmark",
            "like": "like",
            "story_complete": "completed",
            "complete": "completed",
            "completed": "completed",
            "genre_interaction": "preference",
        }

        def _num(name: str, maximum: int) -> int:
            try:
                return max(0, min(maximum, int(float(payload.get(name) or 0))))
            except (TypeError, ValueError):
                return 0

        if event == "search":
            term = " ".join(str(payload.get("term") or "").split())[:120]
            scope = str(payload.get("scope") or "title").lower()
            if scope not in {"title", "tag", "profile", "language"}:
                scope = "title"
            if not term:
                return {"ok": True, "recorded": 0, "reason": "empty-term"}
            if not _track_allowed(subject, "search", scope, term.casefold()):
                return {"ok": True, "recorded": 0, "reason": "duplicate"}
            recorded = (
                _record_account_search(uid, term, scope) if uid
                else visitor_store.record_search(
                    visitor_id,
                    term,
                    scope,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                )
            )
            return {"ok": True, "recorded": 1 if recorded else 0}

        if event == "language_interaction":
            # Languages live on the visitor profile, not in the reading-event
            # tables, so nothing is invented here. Reported for transparency.
            return {"ok": True, "recorded": 0, "reason": "use-preferences-endpoint"}

        kind = reading_map.get(event)
        if kind is None:
            return {"ok": True, "recorded": 0, "reason": "unsupported-event"}

        book_id = _num("book_id", 2_147_483_647)
        chapter_number = _num("chapter_number", 100000)
        progress_percent = _num("progress_percent", 100)
        # A heartbeat may claim at most two minutes of active reading.
        reading_seconds = _num("reading_seconds", 120)
        genre = str(payload.get("genre") or "").strip()[:128]
        tag = str(payload.get("tag") or "").strip()[:128]

        if kind == "preference":
            if not uid or not (genre or tag):
                return {"ok": True, "recorded": 0, "reason": "account-and-value-required"}
            if not _track_allowed(subject, "preference", genre or tag):
                return {"ok": True, "recorded": 0, "reason": "duplicate"}
            try:
                recorded = reco_store.record_reading_event(
                    uid,
                    0,
                    "preference",
                    genre=genre,
                    tag=tag,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                )
            except Exception as exc:
                logger.debug("preference event skipped: %s", exc)
                recorded = False
            return {"ok": True, "recorded": 1 if recorded else 0}

        if book_id <= 0:
            return {"ok": True, "recorded": 0, "reason": "book-required"}
        if kind == "chapter_read" and reading_seconds <= 0:
            return {"ok": True, "recorded": 0, "reason": "duration-required"}
        if not _track_allowed(subject, kind, book_id, chapter_number):
            return {"ok": True, "recorded": 0, "reason": "duplicate"}

        weight = _duration_weight(kind, reading_seconds)
        visitor_store.mark_recommendation_visible(
            visitor_id=visitor_id if not uid else "",
            user_id=uid,
            story_id=book_id,
            execute_write=execute_write,
            use_sqlite=_use_sqlite(),
            logger=logger,
        )
        recorded = False
        try:
            if uid:
                recorded = reco_store.record_reading_event(
                    uid,
                    book_id,
                    kind,
                    chapter_number=chapter_number,
                    progress_percent=progress_percent,
                    weight=weight,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                )
            else:
                recorded = visitor_store.record_reading_event(
                    visitor_id,
                    book_id,
                    kind,
                    chapter_number=chapter_number,
                    progress_percent=progress_percent,
                    weight=weight,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                )
        except Exception as exc:
            logger.debug("tracked event skipped: %s", exc)
            recorded = False
        return {"ok": True, "recorded": 1 if recorded else 0}

    @app.post("/api/recommendations/event")
    def recommendation_event(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        # Anonymous analytics are only kept after the visitor opts in. Signed-in
        # readers are covered by the account's own consent.
        if not uid and not _consent(profile)["analytics"]:
            return {"ok": True, "recorded": 0}
        ids: list[int] = []
        try:
            if payload.get("book_id"):
                ids.append(int(payload["book_id"]))
            for raw in payload.get("book_ids") or []:
                try:
                    value = int(raw)
                except (TypeError, ValueError):
                    continue
                if value > 0:
                    ids.append(value)
        except (TypeError, ValueError):
            ids = []
        ids = list(dict.fromkeys(value for value in ids if value > 0))[:60]
        recorded = 0
        for book_id in ids:
            visitor_store.mark_recommendation_visible(
                visitor_id=visitor_id if not uid else "",
                user_id=uid,
                story_id=book_id,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
            )
            try:
                if visitor_store.record_recommendation_event(
                    visitor_id=visitor_id if not uid else "",
                    user_id=uid,
                    book_id=book_id,
                    event_type=str(payload.get("event_type") or "click"),
                    section=str(payload.get("section") or ""),
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                ):
                    recorded += 1
            except Exception as exc:
                logger.debug("recommendation event skipped: %s", exc)
        return {"ok": True, "recorded": recorded}

    @app.post("/api/reading-events")
    def record_reading_event(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
        user: dict[str, Any] | None = Depends(optional_user),
    ):
        uid = int((user or {}).get("user_id") or 0)
        visitor_id, profile = _touch_visitor(request, response)
        try:
            book_id = int(payload.get("book_id") or 0)
        except (TypeError, ValueError):
            book_id = 0
        event_type = str(payload.get("event_type") or "view").strip().lower()
        if book_id <= 0:
            return {"ok": True, "recorded": False}
        visitor_store.mark_recommendation_visible(
            visitor_id=visitor_id if not uid else "",
            user_id=uid,
            story_id=book_id,
            execute_write=execute_write,
            use_sqlite=_use_sqlite(),
            logger=logger,
        )

        def _num(name: str, maximum: int = 7200) -> int:
            try:
                return max(0, min(maximum, int(float(payload.get(name) or 0))))
            except (TypeError, ValueError):
                return 0

        chapter_number = _num("chapter_number", 100000)
        progress_percent = _num("progress_percent", 100)
        # A client heartbeat may report at most two minutes per request.
        reading_seconds = _num("reading_seconds", 120)
        if event_type in {"completed", "complete"}:
            event_type = "completed"
        elif event_type not in reco_store.EVENT_WEIGHTS:
            event_type = "view"
        weight = _duration_weight(event_type, reading_seconds)

        if uid:
            recorded = False
            try:
                recorded = reco_store.record_reading_event(
                    uid,
                    book_id,
                    event_type,
                    chapter_number=chapter_number,
                    progress_percent=progress_percent,
                    weight=weight,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                )
            except Exception as exc:
                logger.debug("reading event skipped: %s", exc)
            return {"ok": True, "recorded": bool(recorded)}

        visitor_id, profile = _touch_visitor(request, response)
        if not _consent(profile)["personalization"]:
            return {"ok": True, "recorded": False}
        recorded = False
        try:
            recorded = visitor_store.record_reading_event(
                visitor_id,
                book_id,
                event_type,
                chapter_number=chapter_number,
                progress_percent=progress_percent,
                weight=weight,
                fetch_all=fetch_all,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
            )
        except Exception as exc:
            logger.debug("visitor reading event skipped: %s", exc)
        return {"ok": True, "recorded": bool(recorded)}

    @app.post("/api/me/preference-signals")
    def save_preference_signals(
        payload: dict[str, Any] = Body(default={}),
        user: dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["user_id"])
        genres = [
            str(value).strip()[:128]
            for value in (payload.get("genres") or [])
            if str(value).strip()
        ][:12]
        tags = [
            str(value).strip()[:128]
            for value in (payload.get("tags") or [])
            if str(value).strip()
        ][:12]
        recorded = 0
        for genre in genres:
            try:
                if reco_store.record_reading_event(
                    uid,
                    0,
                    "preference",
                    genre=genre,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                ):
                    recorded += 1
            except Exception as exc:
                logger.debug("preference genre skipped: %s", exc)
        for tag in tags:
            try:
                if reco_store.record_reading_event(
                    uid,
                    0,
                    "preference",
                    tag=tag,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                ):
                    recorded += 1
            except Exception as exc:
                logger.debug("preference tag skipped: %s", exc)
        return {"ok": True, "recorded": recorded}

    # ---------------------------------------------------------------- visitor
    @app.get("/api/visitor/preferences")
    def get_visitor_preferences(request: Request, response: Response):
        _visitor_id, profile = _touch_visitor(request, response)
        return _preferences_payload(profile)

    @app.post("/api/visitor/init")
    def init_visitor(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ):
        visitor_id, profile = _touch_visitor(request, response)
        updates: dict[str, Any] = {}
        if payload.get("country") or payload.get("country_code"):
            name, code = geoip.normalize_country(
                str(payload.get("country") or payload.get("country_code") or "")
            )
            if code:
                updates["country_code"] = code
                updates["country_name"] = name
        if payload.get("language"):
            updates["language"] = regional_config.normalize_language(payload["language"])
        for key in ("consent_personalization", "consent_analytics"):
            if key in payload:
                updates[key] = bool(payload.get(key))
        if updates:
            try:
                profile = visitor_store.upsert_profile(
                    visitor_id,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                    **{k: v for k, v in updates.items() if k in {
                        "country_code", "country_name", "language",
                        "consent_personalization", "consent_analytics",
                    }},
                )
            except Exception as exc:
                logger.debug("visitor init update skipped: %s", exc)
        return _preferences_payload(profile)

    @app.put("/api/visitor/preferences")
    def update_visitor_preferences(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ):
        visitor_id, profile = _touch_visitor(request, response)
        updates: dict[str, Any] = {}
        if payload.get("country") or payload.get("country_code"):
            raw_country = str(payload.get("country") or payload.get("country_code") or "")
            name, code = geoip.normalize_country(raw_country)
            if code:
                updates["country_code"] = code
                updates["country_name"] = name
        elif "country" in payload or "country_code" in payload:
            updates["country_code"] = ""
            updates["country_name"] = ""
        if "language" in payload:
            updates["language"] = regional_config.normalize_language(
                str(payload.get("language") or "")
            )
        for key in ("consent_personalization", "consent_analytics"):
            if key in payload:
                updates[key] = bool(payload.get(key))
        if updates:
            try:
                profile = visitor_store.upsert_profile(
                    visitor_id,
                    fetch_all=fetch_all,
                    execute_write=execute_write,
                    use_sqlite=_use_sqlite(),
                    logger=logger,
                    **{
                        key: value
                        for key, value in updates.items()
                        if key in {
                            "country_code", "country_name", "language",
                            "consent_personalization", "consent_analytics",
                        }
                    },
                )
            except Exception as exc:
                logger.exception("visitor preferences update failed: %s", exc)
        try:
            visitor_store.invalidate_visitor_cache(visitor_id, execute_write, logger)
        except Exception:
            pass
        return _preferences_payload(profile)

    @app.post("/api/visitor/search")
    def visitor_search(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ):
        visitor_id, profile = _touch_visitor(request, response)
        if not _consent(profile)["personalization"]:
            return {"ok": True, "recorded": False}
        term = str(payload.get("term") or "").strip()
        if not term:
            return {"ok": True, "recorded": False}
        recorded = False
        try:
            recorded = visitor_store.record_search(
                visitor_id,
                term,
                str(payload.get("scope") or "title"),
                fetch_all=fetch_all,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
            )
        except Exception as exc:
            logger.debug("visitor search skipped: %s", exc)
        return {"ok": True, "recorded": bool(recorded)}

    @app.post("/api/visitor/events")
    def visitor_event(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ):
        visitor_id, profile = _touch_visitor(request, response)
        if not _consent(profile)["personalization"]:
            return {"ok": True, "recorded": False}
        try:
            book_id = int(payload.get("book_id") or 0)
        except (TypeError, ValueError):
            book_id = 0
        if book_id <= 0:
            return {"ok": True, "recorded": False}
        event_type = str(payload.get("event_type") or "view").strip().lower()
        if event_type not in reco_store.EVENT_WEIGHTS:
            event_type = "view"
        try:
            reading_seconds = max(0.0, min(7200.0, float(payload.get("reading_seconds") or 0)))
        except (TypeError, ValueError):
            reading_seconds = 0.0
        weight = _duration_weight(event_type, reading_seconds)
        recorded = False
        try:
            recorded = visitor_store.record_reading_event(
                visitor_id,
                book_id,
                event_type,
                chapter_number=int(float(payload.get("chapter_number") or 0)),
                progress_percent=int(float(payload.get("progress_percent") or 0)),
                weight=weight,
                fetch_all=fetch_all,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
            )
        except Exception as exc:
            logger.debug("visitor event skipped: %s", exc)
        return {"ok": True, "recorded": bool(recorded)}

    @app.post("/api/visitor/merge")
    def merge_visitor(request: Request, user: dict[str, Any] = Depends(require_user)):
        uid = int(user["user_id"])
        visitor_id = visitor_store.visitor_from_request(request, visitor_secret)
        if not visitor_id:
            return {"ok": True, "events": 0, "searches": 0, "already_merged": 0}
        try:
            config = regional_config.load_config(
                fetch_all, execute_write, _use_sqlite(), logger
            )
            weights = config.get("interaction_weights") or {}
        except Exception:
            weights = {}
        try:
            result = visitor_store.merge_visitor_into_user(
                visitor_id,
                uid,
                fetch_all=fetch_all,
                execute_write=execute_write,
                use_sqlite=_use_sqlite(),
                logger=logger,
                interaction_weights=weights,
            )
        except Exception as exc:
            logger.exception("visitor merge failed: %s", exc)
            result = {"events": 0, "searches": 0, "already_merged": 0}
        return {"ok": True, **result}

    logger.info("recommendation routes registered")
