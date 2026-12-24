# Backend hosting and database setup

## Supported database

**MySQL only.** The runtime rejects `DB_TYPE=sqlite`, and its active connection factory only opens MySQL connections. Older SQLite migration branches are not an operational SQLite adapter.

Configure a reachable MySQL database with `DB_TYPE=mysql` and the `MYSQL_*` variables. The backend must be able to open an outbound connection to it.

---

## Hugging Face Spaces (what changed)

As of 2026, **creating Gradio/Docker Spaces needs a paid plan** (PRO ~$9/mo).
Static Spaces stay free, but our FastAPI backend needs Docker → **not free anymore**.
If you already have an old Space running, it may keep working until you rebuild.

---

## Hosting requirements

| Part | Requirement |
|------|-------------|
| Backend | FastAPI-compatible host |
| Database | MySQL reachable from the backend; configure `DB_TYPE=mysql` and `MYSQL_*` variables |
| Flutter | Set `API_BASE_URL` to the deployed backend URL |

The current backend does not support PostgreSQL or SQLite as a drop-in database.

---

## Local MySQL

`backend/.env` or `.env.local`:

```env
DB_TYPE=mysql
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=<your-mysql-user>
MYSQL_PASSWORD=<your-mysql-password>
MYSQL_DATABASE=novel_app_db
UPLOAD_DIR=./uploads
JWT_SECRET=<long-random-string>
ADMIN_USERNAME=<admin-username>
ADMIN_PASSWORD=<strong-password>
```

```bat
cd backend
.venv\Scripts\activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Flutter:

```bat
flutter run --dart-define=API_BASE_URL=http://192.168.x.x:8000
```

---

## Live deployment

### 1. Create account
https://render.com — sign up with GitHub. **No credit card** for free tier.

### 2. New Web Service
- Connect repo: `tiklaka00-hub/novel_mobile_app`
- Root directory: `backend`
- Runtime: **Docker** (uses `backend/Dockerfile`)  
  **or** Python: Build `pip install -r requirements.txt`  
  Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`

If using **Python** (not Docker), set start command:

```
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

### 3. Environment variables (Render → Environment)

```
DB_TYPE=mysql
MYSQL_HOST=<mysql-host>
MYSQL_PORT=3306
MYSQL_USER=<mysql-user>
MYSQL_PASSWORD=<mysql-password>
MYSQL_DATABASE=<mysql-database>
UPLOAD_DIR=./uploads
JWT_SECRET=<long-random-string>
ADMIN_USERNAME=<admin-username>
ADMIN_PASSWORD=<strong-password>
```

### 4. Important free-tier limits
- Service **sleeps after ~15 minutes** with no traffic.
- First request after sleep can take **30–60 seconds** (cold start).
- Disk is **ephemeral**: uploads can reset on redeploy. Keep durable story data in MySQL.

### 5. After deploy
API URL looks like:

```
https://novel-mobile-app-xxxx.onrender.com
```

Test: open that URL in a browser → should return backend health JSON.

### 6. Flutter → live API

Debug:

```bat
flutter run --dart-define=API_BASE_URL=https://YOUR-SERVICE.onrender.com
```

Release: update production fallback in `lib/data/services/api_service.dart`:

```dart
static const String _productionApiBaseUrl =
    'https://YOUR-SERVICE.onrender.com';
```

---

## Startup database scripts

FastAPI startup runs the reviewed compatibility migrations and numbered additive DDL scripts when `AUTO_RUN_DB_MIGRATIONS` is enabled (default `true`). On an empty database it also runs the configured `MYSQL_INIT_SQL` schema seed (`setup_railway.sql` by default) and idempotent seed routines. `AUTO_RUN_INKITT_SEED` defaults to `true`.

The reset `setup.sql` / `setup_v2.sql`, account-unlock SQL, and stale-cover repair SQL are intentionally not auto-run: they reset or rewrite existing data. Run those manually only when specifically intended.

---

## Same code, local + live

| Setting | Local | Hosted |
|---------|-------|-------------|
| `DB_TYPE` | `mysql` | `mysql` |
| App code | same | same |
| Port | 8000 | `$PORT` / 7860 in Docker |
| Database | configured MySQL | configured MySQL |

Reading lists, bootstrap, and seeds use the configured MySQL database; uploads use the configured storage path.

---

## Git status check

If your PC is clean:

```bat
git status
git pull origin main
```

You should see: **up to date with origin/main**, working tree clean.
