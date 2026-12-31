#!/bin/sh
# Deploy to the Hetzner box: build the web app, copy the code, install the locked packages, restart. Server config lives in deploy/.
# Usage: ./deploy.sh        (TREG_TOKEN and GOOGLE_PLACES_API_KEY are set once by hand in ~/apps/real-reviews/.env on the server)
# The first deploy of v2 over v1 is ./deploy/cutover.sh: this script would delete the program the old service starts, so it refuses.
set -e
cd "$(dirname "$0")"
HOST=hetzner-agent
APP_DIR=apps/real-reviews
ssh "$HOST" "grep -q 'uvicorn hamsa_backend.app:app' /etc/systemd/system/real-reviews.service && grep -q 'location ^~ /api/job/' /etc/nginx/sites-available/reviews.pragnyalabs.com.conf" || {
  echo "Nothing was copied: the server's service or nginx site is not the v2 one yet (or the server did not answer). Run ./deploy/cutover.sh first."; exit 1; }
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
[ -f frontend/dist/index.html ] || { echo "frontend/dist is missing: the build made nothing."; exit 1; }
rsync -az --delete --exclude-from deploy/rsync-exclude ./ "$HOST:$APP_DIR/"
ssh "$HOST" "cd $APP_DIR && mkdir -p data && /home/agent/.local/bin/uv sync --frozen --no-dev && sudo systemctl restart real-reviews && sleep 2 && systemctl is-active real-reviews && curl -fsS http://127.0.0.1:8040/api/health"
