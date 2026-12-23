"""LightFM hybrid training, persistence and scoring.

User features: resolved country (and visitor language when known).
Item features: genre, language and hashtag/tag names.
Interaction confidence, including review ratings, is passed to the trainer.

Training runs in a background thread and writes a versioned pickle plus a small
status document. If the model is missing or LightFM cannot be imported, the
public API still answers with a clear degraded status so the Node/Python main
backend can fall back to heuristic ranking.
"""
from __future__ import annotations

import json
import pickle
import threading
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np

from .config import settings
from . import data_loader
from .training_readiness import assess_training_readiness

try:  # LightFM needs a native build; keep the service importable without it.
    from lightfm import LightFM
    from lightfm.data import Dataset

    HAS_LIGHTFM = True
except Exception:  # pragma: no cover - depends on the deployment image
    LightFM = None
    Dataset = None
    HAS_LIGHTFM = False

_MODEL_FILE = settings.model_dir / "lightfm_model.pkl"
_STATUS_FILE = settings.model_dir / "status.json"
_TRAIN_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"loaded_at": 0.0, "bundle": None}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_status() -> dict[str, Any]:
    if not _STATUS_FILE.exists():
        return {
            "status": "not_trained",
            "lightfm_available": HAS_LIGHTFM,
            "model_version": "",
            "updated_at": "",
        }
    try:
        data = json.loads(_STATUS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data["lightfm_available"] = HAS_LIGHTFM
            return data
    except Exception:
        pass
    return {"status": "unknown", "lightfm_available": HAS_LIGHTFM}


def write_status(**values: Any) -> dict[str, Any]:
    status = {**read_status(), **values, "updated_at": _now()}
    try:
        _STATUS_FILE.write_text(json.dumps(status, indent=2), encoding="utf-8")
    except Exception:
        pass
    return status


def _feature_list(story: dict[str, Any]) -> list[str]:
    features = [f"genre:{name}" for name in sorted(story.get("genres") or [])]
    language = str(story.get("language") or "").strip().casefold()
    if language:
        features.append(f"language:{language}")
    features.extend(f"tag:{name}" for name in sorted(story.get("tags") or []))
    return features or ["genre:unknown"]


def _user_features(user_key: str, countries: dict[str, str], languages: dict[str, str]) -> list[str]:
    features = ["country:unknown"]
    country = str(countries.get(user_key) or "").strip().upper()
    if country:
        features.append(f"country:{country}")
    language = str(languages.get(user_key) or "").strip().casefold()
    if language:
        features.append(f"lang:{language}")
    return features


def train() -> dict[str, Any]:
    """Train a fresh hybrid model and persist it. Safe to call from a worker."""
    if not HAS_LIGHTFM:
        return write_status(
            status="unavailable",
            error="LightFM is not installed in this environment",
        )
    if not _TRAIN_LOCK.acquire(blocking=False):
        return {"ok": False, "status": "already_training", **read_status()}
    started = time.time()
    try:
        write_status(status="training", started_at=_now(), error="")
        interactions = data_loader.load_interactions()
        stories = data_loader.load_stories()
        countries = data_loader.load_user_countries()
        visitor_languages = data_loader.load_visitor_languages()

        interactions = [
            (user_key, book_id, weight)
            for user_key, book_id, weight in interactions
            if book_id in stories and weight > 0
        ]
        readiness = assess_training_readiness(
            interactions,
            min_interactions=settings.min_interactions,
            min_users=settings.min_users,
            min_items=settings.min_items,
        )
        if not readiness["ready"]:
            previous_status = read_status()
            has_existing_model = _load_bundle() is not None
            return write_status(
                status="ready" if has_existing_model else "collecting_data",
                error=(
                    "Retaining the existing model; more interactions are needed "
                    "before retraining."
                    if has_existing_model
                    else "Not enough diverse interactions to train LightFM yet."
                ),
                interactions_count=readiness["interactions_count"],
                users_count=readiness["users_count"],
                stories_count=len(stories),
                interacted_items_count=readiness["interacted_items_count"],
                minimums={
                    "interactions": settings.min_interactions,
                    "users": settings.min_users,
                    "items": settings.min_items,
                },
                previous_model_version=previous_status.get("model_version", ""),
                finished_at=_now(),
            )
        users = sorted({user_key for user_key, _, _ in interactions})
        items = sorted(stories)
        item_feature_names = sorted({
            feature for story in stories.values() for feature in _feature_list(story)
        })
        user_feature_names = sorted({
            feature for user_key in users
            for feature in _user_features(user_key, countries, visitor_languages)
        })

        dataset = Dataset()
        dataset.fit(
            users=users,
            items=items,
            user_features=user_feature_names,
            item_features=item_feature_names,
        )
        interaction_matrix, sample_weights = dataset.build_interactions(interactions)
        item_features = dataset.build_item_features(
            ((book_id, _feature_list(stories[book_id])) for book_id in items)
        )
        user_features = dataset.build_user_features(
            ((user_key, _user_features(user_key, countries, visitor_languages)) for user_key in users)
        )

        model = LightFM(
            loss="warp",
            learning_rate=settings.learning_rate,
            no_components=32,
            random_state=42,
        )
        model.fit(
            interaction_matrix,
            item_features=item_features,
            user_features=user_features,
            sample_weight=sample_weights,
            epochs=settings.epochs,
            num_threads=settings.num_threads,
            verbose=False,
        )
        user_map, _user_feature_map, item_map, _item_feature_map = dataset.mapping()

        bundle = {
            "model": model,
            "user_map": user_map,
            "item_map": item_map,
            "item_features": item_features,
            "user_features": user_features,
            "item_ids": items,
            "interactions": interaction_matrix.tocsr(),
            "trained_at": _now(),
            "epochs": settings.epochs,
        }
        version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        bundle["model_version"] = version
        _MODEL_FILE.write_bytes(pickle.dumps(bundle))
        _CACHE["bundle"] = bundle
        _CACHE["loaded_at"] = time.time()
        counts = data_loader.counts()
        return write_status(
            status="ready",
            model_version=version,
            users_count=len(users),
            stories_count=len(items),
            interactions_count=len(interactions),
            duration_seconds=round(time.time() - started, 2),
            finished_at=_now(),
            database_counts=counts,
            error="",
        )
    except Exception as exc:
        return write_status(status="failed", error=str(exc)[:500], finished_at=_now())
    finally:
        _TRAIN_LOCK.release()


def _load_bundle() -> dict[str, Any] | None:
    if _CACHE["bundle"] is not None:
        return _CACHE["bundle"]
    if not _MODEL_FILE.exists():
        return None
    try:
        bundle = pickle.loads(_MODEL_FILE.read_bytes())
        if isinstance(bundle, dict) and bundle.get("model") is not None:
            _CACHE["bundle"] = bundle
            _CACHE["loaded_at"] = time.time()
            return bundle
    except Exception:
        return None
    return None


def recommend(
    user_key: str,
    *,
    country_code: str = "",
    language: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    bundle = _load_bundle()
    if not bundle:
        return {"items": [], "source": "unavailable", "detail": "Model not trained"}
    user_map = bundle.get("user_map") or {}
    if user_key not in user_map:
        # Cold-start: no per-user embedding exists for an unknown key.
        return {"items": [], "source": "cold_start", "detail": "Unknown user key"}
    item_map = bundle.get("item_map") or {}
    item_ids: list[int] = list(bundle.get("item_ids") or [])
    if not item_ids:
        return {"items": [], "source": "empty"}
    model = bundle["model"]
    try:
        user_index = int(user_map[user_key])
        n_items = int(bundle["item_features"].shape[0])
        scores = model.predict(
            user_index,
            np.arange(n_items),
            item_features=bundle["item_features"],
            user_features=bundle["user_features"],
        )
        interacted = bundle["interactions"].getrow(user_index).indices
        seen_internal = set(int(index) for index in interacted)
        reverse_items = {index: book_id for book_id, index in item_map.items()}
        ranked = sorted(
            (
                (float(scores[index]), int(book_id))
                for index, book_id in reverse_items.items()
                if index not in seen_internal and index < len(scores)
            ),
            reverse=True,
        )[: max(1, min(1000, int(limit)))]
        return {
            "items": [
                {"book_id": book_id, "score": round(score, 5)}
                for score, book_id in ranked
            ],
            "source": "lightfm",
            "model_version": bundle.get("model_version") or "",
        }
    except Exception as exc:
        return {"items": [], "source": "error", "detail": str(exc)[:300]}


def similar(book_id: int, limit: int = 40) -> dict[str, Any]:
    bundle = _load_bundle()
    if not bundle:
        return {"items": [], "source": "unavailable"}
    item_map = bundle.get("item_map") or {}
    if int(book_id) not in item_map:
        return {"items": [], "source": "unknown_item"}
    try:
        matrix = bundle["item_features"].tocsr()
        index = int(item_map[int(book_id)])
        target = matrix.getrow(index)
        norm = float(np.sqrt(target.multiply(target).sum()))
        if norm <= 0:
            return {"items": [], "source": "no_features"}
        scores = (matrix @ target.T).toarray().ravel() / (
            np.sqrt(np.asarray(matrix.multiply(matrix).sum(axis=1)).ravel()) * norm + 1e-9
        )
        reverse_items = {i: bid for bid, i in item_map.items()}
        ranked = sorted(
            ((float(scores[i]), bid) for i, bid in reverse_items.items() if i != index and i < len(scores)),
            reverse=True,
        )[: max(1, min(200, int(limit)))]
        return {
            "items": [{"book_id": bid, "score": round(score, 5)} for score, bid in ranked],
            "source": "item_features",
            "model_version": bundle.get("model_version") or "",
        }
    except Exception as exc:
        return {"items": [], "source": "error", "detail": str(exc)[:300]}


def status() -> dict[str, Any]:
    data = read_status()
    bundle = _load_bundle()
    data["model_loaded"] = bundle is not None
    if bundle:
        data["model_version"] = data.get("model_version") or bundle.get("model_version") or ""
        data["users_in_model"] = len(bundle.get("user_map") or {})
        data["stories_in_model"] = len(bundle.get("item_ids") or [])
    data["training"] = _TRAIN_LOCK.locked()
    data["minimums"] = {
        "interactions": settings.min_interactions,
        "users": settings.min_users,
        "items": settings.min_items,
    }
    return data
