from __future__ import annotations

from typing import Any


def assess_training_readiness(
    interactions: list[tuple[str, int, float]],
    *,
    min_interactions: int,
    min_users: int,
    min_items: int,
) -> dict[str, Any]:
    users = {user_key for user_key, _, _ in interactions}
    items = {book_id for _, book_id, _ in interactions}
    counts = {
        "interactions_count": len(interactions),
        "users_count": len(users),
        "interacted_items_count": len(items),
    }
    return {
        **counts,
        "ready": (
            counts["interactions_count"] >= min_interactions
            and counts["users_count"] >= min_users
            and counts["interacted_items_count"] >= min_items
        ),
    }
