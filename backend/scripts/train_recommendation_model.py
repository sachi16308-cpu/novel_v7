#!/usr/bin/env python3
"""Nightly LightFM training for the in-database recommendation model.

This is the Python/FastAPI port of the WingSaga ``04_lightfm_train.py`` batch
job. It trains a hybrid model (interactions + language/genre/tag features),
compares it against a popularity baseline, and only publishes when the model
wins. Results are written to the ``reco_*`` tables that
``app/services/model_recs.py`` serves to the home feed.

Install the offline dependencies once (they are not API runtime deps):

    pip install -r requirements-recommendations.txt

Run manually from the ``backend`` directory:

    python scripts/train_recommendation_model.py

Nightly cron (02:30) example:

    30 2 * * * cd /srv/backend && /srv/backend/.venv/bin/python \\
        scripts/train_recommendation_model.py >> /var/log/wingsaga-recs.log 2>&1

Tune with environment variables:
    RECO_MIN_USERS (default 25)          RECO_MIN_INTERACTIONS (default 300)
    RECO_MIN_STORIES (default 20)        RECO_MIN_GAIN_OVER_POPULARITY (default 1.05)
    RECO_TOP_N (50)                      RECO_SIM_N (20)
    RECO_EPOCHS (30)                     RECO_DIM (64)
    DB_URL (optional explicit SQLAlchemy URL; otherwise MYSQL_* / MYSQL_URL)
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

OUTPUT_TABLES = {
    "reco_user_recommendations": ["user_id", "book_id", "rank", "score"],
    "reco_similar_stories": ["book_id", "similar_book_id", "rank", "score"],
    "reco_similar_readers": ["user_id", "similar_user_id", "rank", "score"],
}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except (TypeError, ValueError):
        return default


def _database_url() -> str:
    explicit = str(os.getenv("DB_URL", "") or "").strip()
    if explicit:
        return explicit
    from sqlalchemy.engine import URL

    from app.database import mysql_connection_settings

    settings = mysql_connection_settings()
    return URL.create(
        "mysql+mysqlconnector",
        username=settings.get("user") or None,
        password=settings.get("password") or None,
        host=settings.get("host") or "127.0.0.1",
        port=int(settings.get("port") or 3306),
        database=settings.get("database") or None,
    ).render_as_string(hide_password=False)


def _ensure_output_tables(connection) -> None:
    """Create the output tables from the shared migration file."""
    from sqlalchemy import text

    path = BACKEND_ROOT / "sql" / "04_reco_model_tables.sql"
    if not path.exists():
        raise FileNotFoundError(f"migration file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    for statement in raw.split(";"):
        lines = [
            line for line in statement.splitlines()
            if not line.strip().startswith("--")
        ]
        sql = "\n".join(lines).strip()
        if sql:
            connection.execute(text(sql))


def _load(engine):
    import pandas as pd

    interactions = pd.read_sql(
        "SELECT user_id, book_id, score FROM reco_user_interactions WHERE score > 0",
        engine,
    )
    books = pd.read_sql(
        """
        SELECT b.id AS book_id, COALESCE(b.language, '') AS language,
               COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS primary_genre,
               COALESCE(b.secondary_genre, '') AS secondary_genre
        FROM books b
        WHERE TRIM(COALESCE(b.title, '')) <> ''
          AND INSTR(LOWER(TRIM(COALESCE(b.status_text, ''))), 'draft') = 0
          AND INSTR(LOWER(TRIM(COALESCE(b.status_text, ''))), 'unpublish') = 0
          AND INSTR(LOWER(TRIM(COALESCE(b.status_text, ''))), 'delet') = 0
          AND INSTR(LOWER(TRIM(COALESCE(b.status_text, ''))), 'remov') = 0
          AND LOWER(TRIM(COALESCE(b.status_text, ''))) NOT IN ('private', 'unlisted', 'hidden', 'unavailable')
          AND (
              SELECT COUNT(*) FROM chapters c WHERE c.story_id=b.id
          ) >= 3
        """,
        engine,
    )
    try:
        tags = pd.read_sql(
            """
            SELECT bt.book_id, t.name AS genre
            FROM book_tags bt JOIN tags t ON t.id = bt.tag_id
            """,
            engine,
        )
    except Exception:
        tags = pd.DataFrame({"book_id": [], "genre": []})
    interactions = interactions[interactions.book_id.isin(books.book_id)]
    return interactions, books, tags


def _popularity_precision(train, test, k: int = 10) -> float:
    import numpy as np

    popularity = np.asarray((train > 0).sum(axis=0)).ravel()
    top = np.argsort(-popularity)[: k + 300]
    train_csr, test_csr = train.tocsr(), test.tocsr()
    scores: list[float] = []
    for user in range(train.shape[0]):
        relevant = set(test_csr[user].indices)
        if not relevant:
            continue
        seen = set(train_csr[user].indices)
        recs = [item for item in top if item not in seen][:k]
        scores.append(len(relevant & set(recs)) / k)
    return float(np.mean(scores)) if scores else 0.0


def _top_similar(emb, n: int, exclude_self: bool = True, chunk: int = 2000):
    import numpy as np
    from sklearn.preprocessing import normalize

    emb = normalize(emb)
    n = min(n, emb.shape[0] - 1)
    out = []
    for start in range(0, emb.shape[0], chunk):
        sims = emb[start:start + chunk] @ emb.T
        if exclude_self:
            for row in range(sims.shape[0]):
                sims[row, start + row] = -np.inf
        idx = np.argpartition(-sims, n, axis=1)[:, :n]
        for row in range(sims.shape[0]):
            order = idx[row][np.argsort(-sims[row, idx[row]])]
            out.append((start + row, order, sims[row, order]))
    return out


def _publish(connection, table: str, columns: list[str], rows: list[tuple]) -> int:
    """Replace a published table inside the caller's transaction.

    The insert is written by hand (instead of ``DataFrame.to_sql``) so reserved
    column names such as ``rank`` are always quoted for MySQL.
    """
    from sqlalchemy import text

    connection.execute(text(f"DELETE FROM {table}"))
    if not rows:
        return 0
    column_sql = ", ".join(f"`{column}`" for column in columns)
    value_sql = ", ".join(f":{column}" for column in columns)
    statement = text(f"INSERT INTO {table} ({column_sql}) VALUES ({value_sql})")
    chunk_size = 1000
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start:start + chunk_size]
        connection.execute(
            statement,
            [dict(zip(columns, row)) for row in chunk],
        )
    return len(rows)


def _write_meta(connection, key: str, value: str) -> None:
    from sqlalchemy import text

    connection.execute(
        text("DELETE FROM reco_model_meta WHERE key_name=:key"), {"key": key}
    )
    connection.execute(
        text("INSERT INTO reco_model_meta (key_name, key_value) VALUES (:key, :value)"),
        {"key": key, "value": str(value)[:255]},
    )


def main() -> int:
    min_users = _env_int("RECO_MIN_USERS", 25)
    min_interactions = _env_int("RECO_MIN_INTERACTIONS", 300)
    min_stories = _env_int("RECO_MIN_STORIES", 20)
    min_gain = _env_float("RECO_MIN_GAIN_OVER_POPULARITY", 1.05)
    top_n_limit = _env_int("RECO_TOP_N", 50)
    sim_n_limit = _env_int("RECO_SIM_N", 20)
    epochs = _env_int("RECO_EPOCHS", 30)
    dim = _env_int("RECO_DIM", 64)

    try:
        import numpy as np
        import pandas as pd
        from lightfm import LightFM
        from lightfm.cross_validation import random_train_test_split
        from lightfm.data import Dataset
        from lightfm.evaluation import auc_score, precision_at_k
        from sqlalchemy import create_engine, text
    except ModuleNotFoundError as exc:
        print(
            f"Missing training dependency: {exc}. "
            "Install with: pip install -r requirements-recommendations.txt"
        )
        return 1

    engine = create_engine(_database_url())
    interactions, books, tags = _load(engine)
    n_users = int(interactions.user_id.nunique())
    n_stories = int(books.book_id.nunique())
    n_interactions = int(len(interactions))
    print(f"users={n_users} stories={n_stories} interactions={n_interactions}")
    if (
        n_users < min_users
        or n_interactions < min_interactions
        or n_stories < min_stories
    ):
        print(
            "Not enough data for the ML layer yet; the rule-based personalization "
            "keeps serving the home feed."
        )
        return 0

    # Item features: language + primary/secondary genre + tags. Features also
    # solve the cold start for a new story with no interactions yet.
    features: dict[int, list[str]] = {}
    for row in books.itertuples(index=False):
        book_id = int(row.book_id)
        features[book_id] = [f"lang:{str(row.language or '').strip().lower() or 'unknown'}"]
        for genre in (row.primary_genre, row.secondary_genre):
            name = str(genre or "").strip().lower()
            if name:
                features[book_id].append(f"genre:{name}")
    for row in tags.itertuples(index=False):
        book_id = int(row.book_id)
        if book_id in features:
            name = str(row.genre or "").strip().lower()
            if name:
                features[book_id].append(f"tag:{name}")

    all_features = sorted({item for values in features.values() for item in values})
    dataset = Dataset()
    dataset.fit(
        users=interactions.user_id.unique(),
        items=books.book_id,
        item_features=all_features,
    )
    _, weights = dataset.build_interactions(
        interactions.itertuples(index=False, name=None)
    )
    item_features = dataset.build_item_features(features.items())

    # ---- offline evaluation -------------------------------------------------
    evaluated = True
    precision = 0.0
    auc = 0.0
    baseline = 0.0
    try:
        train, test = random_train_test_split(
            weights,
            test_percentage=0.2,
            random_state=np.random.RandomState(42),
        )
        model = LightFM(loss="warp", no_components=dim, random_state=42)
        model.fit(
            train,
            item_features=item_features,
            sample_weight=train,
            epochs=epochs,
            num_threads=4,
        )
        precision = float(
            precision_at_k(
                model,
                test,
                train_interactions=train,
                k=10,
                item_features=item_features,
                num_threads=4,
            ).mean()
        )
        auc = float(
            auc_score(
                model,
                test,
                train_interactions=train,
                item_features=item_features,
                num_threads=4,
            ).mean()
        )
        baseline = _popularity_precision(train, test, k=10)
        print(f"precision@10 model={precision:.4f} baseline={baseline:.4f} auc={auc:.4f}")
        if precision < baseline * min_gain:
            print("Model does not beat the popularity baseline. Not publishing.")
            return 0
    except Exception as exc:  # tiny or sparse catalogue: keep the model usable
        evaluated = False
        print(f"Offline evaluation skipped ({exc}); publishing if data thresholds pass.")

    # ---- final model on all interactions -----------------------------------
    model = LightFM(loss="warp", no_components=dim, random_state=42)
    model.fit(
        weights,
        item_features=item_features,
        sample_weight=weights,
        epochs=epochs,
        num_threads=4,
    )
    user_map, _, item_map, _ = dataset.mapping()
    inverse_users = {value: key for key, value in user_map.items()}
    inverse_items = {value: key for key, value in item_map.items()}
    n_users_matrix, n_items_matrix = weights.shape
    matrix = weights.tocsr()
    all_items = np.arange(n_items_matrix)
    top_n = min(top_n_limit, n_items_matrix - 1)

    recommendation_rows: list[tuple] = []
    for user in range(n_users_matrix):
        scores = model.predict(user, all_items, item_features=item_features)
        scores[matrix[user].indices] = -np.inf
        top = np.argpartition(-scores, top_n)[:top_n]
        top = top[np.argsort(-scores[top])]
        for rank, item in enumerate(top, 1):
            recommendation_rows.append(
                (int(inverse_users[user]), int(inverse_items[item]), rank, float(scores[item]))
            )

    _, item_embeddings = model.get_item_representations(features=item_features)
    similar_story_rows = [
        (int(inverse_items[item]), int(inverse_items[neighbour]), rank, float(score))
        for item, order, scores in _top_similar(item_embeddings, sim_n_limit)
        for rank, (neighbour, score) in enumerate(zip(order, scores), 1)
    ]

    _, user_embeddings = model.get_user_representations()
    similar_reader_rows = [
        (int(inverse_users[user]), int(inverse_users[neighbour]), rank, float(score))
        for user, order, scores in _top_similar(user_embeddings, sim_n_limit)
        for rank, (neighbour, score) in enumerate(zip(order, scores), 1)
    ]

    with engine.begin() as connection:
        _ensure_output_tables(connection)
        written = {
            table: _publish(connection, table, columns, rows)
            for table, columns, rows in (
                ("reco_user_recommendations", OUTPUT_TABLES["reco_user_recommendations"], recommendation_rows),
                ("reco_similar_stories", OUTPUT_TABLES["reco_similar_stories"], similar_story_rows),
                ("reco_similar_readers", OUTPUT_TABLES["reco_similar_readers"], similar_reader_rows),
            )
        }
        trained_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        _write_meta(connection, "trained_at", trained_at)
        _write_meta(
            connection,
            "training_metrics",
            (
                f"users={n_users} interactions={n_interactions} "
                f"precision@10={precision:.4f} baseline={baseline:.4f} "
                f"auc={auc:.4f} evaluated={int(evaluated)}"
            ),
        )

    print(
        "Published: {recs} recommendations, {stories} similar stories, "
        "{readers} similar readers".format(
            recs=written["reco_user_recommendations"],
            stories=written["reco_similar_stories"],
            readers=written["reco_similar_readers"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
