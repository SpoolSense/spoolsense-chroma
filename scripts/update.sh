#!/usr/bin/env bash
# Update the native Linux installation while keeping its data and service settings.
# Logs intentionally belong to the invoking user; sudo commands write into that log.
# The guarded AND/OR conditions below intentionally fail when either check fails.
# shellcheck disable=SC2024,SC2015
set -euo pipefail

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
UV_CACHE=$APP_DIR/.local/cache/uv
UV_PYTHON=$APP_DIR/.local/share/uv/python
CHANNEL=main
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
OLD_REF=""
PROBE_HOST=127.0.0.1
PROBE_HEADER=localhost
UPDATER=$ROOT/usr/local/bin/spoolsense-chroma-update
NEXT_SCRIPT=""
TRUSTED_DIR=""
BACKUP=""

say() { printf '%s\n' "$*"; }
fail() { say "Error: $*" >&2; exit 1; }
git_app() { sudo -u "$ACCOUNT" -H git -C "$APP_DIR" "$@"; }

repair_legacy_uv_parents() {
  if [ ! -L "$APP_DIR/.local" ] && [ ! -L "$APP_DIR/.local/bin" ] &&
    [ "$(stat -c %U "$APP_DIR/.local")" = "$ACCOUNT" ] &&
    [ "$(stat -c %U "$APP_DIR/.local/bin")" = "$ACCOUNT" ]; then
    return 0
  fi
  # Older installers created these two parent directories as root.
  # Pin and verify each directory before changing its ownership.
  sudo python3 -I - "$APP_DIR" "$ACCOUNT" <<'PY'
from contextlib import ExitStack
import os
import pwd
import sys

app_path, username = sys.argv[1:]
account = pwd.getpwnam(username)
flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
with ExitStack() as opened:
    def open_folder(path, parent=None):
        fd = os.open(path, flags, dir_fd=parent)
        opened.callback(os.close, fd)
        return fd

    app = open_folder(app_path)
    if os.fstat(app).st_uid != account.pw_uid:
        raise SystemExit("The program directory must belong to the service account.")
    local = open_folder(".local", app)
    bin_folder = open_folder("bin", local)
    folders = (bin_folder, local)
    owners = [os.fstat(fd).st_uid for fd in folders]
    if any(uid not in (0, account.pw_uid) for uid in owners):
        raise SystemExit("The runtime directories must belong to root or the service account.")
    for fd, uid in zip(folders, owners):
        if uid == 0:
            os.fchown(fd, account.pw_uid, account.pw_gid)
PY
}

sync_dependencies() {
  local extras=()
  [ "$SCANNER" = 0 ] || extras+=(--extra scanner)
  [ "$RFID" = 0 ] || extras+=(--extra rfid)
  [ "$NIX" = 0 ] || extras+=(--extra nix)
  sudo -u "$ACCOUNT" install -d "$APP_DIR/.local" || return 1
  sudo -u "$ACCOUNT" install -d -m 0700 "$UV_CACHE" "$UV_PYTHON" || return 1
  local old_venv="" interpreter="" status=0
  if [ -L "$APP_DIR/.venv/bin/python" ]; then
    interpreter=$(sudo -u "$ACCOUNT" readlink -m "$APP_DIR/.venv/bin/python") || return 1
    case "$interpreter" in
      "$ROOT/var/lib/spoolsense-chroma/"*)
        old_venv=$(sudo -u "$ACCOUNT" mktemp -d "$APP_DIR/.local/previous-venv.XXXXXXXX") || return 1
        sudo -u "$ACCOUNT" mv "$APP_DIR/.venv" "$old_venv/venv" || return 1
        ;;
    esac
  fi
  (cd "$APP_DIR" && sudo -u "$ACCOUNT" -H env UV_CACHE_DIR="$UV_CACHE" UV_PYTHON_INSTALL_DIR="$UV_PYTHON" "$UV" sync --locked --python 3.12 --managed-python --no-dev ${extras[@]+"${extras[@]}"}) || status=$?
  if [ "$status" != 0 ] && [ -n "$old_venv" ]; then
    if [ -e "$APP_DIR/.venv" ]; then
      sudo -u "$ACCOUNT" mv "$APP_DIR/.venv" "$old_venv/failed-venv" || return 1
    fi
    sudo -u "$ACCOUNT" mv "$old_venv/venv" "$APP_DIR/.venv" || return 1
  elif [ -n "$old_venv" ]; then
    say "Previous environment retained at $old_venv/venv. Legacy runtime files in the data folder were kept."
  fi
  return "$status"
}

service_stopped() {
  local state
  state=$(systemctl show --property=ActiveState --value "$SERVICE") || return 1
  case "$state" in inactive|failed) return 0 ;; *) return 1 ;; esac
}

backup_state() {
  local reader_script
  # The service account reads its own data. Only the publisher can write backups.
  reader_script=$(cat <<'PY'
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tarfile

def fingerprint(path):
    result = {}
    for folder, directories, files in os.walk(path, followlinks=False):
        for name in sorted(directories + files):
            entry = Path(folder) / name
            info = entry.lstat()
            relative = entry.relative_to(path).as_posix()
            if stat.S_ISLNK(info.st_mode):
                result[relative] = {"kind": "link", "target": os.readlink(entry)}
            elif stat.S_ISDIR(info.st_mode):
                result[relative] = {"kind": "directory"}
            elif stat.S_ISREG(info.st_mode):
                digest = hashlib.sha256()
                size = 0
                with entry.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                        size += len(chunk)
                result[relative] = {"kind": "file", "sha256": digest.hexdigest(), "size": size}
            else:
                raise RuntimeError("The data directory contains an unsupported special file.")
    return result

source = Path(sys.argv[1])
if source.is_symlink() or not source.is_dir():
    raise SystemExit("The managed data directory must be a real directory.")
before = fingerprint(source)
output = sys.stdout.buffer
output.write((json.dumps(before) + "\n").encode())
with tarfile.open(fileobj=output, mode="w|", dereference=False) as archive:
    archive.add(source, arcname="data")
if before != fingerprint(source):
    raise SystemExit("Data changed during the backup.")
PY
  ) || fail 'Could not prepare the data backup.'

  BACKUP=$(sudo python3 -I - "$ROOT/var/lib/spoolsense-chroma" \
    "$ROOT/var/backups/spoolsense-chroma" "$OLD" "$ACCOUNT" "$reader_script" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone

source, destination = map(Path, sys.argv[1:3])
revision, account, reader_script = sys.argv[3:]
os.umask(0o077)
if destination.is_symlink():
    raise SystemExit("The backup directory must not be a symbolic link.")
if destination.resolve().is_relative_to(source.resolve()):
    raise SystemExit("Backups must be stored outside the data directory.")
destination.mkdir(parents=True, exist_ok=True, mode=0o700)
if destination.stat().st_uid != os.geteuid():
    raise SystemExit("The backup directory must be owned by the backup publisher.")
os.chmod(destination, 0o700)

def digest_stream(stream):
    digest, size = hashlib.sha256(), 0
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size

temporary = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=destination))
try:
    archive = temporary / "data.tar"
    command = ["sudo", "-u", account, "-H", sys.executable, "-I", "-c", reader_script, str(source)]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as reader:
        manifest = reader.stdout.readline()
        with archive.open("wb") as output:
            shutil.copyfileobj(reader.stdout, output)
        if reader.wait() != 0:
            raise RuntimeError("Could not archive data as the service account.")
    before = json.loads(manifest)
    with tarfile.open(archive, "r:") as saved:
        root_entry = saved.next()
        if root_entry is None or root_entry.name != "data" or not root_entry.isdir():
            raise RuntimeError("The backup must contain a data directory.")
        found = {}
        for entry in saved:
            if entry.name == "data":
                continue
            if not entry.name.startswith("data/"):
                raise RuntimeError("The backup contains an entry outside the data directory.")
            relative = entry.name.removeprefix("data/")
            if entry.isdir():
                found[relative] = {"kind": "directory"}
            elif entry.issym():
                found[relative] = {"kind": "link", "target": entry.linkname}
            elif entry.isfile() or entry.islnk():
                with saved.extractfile(entry) as stream:
                    digest, size = digest_stream(stream)
                found[relative] = {"kind": "file", "sha256": digest, "size": size}
            else:
                raise RuntimeError("The backup contains an unsupported entry.")
    if before != found:
        raise RuntimeError("Backup verification failed.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (temporary / "manifest.json").write_text(json.dumps({
        "revision": revision, "created_at": stamp, "files": before,
    }, indent=2) + "\n")
    final = destination / (stamp + "-" + temporary.name.removeprefix(".incomplete-"))
    temporary.rename(final)
    print(final)
except BaseException:
    shutil.rmtree(temporary)
    raise
PY
  ) || fail 'Data backup failed. The application was not updated.'
  say "Data backup: $BACKUP"
}

effective_endpoint() {
  local command port_re host_re environment hosts_re hosts host
  command=$(systemctl show --property=ExecStart --value "$SERVICE") || fail 'Could not read the effective service command'
  [ -n "$command" ] || fail 'The service has no effective start command'
  PORT=8000
  port_re='--port(=|[[:space:]]+)([0-9]+)([[:space:];]|$)'
  host_re='--host(=|[[:space:]]+)([a-zA-Z0-9._:-]+)([[:space:];]|$)'
  if [[ "$command" =~ $port_re ]]; then PORT=${BASH_REMATCH[2]}; fi
  if [[ "$command" =~ $host_re ]]; then PROBE_HOST=${BASH_REMATCH[2]}; fi
  case "$PROBE_HOST" in 0.0.0.0) PROBE_HOST=127.0.0.1 ;; ::) PROBE_HOST='[::1]' ;; *:*) PROBE_HOST="[$PROBE_HOST]" ;; esac
  [ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || fail 'Invalid effective service port'
  environment=$(systemctl show --property=Environment --value "$SERVICE") || fail 'Could not read service environment'
  hosts_re='CHROMA_ALLOWED_HOSTS=([^"[:space:]]+)'
  if [[ "$environment" =~ $hosts_re ]]; then
    IFS=',' read -r -a hosts <<< "${BASH_REMATCH[1]}"
    for host in "${hosts[@]}"; do
      case "$host" in
        '*') PROBE_HEADER=localhost; break ;;
        '*.'*) PROBE_HEADER="probe.${host#*.}"; break ;;
        '[::1]') PROBE_HEADER='[::1]'; break ;;
      esac
      if [[ "$host" =~ ^[a-zA-Z0-9._:-]+$ ]]; then PROBE_HEADER=$host; break; fi
    done
  fi
}

install_updater() {
  sudo install -d -m 0755 "$(dirname "$UPDATER")"
  sudo install -m 0755 "$NEXT_SCRIPT" "$UPDATER.new"
  sudo mv "$UPDATER.new" "$UPDATER"
}

recover() {
  local result=$? restored=1
  trap - EXIT
  [ -z "$TRUSTED_DIR" ] || rmdir "$TRUSTED_DIR"
  if [ "$result" = 0 ]; then
    [ -z "$NEXT_SCRIPT" ] || rm -f "$NEXT_SCRIPT"
    return
  fi
  set +e
  if [ "$CHANGED" = 1 ]; then
    say 'Update failed. Restoring the preceding application version.' >&2
    if ! sudo systemctl stop "$SERVICE" >>"$LOG" 2>&1 || ! service_stopped; then
      say 'The service could not be stopped; code and dependencies were left unchanged.' >&2
      restored=0
    elif [ -n "$OLD_REF" ] && [ "$(git_app rev-parse "$OLD_REF")" = "$OLD" ]; then
      git_app checkout --no-overwrite-ignore "$OLD_REF" >>"$LOG" 2>&1 || restored=0
    else
      git_app checkout --detach --no-overwrite-ignore "$OLD" >>"$LOG" 2>&1 || restored=0
    fi
    if [ "$restored" = 1 ]; then sync_dependencies >>"$LOG" 2>&1 || restored=0; fi
  fi
  if [ "$STOPPED" = 1 ] && [ "$WAS_RUNNING" = 1 ] && [ "$restored" = 1 ]; then
    sudo systemctl start "$SERVICE" >>"$LOG" 2>&1 || restored=0
  fi
  if [ "$restored" = 0 ]; then
    say 'Automatic recovery did not finish. Inspect the service and log before continuing.' >&2
  fi
  [ -z "$LOG" ] || say "Details: $LOG" >&2
  [ -z "$BACKUP" ] || say "Data backup retained: $BACKUP" >&2
  [ -z "$NEXT_SCRIPT" ] || rm -f "$NEXT_SCRIPT"
  exit "$result"
}
trap recover EXIT

while [ "$#" -gt 0 ]; do
  case "$1" in
    --yes) YES=1; shift ;;
    --help|-h) say 'Usage: spoolsense-chroma-update [--yes]'; exit 0 ;;
    *) fail "Unknown option: $1" ;;
  esac
done
[ "$(id -u)" -ne 0 ] || fail 'Run as your normal login user, without sudo. Sudo is requested when needed.'
[ -r "$CONFIG" ] && [ -d "$APP_DIR/.git" ] && [ -x "$UV" ] || fail 'No installer-managed installation found. Run scripts/install.sh first.'
for command in sudo git systemctl curl stat flock python3; do command -v "$command" >/dev/null || fail "Missing command: $command"; done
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
case "$CHANNEL" in main | dev) ;; *) fail 'The saved update channel must be main or dev.' ;; esac
case "$SCANNER:$RFID:$NIX" in [01]:[01]:[01]) ;; *) fail 'Invalid saved scanner settings' ;; esac
[[ "$PORT" =~ ^[1-9][0-9]{3,4}$ ]] && [ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || fail 'Invalid saved port'
sudo -v
sudo install -d -m 0755 -o root -g root "$ROOT/run/spoolsense-chroma-updater"
sudo touch "$ROOT/run/spoolsense-chroma-updater/update.lock"
sudo chmod 0644 "$ROOT/run/spoolsense-chroma-updater/update.lock"
exec 9<"$ROOT/run/spoolsense-chroma-updater/update.lock"
flock -n 9 || fail 'Another Chroma update is already running'
LOG=$(mktemp "${TMPDIR:-/tmp}/chroma-update.log.XXXXXXXX")
STATUS=$(git_app status --porcelain --untracked-files=no) || fail 'Could not check local Git changes'
if [ -n "$STATUS" ]; then
  fail 'Tracked application files have local changes. They were left alone; review them before updating.'
fi
OLD=$(git_app rev-parse HEAD)
OLD_REF=$(git_app symbolic-ref --quiet --short HEAD || true)
say "Checking the latest $CHANNEL version..."
TRUSTED_DIR=$(mktemp -d "${TMPDIR:-/tmp}/chroma-upstream.XXXXXXXX")
# Resolve the release outside the service-owned checkout and its Git configuration.
UPSTREAM=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_CONFIG_PARAMETERS \
  GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_COUNT=0 \
  git -C "$TRUSTED_DIR" ls-remote --exit-code \
  https://github.com/SpoolSense/spoolsense-chroma.git "refs/heads/$CHANNEL") || fail 'Could not verify the official update channel'
upstream_re=$'^([0-9a-f]{40})\trefs/heads/'"$CHANNEL"'$'
[[ "$UPSTREAM" =~ $upstream_re ]] || fail 'Invalid official update revision'
NEW=${BASH_REMATCH[1]}
git_app fetch origin "$CHANNEL" >>"$LOG" 2>&1
git_app cat-file -e "$NEW^{commit}" || fail 'The checkout does not contain the verified update revision'
NEXT_SCRIPT=$(mktemp "${TMPDIR:-/tmp}/chroma-updater-next.XXXXXXXX")
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/$NEW/scripts/update.sh" -o "$NEXT_SCRIPT" >>"$LOG" 2>&1
bash -n "$NEXT_SCRIPT" || fail 'Downloaded updater is not a valid shell script'
if [ "$NEW" = "$OLD" ]; then
  install_updater >>"$LOG" 2>&1
  say 'Chroma is already up to date.'
  exit 0
fi
git_app merge-base --is-ancestor "$OLD" "$NEW" || fail 'The installed version has diverged from the update channel. No files were changed.'
if [ "$SCANNER" = 0 ] && [ "$NIX" = 0 ] && [ -x "$APP_DIR/.venv/bin/python" ]; then
  if sudo -u "$ACCOUNT" -H "$APP_DIR/.venv/bin/python" -c 'import serial' >>"$LOG" 2>&1; then NIX=1; fi
fi
if systemctl is-active --quiet "$SERVICE"; then WAS_RUNNING=1; fi
effective_endpoint
say 'The update preserves measurements, connection settings and systemd overrides.'
say 'On a printer Pi, update while the printer is idle.'
if [ "$YES" = 0 ]; then
  read -r -p 'Update now? [y/N] ' answer || fail 'No confirmation received'
  case "$answer" in y|Y|yes|YES) ;; *) say 'Update cancelled.'; exit 0 ;; esac
fi
repair_legacy_uv_parents >>"$LOG" 2>&1 || fail 'Could not prepare the managed runtime directories. Review their ownership and the update log. Chroma was not stopped.'
if [ "$WAS_RUNNING" = 1 ]; then
  sudo systemctl stop "$SERVICE" >>"$LOG" 2>&1
  STOPPED=1
fi
service_stopped || fail 'The service must be fully stopped before updating'
backup_state
CHANGED=1
git_app checkout --detach --no-overwrite-ignore "$NEW" >>"$LOG" 2>&1
if ! sync_dependencies >>"$LOG" 2>&1; then
  fail 'Dependency installation failed. See the update log for details.'
fi
if [ "$WAS_RUNNING" = 1 ]; then
  sudo systemctl start "$SERVICE" >>"$LOG" 2>&1
  READY=0
  for ((attempt=0; attempt<30; attempt++)); do
    if systemctl is-active --quiet "$SERVICE" && curl --noproxy '*' -H "Host: $PROBE_HEADER" -fs --max-time 3 -o /dev/null "http://$PROBE_HOST:$PORT/api/config"; then READY=1; break; fi
    sleep 2
  done
  if [ "$READY" = 0 ]; then
    sudo systemctl stop "$SERVICE" >>"$LOG" 2>&1
    fail 'The updated service did not become ready.'
  fi
fi
install_updater >>"$LOG" 2>&1
CHANGED=0
STOPPED=0
if [ "$WAS_RUNNING" = 1 ]; then
  say 'Chroma updated and restarted.'
else
  say 'Chroma updated. The service remains stopped.'
fi
say "Details: $LOG"
