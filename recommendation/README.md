# Wingsaga Recommendation Service

Internal FastAPI + LightFM service that ranks stories for the Wingsaga homepage.
It is **not** public: the main backend reaches it over localhost or the private
Docker network and sends a shared `X-Internal-Token`.

## What it does

- Reads existing interactions (chapter reads, library, likes, reviews, anonymous
  visitor reads) from the existing MySQL/SQLite database. No new database.
- Builds a hybrid LightFM model using story metadata (genre, language, hashtags)
  and user country/language features, so new stories and new readers can still
  be scored.
- Anonymous reading/search signals and LightFM visitor features are disabled
  until the visitor opts in; country and language shelves still work without
  behavioral personalization. Opted-out visitor events are excluded from
  training and regional ranking.
- The main backend excludes hidden/private stories and stories by authors a
  signed-in reader has blocked, including when it uses its safe fallback.
- Saves a versioned model in `models/` and retrains daily at 03:15 UTC by default.
- Exposes a regional popularity ranking that works without any trained model.

If the service is down, the Wingsaga backend automatically falls back to its
heuristic country-aware ranking; the homepage never breaks.

The website and Flutter home feed both consume
`GET /api/recommendations/sections`; the app combines the returned shelves into
its existing recommendation rail and retains the legacy endpoint as a fallback.

For signed-in Flutter readers, the recommendation request is refreshed after
session restoration or sign-in so the guest feed cannot replace their account
ranking. It uses `GET /api/me/home/recommendations`, which deliberately omits
country-specific ranking for the signed-in homepage. Cold-start readers receive
a genre-balanced, globally popular English shelf; saved favourite genres and
languages inferred from reading activity shape later feeds. Recommendation
impressions/clicks and chapter progress, active reading time, and completions
are recorded in the existing MySQL database through
`/api/recommendations/event` and `/api/reading-events`. Guest signals are merged
into the signed-in profile after authentication. LightFM is used only when its
configured service has enough interaction data to train; otherwise the
heuristic ranking stays active.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | container health (no token) |
| GET | `/status` | model version, counts, DB counts |
| POST | `/train` | start a background retrain |
| POST | `/recommend` | `{user_key, country_code, language, limit}` |
| POST | `/similar` | `{book_id, limit}` |
| POST | `/interests` | related genres/tags from local Ollama (empty if disabled) |
| GET | `/regional` | `?country_code=LK&language=sinhala&limit=20` |
| GET | `/metrics` | model + database counters |

`user_key` is `u<user_id>` for signed-in readers and `v<visitor_id>` for
anonymous visitors, matching how the backend records events.

## Local run

```bash
cd recommendation
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# point SQLITE_PATH at ../backend/novel_app.db for a local SQLite run
python train.py                     # first manual training
uvicorn app.main:app --host 127.0.0.1 --port 8100
```

Then set on the main backend:

```
RECOMMENDATION_SERVICE_URL=http://127.0.0.1:8100
RECOMMENDATION_SERVICE_TOKEN=<same token>
```

## Docker

```bash
docker build -t wingsaga-recommendation .
docker run --rm -p 127.0.0.1:8100:8100 --env-file .env wingsaga-recommendation
```

On the Contabo VPS this is started by `deployment/contabo/compose.yml`; see that
folder's README for the deployment procedure.

## Optional local Ollama taste profile

Set `OLLAMA_ENABLED=true`, `OLLAMA_BASE_URL` (for example
`http://ollama:11434`) and a small `OLLAMA_MODEL` such as `qwen2.5:1.5b` to let
the service expand a reader's recent genres/tags/searches into related
interests. The extension is cached per signal fingerprint and computed on a
background thread for cache misses, so the homepage never waits for the model.
If Ollama is stopped or the model is missing, `/interests` returns empty lists
and ranking continues with LightFM plus the regional heuristic.

`GET /health` intentionally does not probe Ollama (it must stay fast for the
main backend); `GET /status` reports the Ollama state and model presence.

## Compatibility note

LightFM builds a native extension. Use Python 3.11 (the supplied Docker image
does) and the pinned `numpy==1.26.4` / `scipy==1.11.4`. Verify on the VPS with
`docker compose run --rm recommendation python -c "import lightfm; print(lightfm.__version__)"`
before relying on ML scores; the regional/heuristic path works regardless.

## Model quality

Do not assume improvement. The admin panel's recommendation analytics records
impressions, clicks and reading events so precision/recall/coverage can be
compared against the heuristic baseline after enough real traffic.
