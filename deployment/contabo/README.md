# Contabo preview deployment

This deployment sends the current working tree directly from Windows PowerShell
to the VPS using SCP and SSH. It does not require GitHub or a Git push.

## Current preview

- Website: `https://wingsaga.com/`
- Website alias: `https://www.wingsaga.com/`
- Admin panel: `https://wingsaga.com/admin/`
- API health: `https://wingsaga.com/api/health?include_counts=true`
- SSH: `ssh -i "$env:USERPROFILE\.ssh\id_ed25519_contabo_novelhub" novelhub@144.91.102.11`

The domain uses a Let's Encrypt certificate for `wingsaga.com` and
`www.wingsaga.com`. A daily systemd timer renews certificates, validates the
Nginx configuration, and reloads Nginx. TLS 1.2 and 1.3 are enabled. The IP
address remains available with its existing certificate.
Generated application credentials and the rotated root password are stored in
the restricted local file `C:\Users\lakay\.ssh\novelhub-contabo.env`.

### Firebase push notifications

The Android `google-services.json` configures the app to receive FCM; it does
not authorize the backend to send messages. To enable server-triggered pushes,
set `FIREBASE_SERVICE_ACCOUNT_JSON` in the VPS-only
`/opt/novelhub/deployment/contabo/.env` to the Firebase Admin service-account
JSON for the same Firebase project, then restart the backend. Never commit or
copy the Admin private key into the Flutter app or repository. If this setting
is blank, notification preferences and push triggers are deployed, but the
backend cannot deliver FCM messages.

### Story cover handling

The signed-in story setup flow generates a title-and-author cover when an author
does not upload one. Writer cover uploads are converted to WebP and resized to
at most 1600 × 2400 pixels through the existing authenticated media endpoint.
Book cards request cached WebP variants from the existing media route; source
images remain in the existing MySQL media storage.

## Deploy later local changes

From the repository root in PowerShell, run:

```powershell
Set-Location C:\lakmal_code\novel_v7
.\deployment\contabo\deploy.ps1
```

The script builds both frontends, packages backend source, SQL migrations,
uploads, story images, and the LightFM recommendation service, transfers the
archive over SCP, and runs Docker Compose on the VPS. Local `.env` files, local database files, `node_modules`,
and Flutter build caches are not uploaded. VPS secrets remain in
`/opt/novelhub/deployment/contabo/.env`.

Build an Android preview APK that points to the domain:

```powershell
.\deployment\contabo\build-preview-apk.ps1
```

The arm64 debug APK is written to
`build\app\outputs\flutter-apk\app-arm64-v8a-debug.apk`.
The current client preview APK is available at
`https://wingsaga.com/downloads/novelhub-preview-arm64-debug.apk`.

## Signed Android release APK

Create a directly distributable universal release APK from the repository root.
It includes ARMv7, arm64, and x86_64 native libraries, so users do not need to
choose a device-specific APK:

```powershell
.\deployment\contabo\build-release-apk.ps1
```

The script creates a release signing key on first use and saves it, along with
a Windows-account-encrypted password, under
`%LOCALAPPDATA%\Wingsaga\android-release`. Back up `wingsaga-release.p12`
securely; future APK updates must use the same key. The APK is copied into
`website\public\downloads\wingsaga-android-universal-release.apk` so the
existing Contabo deployment script includes it in the next website deploy.
Publish it at `https://wingsaga.com/downloads/wingsaga-android-universal-release.apk` by
running `.\deployment\contabo\deploy.ps1`.

The release keeps the existing Android application ID. Existing preview
installations signed with the Android debug key must be uninstalled before
installing this privately signed release APK. This creates a signed APK for
direct download; Google Play publication requires a Play Console release and
Android App Bundle. Register the release certificate SHA-1 printed by the
build script with the Android OAuth client for this application ID before
relying on Google Sign-In in the release build.

## Runtime commands

Run these over SSH from the VPS:

```bash
cd /opt/novelhub/deployment/contabo
sudo docker compose --env-file .env ps
sudo docker compose --env-file .env logs --tail=100 backend
sudo docker compose --env-file .env restart backend
```

MySQL and FastAPI are private to the Docker network. Nginx is the only web
container published to the host. Database and uploaded media persist in Docker
volumes. Container logs use Docker's `json-file` driver, capped at 10 MB per
file and three files per container. The volumes are persistence, not backups;
no automated off-host database or media backup is configured. The first startup
creates a fresh MySQL database and seeds demo content; it does not import the
Windows database.

## HTTPS and APK

The `build-preview-apk.ps1` script builds the arm64 debug APK with the HTTPS
API URL. It is for testing and is not a signed Play Store release. A domain can
be connected later; the IP certificate keeps this preview encrypted meanwhile.

## Recommendation service (country-aware + personalization)

The stack includes an internal `recommendation` container (FastAPI + LightFM).
It is not published to the host and is reachable only at
`http://recommendation:8100` on the Docker network. The backend uses it for
personalised LightFM scores; if the container is stopped or still training, the
backend automatically falls back to the heuristic country/language ranking and
the homepage keeps working.

Story-page views and chapter reading activity are recorded as recommendation
signals alongside searches, likes, library saves, and completions. For returning
accounts with enough overlapping story activity, the existing "Readers Like
You" shelf uses similar-reader interactions; new or sparse accounts keep the
regional, genre, and language fallback without changing the homepage sections.

Fresh accounts start with English-only recommendations. Readers with a
meaningful non-English search or story-view history receive 60% English recommendations;
the remaining 40% is divided among their active non-English languages
proportionally to their search and reading weights. Search counts persist per
term, and their contribution decays with a fourteen-day half-life so recent and
frequent searches gain influence while older interests taper off. The complete
home feed applies this mix to every story shelf, including topic-filtered
shelves. The backend interleaves the already-selected language groups inside
each shelf while preserving each book and its within-language ranking; web and
Flutter render that same order. Only verified language metadata counts toward
these quotas; blank or unknown language values are not treated as English. A
shelf reports its quota
shortage in the feed response rather than filling an English slot with another
language.
Each home shelf targets 15 books, stories do not repeat between shelves, and a
topic shelf falls back only to matching genres or completion status when its
curated tags are sparse. Startup seeds 200 additional Sinhala stories with
complete writer metadata, three tags, 4-6 chapters and distinct Unsplash
covers. `AUTO_RUN_HOME_CATALOG_SEED` is enabled alongside the additive SQL
migrations and idempotent recommendation/content seeds in the Contabo Compose
configuration.
The Contabo backend runs reviewed additive SQL migrations and idempotent
recommendation/content seeds on startup (`AUTO_RUN_DB_MIGRATIONS` and
`AUTO_RUN_RECOMMENDATION_SEED` are enabled in Compose). The recommendation seed
includes 16 original sample stories per language, including Tamil, to give
language/topic shelves a usable starting catalogue. Destructive setup/reset
scripts are deliberately excluded from automatic execution.
Recommendation feed refreshes include a generation ID and stable session ID.
For signed-in readers, served stories are recorded for refresh deduplication;
anonymous exposure history is stored only when personalization consent is
enabled. The backend progressively relaxes older exposure exclusions if the
eligible catalogue is too small, and both the website and Flutter render the
same backend-selected story order.

Add these to `/opt/novelhub/deployment/contabo/.env` on the VPS (see
`.env.example`), then deploy or restart:

```
RECOMMENDATION_SERVICE_TOKEN=<long random value>
RECOMMENDATION_TRAIN_HOUR_UTC=3
LIGHTFM_EPOCHS=24
LIGHTFM_THREADS=2
ENABLE_TRAINING_SCHEDULER=true
```

Useful commands:

```bash
cd /opt/novelhub/deployment/contabo
sudo docker compose --env-file .env ps
sudo docker compose --env-file .env logs --tail=100 recommendation
sudo docker compose --env-file .env restart recommendation backend
# Verify LightFM/Python compatibility inside the image before relying on it:
sudo docker compose --env-file .env run --rm recommendation \
  python -c "import lightfm, numpy, scipy; print(lightfm.__version__, numpy.__version__, scipy.__version__)"
```

The first container start trains in the background; later runs retrain daily.
Admins can also open **Recommendations** in the admin panel to edit country
language mixes, ranking weights, section visibility, and to start a retrain.
Model files persist in the `recommendation_models` Docker volume.

### Optional local Ollama taste profile

The same internal recommendation service can expand a reader's recent genres,
tags and searches into related interests using a small **self-hosted Ollama**
model. It is a re-ranking hint on top of LightFM and the country/language
ranking, not a replacement, and it never uses a paid API.

- The `ollama` container is private to the Docker network (`11434` is not
  published to the host).
- `ollama-pull` pulls `OLLAMA_MODEL` (default `qwen2.5:1.5b`, about 1 GB) once
  after a deploy; `docker compose logs ollama-pull` shows progress.
- The recommendation service warms the model at startup and computes new
  reader profiles on a background thread. A homepage request never waits for
  the model, and if Ollama is stopped the feed keeps using LightFM plus the
  heuristic ranking.

Useful commands:

```bash
cd /opt/novelhub/deployment/contabo
sudo docker compose --env-file .env exec ollama ollama list
sudo docker compose --env-file .env logs --tail=100 ollama
sudo docker compose --env-file .env exec recommendation \
  curl -fsS http://127.0.0.1:8100/health
sudo docker compose --env-file .env restart recommendation
```

Set `OLLAMA_ENABLED=false` to disable the expansion if the VPS is short on
memory; no website restart is needed beyond restarting `recommendation`.

Visitors get a first-party, signed `ws_visitor_id` cookie and a **Privacy
choices** panel (also linked in the footer). They can accept personalized
recommendations, choose essential-only, or change their country and preferred
story language at any time. Anonymous analytics and behavioral personalization
default to off until accepted; regional and language shelves remain available.
Withdrawing consent stops new anonymous search/reading signals and excludes
opted-out visitor history from personalized ranking and model training. The
homepage shows up to three configured language shelves (for example Sinhala,
English and Tamil for Sri Lanka when matching stories exist) plus a *Popular
Among Readers Like You* shelf.

Rollback: stop the recommendation service
(`sudo docker compose --env-file .env stop recommendation`). The backend falls
back to the heuristic ranking immediately; no website restart is required.

### Recommendation API surface

All routes are served by the `backend` container and are private to the Docker
network (they are proxied publicly under `/api/`). Every route degrades to an
empty payload instead of failing the page.

| Route | Purpose |
| --- | --- |
| `GET /api/home/feed` | Full ranked home feed: hero + every available language- and topic-aware shelf. |
| `GET /api/recommendations/home` | Alias of the home feed for integrations that follow the recommendation contract. |
| `GET /api/recommendations/sections` | Shelf list only (used by the website and the Flutter app). |
| `GET /api/recommendations/personalized` | Flat personalised list with `personalized` / `fallback` flags and a reason string. |
| `GET /api/recommendations/trending` | Recent-engagement velocity shelf, country-first then global. |
| `GET /api/stories/{id}/similar` | Similar published stories from genres, tags, language and co-reads. |
| `POST /api/events/track` | Unified behaviour intake: `search`, `story_view`, `reading_duration`, `library_add`, `like`, `story_complete`, `genre_interaction`, `language_interaction`. |
| `POST /api/recommendations/event` | Impression / click events for a rendered shelf. |
| `POST /api/reading-events` | Signed-in reading signals (chapter reads, completion, ratings). |
| `GET/PUT /api/visitor/preferences` | Anonymous consent, country and story-language choice. |
| `POST /api/visitor/init` | Create the signed `ws_visitor_id` cookie. |
| `POST /api/visitor/merge` | Copy guest signals to the account after sign-in. |

`POST /api/events/track` is the only route an external client needs for
behaviour tracking. It accepts either the authenticated account or the
`ws_visitor_id` cookie, ignores raw IPs and other PII, drops bursts (one
`reading_duration` per story/chapter every 10 s, one view per story per minute)
and requires analytics consent for anonymous callers. `language_interaction`
redirects callers to `PUT /api/visitor/preferences` because language lives on
the visitor profile rather than the event tables.

### Verify the recommendation stack after a deploy

The packaged `verify-recommendations.sh` checks container state, the LightFM
service, the backend, every recommendation endpoint, behaviour tracking and the
persisted model directory:

```bash
cd /opt/novelhub/deployment/contabo
bash verify-recommendations.sh
```

A successful run ends with `All recommendation checks passed.` A failure prints
the relevant logs command. The first start after a deploy trains in the
background, so `/api/recommendations/personalized` fills with model scores once
training finishes; until then the heuristic ranking serves the shelves.
