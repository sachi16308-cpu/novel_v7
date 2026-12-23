#!/usr/bin/env python3
"""Train the home-feed click model (port of the reference recommender).

The reference ``Recommendation-system`` app served a pre-trained XGBoost
``.pkl`` that scored every (user, post) pair. This backend trains the same
user x item click model from its own behaviour tables, in pure Python, and
publishes it to ``reco_click_model`` where the API reads it.

Run it manually from the ``backend`` directory:

    python scripts/train_click_model.py

The API also retrains itself in the background (see
``click_model.maybe_train_async``); use this script for a nightly cron job and
set ``RECO_CLICK_MODEL_AUTO_TRAIN=false`` on the API to avoid double work.

Environment:
    DB_URL                     explicit SQLAlchemy URL (otherwise MYSQL_*)
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

LOGGER = logging.getLogger("click-model-train")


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


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from sqlalchemy import create_engine, text

    from app.services import click_model

    engine = create_engine(_database_url())

    def fetch_all(query: str, params: tuple = ()) -> list[dict]:
        sql, named = _bind(query, params)
        with engine.connect() as connection:
            result = connection.execute(text(sql), named)
            return [dict(row._mapping) for row in result]

    def execute_write(query: str, params: tuple = ()) -> None:
        sql, named = _bind(query, params)
        with engine.begin() as connection:
            connection.execute(text(sql), named)

    payload = click_model.train(fetch_all, execute_write, False, LOGGER)
    if not payload:
        print("No model published: not enough interaction data yet.")
        return 1
    print(
        "Published click model: samples={samples} positives={positives} "
        "auc={auc:.4f} log_loss={log_loss:.4f} version={version}".format(**payload)
    )
    print("Weights:", payload["weights"])
    return 0


def _bind(query: str, params: tuple) -> tuple[str, dict]:
    """Turn the backend's ``%s`` placeholders into SQLAlchemy named binds."""
    named = {f"p{index}": value for index, value in enumerate(params)}
    parts = query.split("%s")
    if len(parts) - 1 != len(params):
        raise ValueError(
            f"placeholder count mismatch: {len(parts) - 1} placeholders, {len(params)} params"
        )
    sql = parts[0]
    for index, tail in enumerate(parts[1:]):
        sql += f":p{index}" + tail
    return sql, named


if __name__ == "__main__":
    sys.exit(main())
