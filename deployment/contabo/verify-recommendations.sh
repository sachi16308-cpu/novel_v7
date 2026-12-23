#!/usr/bin/env bash
# Verify the recommendation stack on the Contabo VPS after a deploy.
#
# Usage (on the VPS):
#   cd /opt/novelhub/deployment/contabo
#   bash verify-recommendations.sh
#
# Every check runs inside the Docker network; nothing is published to the host.
set -uo pipefail
cd "$(dirname "$0")" || exit 1

DC=(sudo docker compose --env-file .env)
fail=0

step() { printf '\n== %s ==\n' "$1"; }
check() {
  local label="$1"
  shift
  if "$@" >/tmp/reco-check.out 2>/tmp/reco-check.err; then
    head -c 500 /tmp/reco-check.out
    printf '\n[ok] %s\n' "$label"
  else
    printf '[FAIL] %s\n' "$label"
    head -c 500 /tmp/reco-check.err
    fail=1
  fi
}

step "containers"
"${DC[@]}" ps || fail=1

step "recommendation service health"
check "recommendation /health" \
  "${DC[@]}" exec -T recommendation curl -fsS http://127.0.0.1:8100/health

step "backend health"
check "backend /api/health" \
  "${DC[@]}" exec -T recommendation curl -fsS http://backend:8000/api/health

step "recommendation API (home feed, guest)"
check "GET /api/recommendations/home" \
  "${DC[@]}" exec -T recommendation curl -fsS http://backend:8000/api/recommendations/home

step "recommendation API (trending)"
check "GET /api/recommendations/trending" \
  "${DC[@]}" exec -T recommendation curl -fsS http://backend:8000/api/recommendations/trending

step "recommendation API (personalized)"
check "GET /api/recommendations/personalized" \
  "${DC[@]}" exec -T recommendation curl -fsS http://backend:8000/api/recommendations/personalized

step "behaviour tracking"
check "POST /api/events/track" \
  "${DC[@]}" exec -T recommendation curl -fsS -X POST \
  -H "Content-Type: application/json" \
  -d '{"event_type":"story_view","book_id":1}' \
  http://backend:8000/api/events/track

step "LightFM model state"
check "model directory" \
  "${DC[@]}" exec -T recommendation ls -la /app/models

printf '\n===== summary =====\n'
if [ "$fail" -eq 0 ]; then
  echo "All recommendation checks passed."
else
  echo "Some checks failed. Inspect:"
  echo "  sudo docker compose --env-file .env logs --tail=200 recommendation"
  echo "  sudo docker compose --env-file .env logs --tail=200 backend"
fi
exit "$fail"
