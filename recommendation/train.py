"""CLI training entry point: ``python train.py``.

The service also trains on a daily schedule and exposes ``POST /train`` for the
admin panel. This CLI is useful for the first manual run and for cron/systemd
timers on a non-Docker deployment.
"""
from __future__ import annotations

import json
import sys

from app import recommender


def main() -> int:
    result = recommender.train()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("status") in {"ready", "empty"} else 1


if __name__ == "__main__":
    sys.exit(main())
