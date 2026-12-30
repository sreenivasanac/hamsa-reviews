#!/bin/sh
# Runs on the server, copied there and started by cutover.sh. Everything that can be checked is checked before v1 is touched.
set -eu
trap '' PIPE # a dropped connection must not end the script halfway
ROOT=${CUTOVER_ROOT:-} # a folder standing in for / in the tests
APP=$HOME/apps/real-reviews
NEW=$HOME/apps/real-reviews-v2
OLD=$HOME/backups/real-reviews-v1
UNIT=$ROOT/etc/systemd/system/real-reviews.service
SITE=$ROOT/etc/nginx/sites-available/reviews.pragnyalabs.com.conf
UV=$HOME/.local/bin/uv
SPARE_PORT=8049
healthy() { # port: waits up to 20 seconds
  for _ in 1 2 3 4 5 6 7 8 9 10; do curl -fsS "http://127.0.0.1:$1/api/health" >/dev/null 2>&1 && return 0; sleep 2; done
  return 1
}
code() { rsync -a --delete --exclude /data --exclude .env --exclude .venv "$1/" "$2/"; }

# 1. v2 beside v1, on a copy of the seeded briefs and without any key, since nothing is fetched
[ -f "$APP/.env" ] || { echo "$APP/.env is missing."; exit 1; }
systemd-analyze verify "$NEW/deploy/real-reviews.service" 2>&1 | grep -E 'real-reviews.service:[0-9]+:' && { echo "The new service file is not valid."; exit 1; }
(cd "$NEW" && "$UV" sync --frozen --no-dev)
cp -R "$NEW/data" "$NEW/data-check"
(cd "$NEW"; HAMSA_DATA_DIR="$NEW/data-check" exec .venv/bin/uvicorn hamsa_backend.app:app --host 127.0.0.1 --port "$SPARE_PORT" --no-access-log) &
TRIAL=$!
trap 'kill "$TRIAL" 2>/dev/null || true; rm -rf "$NEW/data-check"' EXIT
healthy "$SPARE_PORT" || { echo "v2 did not start. v1 is untouched."; exit 1; }
curl -fsS "http://127.0.0.1:$SPARE_PORT/api/directory" | grep -q '"place_key"' || { echo "The seed has no public brief. v1 is untouched."; exit 1; }
curl -fsS "http://127.0.0.1:$SPARE_PORT/" | grep -q '<div id="root"' || { echo "v2 does not serve its pages. v1 is untouched."; exit 1; }
kill "$TRIAL"; wait "$TRIAL" 2>/dev/null || true

# 2. what v1 needs to run again
[ ! -e "$OLD" ] || { echo "$OLD exists already. Move it away if it is from an earlier try, then run this again."; exit 1; }
mkdir -p "$OLD/app"
code "$APP" "$OLD/app"
cp "$UNIT" "$OLD/real-reviews.service"
cp "$SITE" "$OLD/site.conf"

# 3. the swap
back() {
  trap - EXIT INT TERM HUP
  set +e
  echo "The switch failed. Putting v1 back."
  code "$OLD/app" "$APP"
  sudo cp "$OLD/real-reviews.service" "$UNIT"
  sudo cp "$OLD/site.conf" "$SITE"
  sudo systemctl daemon-reload
  sudo nginx -t && sudo systemctl reload nginx
  sudo systemctl restart real-reviews
  rm -rf "$NEW/data-check"
  mv "$OLD" "$OLD-failed-$(date +%Y%m%d%H%M%S)"
  systemctl is-active real-reviews
  exit 1
}
trap back EXIT INT TERM HUP
sudo cp "$NEW/deploy/reviews.pragnyalabs.com.conf" "$SITE"
sudo nginx -t
code "$NEW" "$APP"
mkdir -p "$APP/data"
rsync -a "$NEW/data/" "$APP/data/" # beside v1's own files, which stay
(cd "$APP" && "$UV" sync --frozen --no-dev)
sudo cp "$NEW/deploy/real-reviews.service" "$UNIT"
sudo systemctl daemon-reload
sudo systemctl restart real-reviews
healthy 8040
sudo systemctl reload nginx
trap - EXIT INT TERM HUP
rm -rf "$NEW"
echo "v2 is live. v1 is kept in $OLD."
