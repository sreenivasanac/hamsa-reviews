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
chmod -R u=rwX,go= "$NEW/data" # kept by the copies below; the service's UMask only covers files it makes itself
(cd "$NEW" && "$UV" sync --frozen --no-dev)
TRY=$(mktemp -d) # outside the code, readable by this user only
trap 'rm -rf "$TRY"' EXIT
# the service itself, pointed at the program just installed beside v1. Without --recursive-errors the exit status hides warnings
sed 's#/apps/real-reviews/#/apps/real-reviews-v2/#' "$NEW/deploy/real-reviews.service" > "$TRY/real-reviews.service"
systemd-analyze verify --recursive-errors=no "$TRY/real-reviews.service" || { echo "The new service file is not valid. v1 is untouched."; exit 1; }
cp -R "$NEW/data" "$TRY/data"
(cd "$NEW"; HAMSA_DATA_DIR="$TRY/data" exec .venv/bin/uvicorn hamsa_backend.app:app --host 127.0.0.1 --port "$SPARE_PORT" --no-access-log) &
TRIAL=$!
trap 'kill "$TRIAL" 2>/dev/null || true; rm -rf "$TRY"' EXIT
healthy "$SPARE_PORT" || { echo "v2 did not start. v1 is untouched."; exit 1; }
python3 "$NEW/deploy/check_briefs.py" "$SPARE_PORT" > "$TRY/roster" || { echo "The seed is not complete or not approved. v1 is untouched."; exit 1; }
cat "$TRY/roster"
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
  rm -rf "$TRY"
  mv "$OLD" "$OLD-failed-$(date +%Y%m%d%H%M%S)"
  systemctl is-active real-reviews
  exit 1
}
trap back EXIT INT TERM HUP
sudo cp "$NEW/deploy/reviews.pragnyalabs.com.conf" "$SITE"
sudo nginx -t
code "$NEW" "$APP"
mkdir -p "$APP/data"
chmod 700 "$APP/data"
rm -f "$APP/data/hamsa.db-wal" "$APP/data/hamsa.db-shm" # of a failed earlier try: they would be read into the new database
rsync -a "$NEW/data/hamsa.db" "$NEW/data/photos" "$APP/data/" # beside v1's own files, which stay
(cd "$APP" && "$UV" sync --frozen --no-dev)
sudo cp "$NEW/deploy/real-reviews.service" "$UNIT"
sudo systemctl daemon-reload
sudo systemctl restart real-reviews
healthy 8040
python3 "$NEW/deploy/check_briefs.py" 8040 "$TRY/roster" >/dev/null
sudo systemctl reload nginx
trap - EXIT INT TERM HUP
rm -rf "$NEW" "$TRY"
echo "v2 is live. v1 is kept in $OLD."
