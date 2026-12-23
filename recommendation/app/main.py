"""Internal FastAPI recommendation service for Wingsaga.

Run behind localhost or a private Docker network only. The main backend calls
this service; browsers never do. All internal endpoints require the shared
``X-Internal-Token``. If ``RECOMMENDATION_SERVICE_TOKEN`` is missing, they fail
closed and the main API falls back to its local ranking engine.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .config import settings
from . import data_loader, ollama_client, recommender, regional_ranking

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
LOGGER = logging.getLogger("wingsaga.recommendation")

app = FastAPI(title="Wingsaga Recommendation Service", version="1.0.0")


def require_internal_token(x_internal_token: str | None = Header(default=None)) -> None:
    if not settings.internal_token:
        raise HTTPException(status_code=503, detail="Internal service token is not configured")
    if (x_internal_token or "").strip() != settings.internal_token:
        raise HTTPException(status_code=401, detail="Invalid internal token")


class RecommendRequest(BaseModel):
    user_key: str = Field(default="", max_length=128)
    country_code: str = Field(default="", max_length=8)
    language: str = Field(default="", max_length=32)
    limit: int = Field(default=50, ge=1, le=1000)


class SimilarRequest(BaseModel):
    book_id: int = Field(ge=1)
    limit: int = Field(default=40, ge=1, le=200)


class InterestsRequest(BaseModel):
    genres: list[str] = Field(default_factory=list, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=30)
    searches: list[str] = Field(default_factory=list, max_length=20)
    country_code: str = Field(default="", max_length=8)
    language: str = Field(default="", max_length=32)
    limit: int = Field(default=8, ge=1, le=12)
    blocking: bool = Field(default=False)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "lightfm_available": recommender.HAS_LIGHTFM,
        "model_loaded": recommender.status().get("model_loaded", False),
        "time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/internal/health", dependencies=[Depends(require_internal_token)])
def internal_health() -> dict:
    """Authenticated readiness check used by the main backend."""
    model = recommender.status()
    return {
        "status": "ok",
        "model_loaded": bool(model.get("model_loaded")),
        "model_status": str(model.get("status") or "unknown"),
    }


@app.get("/status", dependencies=[Depends(require_internal_token)])
def status() -> dict:
    data = recommender.status()
    try:
        data["database_counts"] = data_loader.counts()
    except Exception as exc:
        data["database_error"] = str(exc)[:300]
    data["configuration"] = {
        "epochs": settings.epochs,
        "threads": settings.num_threads,
        "minimum_interactions": settings.min_interactions,
        "minimum_users": settings.min_users,
        "minimum_items": settings.min_items,
        "train_hour_utc": settings.train_hour_utc,
        "ollama_enabled": ollama_client.enabled(),
        "ollama_model": settings.ollama_model if ollama_client.enabled() else "",
    }
    data["ollama"] = ollama_client.health(1.0)
    return data


@app.post("/train", dependencies=[Depends(require_internal_token)])
def train(background_tasks: BackgroundTasks) -> dict:
    if not recommender.HAS_LIGHTFM:
        return {
            "ok": False,
            "status": "unavailable",
            "detail": "LightFM is not installed; data endpoint stays available",
        }
    background_tasks.add_task(recommender.train)
    return {"ok": True, "status": "started"}


@app.post("/recommend", dependencies=[Depends(require_internal_token)])
def recommend(payload: RecommendRequest) -> dict:
    if not payload.user_key:
        # Cold start: return country/language popularity instead of an error.
        return regional_ranking.calculate(
            payload.country_code, payload.language, payload.limit
        )
    result = recommender.recommend(
        payload.user_key,
        country_code=payload.country_code,
        language=payload.language,
        limit=payload.limit,
    )
    if not result.get("items") and result.get("source") in {"cold_start", "unavailable"}:
        regional = regional_ranking.calculate(
            payload.country_code, payload.language, payload.limit
        )
        return {**regional, "source": result.get("source"), "fallback": True}
    return result


@app.post("/interests", dependencies=[Depends(require_internal_token)])
def interests(payload: InterestsRequest) -> dict:
    """Return related genres/tags from the optional local Ollama model.

    This never raises: when the model is disabled or unreachable the caller
    receives empty lists and keeps using its own ranking.
    """
    return ollama_client.expand_interests(
        genres=payload.genres,
        tags=payload.tags,
        searches=payload.searches,
        country=payload.country_code,
        language=payload.language,
        limit=payload.limit,
        blocking=payload.blocking,
    )


@app.post("/similar", dependencies=[Depends(require_internal_token)])
def similar(payload: SimilarRequest) -> dict:
    result = recommender.similar(payload.book_id, payload.limit)
    if not result.get("items"):
        # Metadata-level fallback when the book is not in the trained model.
        stories = data_loader.load_stories()
        source = stories.get(payload.book_id) or {}
        genres = set(source.get("genres") or set())
        items = []
        for book_id, story in stories.items():
            if book_id == payload.book_id:
                continue
            overlap = len(genres & set(story.get("genres") or set()))
            if overlap:
                items.append({"book_id": book_id, "score": float(overlap)})
        items.sort(key=lambda item: item["score"], reverse=True)
        return {"items": items[: payload.limit], "source": "metadata"}
    return result


@app.get("/regional", dependencies=[Depends(require_internal_token)])
def regional(
    country_code: str = Query(default="", max_length=8),
    language: str = Query(default="", max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    return regional_ranking.calculate(country_code, language, limit)


@app.get("/metrics", dependencies=[Depends(require_internal_token)])
def metrics() -> dict:
    return {
        "model": recommender.status(),
        "database": data_loader.counts(),
    }


def _scheduler_loop() -> None:
    """Train once per day shortly after the configured UTC hour."""
    if os.getenv("ENABLE_TRAINING_SCHEDULER", "true").strip().lower() in {"0", "false", "off"}:
        LOGGER.info("training scheduler disabled")
        return
    while True:
        now = datetime.now(timezone.utc)
        target = now.replace(hour=settings.train_hour_utc, minute=15, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        sleep_seconds = max(60.0, (target - now).total_seconds())
        LOGGER.info("next scheduled training at %s UTC", target.isoformat())
        threading.Event().wait(sleep_seconds)
        try:
            LOGGER.info("scheduled training starting")
            result = recommender.train()
            LOGGER.info("scheduled training finished: %s", result.get("status"))
        except Exception as exc:  # pragma: no cover - defensive scheduler
            LOGGER.exception("scheduled training failed: %s", exc)


@app.on_event("startup")
def start_scheduler() -> None:
    if ollama_client.enabled():
        # Load the light model now so the first reader request is not delayed.
        threading.Thread(target=ollama_client.warmup, name="ollama-warmup", daemon=True).start()
    status = recommender.status()
    if status.get("status") in {
        "not_trained", "collecting_data", "", "failed"
    } and status.get("model_loaded") is False:
        threading.Thread(target=recommender.train, name="initial-train", daemon=True).start()
    threading.Thread(target=_scheduler_loop, name="train-scheduler", daemon=True).start()
