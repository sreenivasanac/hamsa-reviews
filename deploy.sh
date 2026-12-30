#!/bin/sh
# Deploy to the Hetzner box: build the web app, copy the code, install the locked packages, restart. Server config lives in deploy/.
# Usage: ./deploy.sh        (TREG_TOKEN and GOOGLE_PLACES_API_KEY are set once by hand in ~/apps/real-reviews/.env on the server)
set -e
cd "$(dirname "$0")"
HOST=hetzner-agent
APP_DIR=apps/real-reviews
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
[ -f frontend/dist/index.html ] || { echo "frontend/dist is missing: the build made nothing."; exit 1; }
rsync -az --delete --exclude data --exclude .env --exclude .git --exclude node_modules --exclude __pycache__ --exclude .venv --exclude .claude --exclude .t3 ./ "$HOST:$APP_DIR/"
ssh "$HOST" "cd $APP_DIR && mkdir -p data && /home/agent/.local/bin/uv sync --frozen --no-dev && sudo systemctl restart real-reviews && sleep 2 && systemctl is-active real-reviews && curl -fsS http://127.0.0.1:8040/api/health"
