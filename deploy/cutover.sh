#!/bin/sh
# The one switch from v1 to v2 on the server. Usage: ./deploy/cutover.sh SEED_DIR
# SEED_DIR holds the first briefs: a stopped local server's data folder, with hamsa.db (WAL checkpointed) and photos/.
# Its businesses must all be in deploy/showcase.txt, the approved list.
# v2 is copied beside v1, started there on a spare port with the seed, and only then swapped in. v1 keeps running until that moment,
# and any failure after it puts v1's code, service and nginx site back.
set -e
cd "$(dirname "$0")/.."
HOST=hetzner-agent
SEED=${1:?"Usage: ./deploy/cutover.sh SEED_DIR"}
[ -f "$SEED/hamsa.db" ] && [ -d "$SEED/photos" ] || { echo "$SEED has no hamsa.db and photos/."; exit 1; }
[ ! -s "$SEED/hamsa.db-wal" ] || { echo "$SEED/hamsa.db still has a write-ahead log. Stop its server and run: sqlite3 $SEED/hamsa.db 'PRAGMA wal_checkpoint(TRUNCATE);'"; exit 1; }
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
[ -f frontend/dist/index.html ] || { echo "frontend/dist is missing: the build made nothing."; exit 1; }
ssh "$HOST" "! grep -q 'uvicorn hamsa_backend.app:app' /etc/systemd/system/real-reviews.service && mkdir -p apps/real-reviews-v2/data && chmod 700 apps/real-reviews-v2/data" ||
  { echo "Nothing was changed: the server already runs v2 (use ./deploy.sh), or it did not answer."; exit 1; }
rsync -az --delete --exclude-from deploy/rsync-exclude ./ "$HOST:apps/real-reviews-v2/"
rsync -az --delete "$SEED/hamsa.db" "$SEED/photos" "$HOST:apps/real-reviews-v2/data/" # and nothing else that lies there
ssh "$HOST" 'sh apps/real-reviews-v2/deploy/cutover-server.sh </dev/null'
