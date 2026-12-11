#!/usr/bin/env bash
# Update the native Linux installation while keeping its data and service settings.
set -euo pipefail
umask 077

# Continue from a snapshot because checkout may replace this script mid-update.
if [ "${CHROMA_UPDATE_SNAPSHOT:-}" != 1 ]; then
  snapshot=$(mktemp "${TMPDIR:-/tmp}/chroma-updater.XXXXXXXX")
  cp "${BASH_SOURCE[0]}" "$snapshot"
  set +e
  CHROMA_UPDATE_SNAPSHOT=1 bash "$snapshot" "$@"
  result=$?
  rm -f "$snapshot"
  exit "$result"
fi

ROOT=${CHROMA_INSTALL_ROOT:-}
APP_DIR=$ROOT/opt/spoolsense-chroma
CONFIG=$ROOT/etc/spoolsense-chroma/installer.conf
SERVICE=spoolsense-chroma.service
ACCOUNT=spoolsense-chroma
UV=$APP_DIR/.local/bin/uv
CHANNEL=dev
PORT=8000
SCANNER=0
RFID=0
NIX=0
YES=0
WAS_RUNNING=0
CHANGED=0
STOPPED=0
OLD=""
LOG=""

say() { printf '%s\n' "$*"; }
fail() { say "Error: $*" >&2; exit 1; }
git_app() { sudo -u "$ACCOUNT" -H git -C "$APP_DIR" "$@"; }
sync_dependencies() {
  local extras=()
  [ "$SCANNER" = 0 ] || extras+=(--extra scanner)
  [ "$RFID" = 0 ] || extras+=(--extra rfid)
  [ "$NIX" = 0 ] || extras+=(--extra nix)
  (cd "$APP_DIR" && sudo -u "$ACCOUNT" -H "$UV" sync --locked --python 3.12 --managed-python --no-dev ${extras[@]+"${extras[@]}"})
}

recover() {
  local result=$? restored=1
  trap - EXIT
  if [ "$result" = 0 ]; then return; fi
  set +e
  if [ "$CHANGED" = 1 ]; then
    say 'Update failed. Restoring the preceding application version.' >&2
    git_app checkout --detach "$OLD" >>"$LOG" 2>&1 || restored=0
    if [ "$restored" = 1 ]; then sync_dependencies >>"$LOG" 2>&1 || restored=0; fi
  fi
  if [ "$STOPPED" = 1 ] && [ "$WAS_RUNNING" = 1 ] && [ "$restored" = 1 ]; then
    sudo systemctl start "$SERVICE" >>"$LOG" 2>&1 || restored=0
  fi
  if [ "$restored" = 0 ]; then
    say 'Automatic recovery did not finish. Leave Chroma stopped and inspect the log.' >&2
  fi
  [ -z "$LOG" ] || say "Details: $LOG" >&2
  exit "$result"
}
trap recover EXIT

while [ "$#" -gt 0 ]; do
  case "$1" in
    --yes) YES=1; shift ;;
    --help|-h) say 'Usage: scripts/install.sh --update [--yes]'; exit 0 ;;
    *) fail "Unknown option: $1" ;;
  esac
done
[ "$(id -u)" -ne 0 ] || fail 'Run as your normal login user, without sudo. Sudo is requested when needed.'
[ -r "$CONFIG" ] && [ -d "$APP_DIR/.git" ] && [ -x "$UV" ] || fail 'No installer-managed installation found. Run scripts/install.sh first.'
for command in sudo git systemctl curl stat; do command -v "$command" >/dev/null || fail "Missing command: $command"; done
[ "$(stat -c %U "$APP_DIR")" = "$ACCOUNT" ] || fail 'The program folder is not owned by the Chroma service account.'
while IFS='=' read -r key value; do
  case "$key" in
    channel) CHANNEL=$value ;;
    port) PORT=$value ;;
    scanner) SCANNER=$value ;;
    rfid) RFID=$value ;;
    nix) NIX=$value ;;
  esac
done < "$CONFIG"
[ "$CHANNEL" = dev ] || fail 'This updater currently supports the dev channel.'
case "$SCANNER:$RFID:$NIX" in [01]:[01]:[01]) ;; *) fail 'Invalid saved scanner settings' ;; esac
[[ "$PORT" =~ ^[1-9][0-9]{3,4}$ ]] && [ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || fail 'Invalid saved port'
sudo -v
LOG=$(mktemp "${TMPDIR:-/tmp}/chroma-update.log.XXXXXXXX")
if [ -n "$(git_app status --porcelain --untracked-files=no)" ]; then
  fail 'Tracked application files have local changes. They were left alone; review them before updating.'
fi
OLD=$(git_app rev-parse HEAD)
say "Checking the latest $CHANNEL version..."
git_app fetch origin "$CHANNEL" >>"$LOG" 2>&1
NEW=$(git_app rev-parse FETCH_HEAD)
if [ "$NEW" = "$OLD" ]; then say 'Chroma is already up to date.'; exit 0; fi
git_app merge-base --is-ancestor "$OLD" "$NEW" || fail 'The installed version has diverged from the update channel. No files were changed.'
if [ "$SCANNER" = 0 ] && [ "$NIX" = 0 ] && [ -x "$APP_DIR/.venv/bin/python" ]; then
  if sudo -u "$ACCOUNT" -H "$APP_DIR/.venv/bin/python" -c 'import serial' >>"$LOG" 2>&1; then NIX=1; fi
fi
if systemctl is-active --quiet "$SERVICE"; then WAS_RUNNING=1; fi
say 'The update preserves measurements, connection settings and systemd overrides.'
say 'On a printer Pi, update while the printer is idle.'
if [ "$YES" = 0 ]; then
  read -r -p 'Update now? [y/N] ' answer || fail 'No confirmation received'
  case "$answer" in y|Y|yes|YES) ;; *) say 'Update cancelled.'; exit 0 ;; esac
fi
if [ "$WAS_RUNNING" = 1 ]; then
  sudo systemctl stop "$SERVICE" >>"$LOG" 2>&1
  STOPPED=1
fi
CHANGED=1
git_app checkout --detach "$NEW" >>"$LOG" 2>&1
sync_dependencies >>"$LOG" 2>&1
if [ "$WAS_RUNNING" = 1 ]; then
  sudo systemctl start "$SERVICE" >>"$LOG" 2>&1
  READY=0
  for ((attempt=0; attempt<30; attempt++)); do
    if systemctl is-active --quiet "$SERVICE" && curl -fs --max-time 3 -o /dev/null "http://127.0.0.1:$PORT/api/config"; then READY=1; break; fi
    sleep 2
  done
  if [ "$READY" = 0 ]; then
    sudo systemctl stop "$SERVICE" >>"$LOG" 2>&1
    fail 'The updated service did not become ready.'
  fi
  say 'Chroma updated and restarted.'
else
  say 'Chroma updated. The service remains stopped.'
fi
CHANGED=0
STOPPED=0
say "Details: $LOG"
