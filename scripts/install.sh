#!/usr/bin/env bash
# Guided setup of the SpoolSense Chroma systemd service on 64-bit Debian or
# Raspberry Pi OS. Run it as your normal login user: ./scripts/install.sh
# CHROMA_INSTALL_ROOT prefixes every system path so tests can use a temporary
# folder. Leave it unset on a real system.
set -euo pipefail

ROOT=${CHROMA_INSTALL_ROOT:-}
REPO_URL=https://github.com/SpoolSense/spoolsense-chroma.git
SERVICE=spoolsense-chroma
ACCOUNT=spoolsense-chroma
APP_DIR=$ROOT/opt/spoolsense-chroma
STATE_DIR=$ROOT/var/lib/spoolsense-chroma
UNIT=$ROOT/etc/systemd/system/$SERVICE.service
DROPIN_DIR=$UNIT.d
DROPIN=$DROPIN_DIR/10-spoolsense-installer.conf
CONFIG=$ROOT/etc/spoolsense-chroma/installer.conf
UV=$APP_DIR/.local/bin/uv
UV_CACHE=$APP_DIR/.local/cache/uv
UV_PYTHON=$APP_DIR/.local/share/uv/python
UV_VERSION=0.12.3
UV_RELEASES=https://github.com/astral-sh/uv/releases/download
UV_ASSET=""
READY_ATTEMPTS=30

ACCESS=local
HOSTS=""
PORT=8000
SAVED_PORT=8000
SCANNER=0
RFID=0
CHANNEL=main
ACCOUNT_EXISTS=0
CHECKOUT_EXISTS=0
STEP="check this system"
CHANGED=0
STOPPED=0
WORK=""

say() { printf '%s\n' "$*"; }

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

step() {
  STEP=$1
  say "==> $1"
}

# shellcheck disable=SC2317,SC2329  # runs from the EXIT trap
report() {
  local code=$?
  if [ -n "$WORK" ]; then rm -rf "$WORK"; fi
  if [ "$code" -eq 0 ]; then return 0; fi
  say ""
  if [ "$CHANGED" = 0 ]; then
    say "Setup stopped at: $STEP. No changes were made."
    return 0
  fi
  say "Setup did not finish. Failed step: $STEP."
  say "The steps listed above it were applied. Databases and settings in $STATE_DIR were not changed."
  if [ "$STOPPED" = 1 ]; then
    say "Chroma was stopped for this run. To start the previous setup: sudo systemctl start $SERVICE.service"
  fi
  if [ -f "$UNIT" ]; then
    say "Service state:"
    systemctl show "$SERVICE.service" --property=ActiveState,SubState,Result || true
  fi
  say "Logs: sudo journalctl -u $SERVICE.service -n 50"
  say "Fix the problem, then run scripts/install.sh again."
}
trap report EXIT

ask() {
  local reply=""
  printf '%s ' "$1" >&2
  read -r reply || true
  printf '%s\n' "${reply:-$2}"
}

ask_flag() {
  local hint="y/N" reply
  if [ "$2" = 1 ]; then hint="Y/n"; fi
  reply=$(ask "$1 [$hint]" "")
  case "$reply" in
    [Yy] | [Yy][Ee][Ss]) echo 1 ;;
    [Nn] | [Nn][Oo]) echo 0 ;;
    "") echo "$2" ;;
    *) fail "Answer y or n." ;;
  esac
}

valid_port() {
  [[ $1 =~ ^[1-9][0-9]{3,4}$ ]] && [ "$1" -ge 1024 ] && [ "$1" -le 65535 ]
}

valid_host() {
  local host=$1 octet
  local ipv4_re='^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$'
  local name_re='^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$'
  if [ "${#host}" -gt 253 ]; then return 1; fi
  if [[ $host =~ ^[0-9.]+$ ]]; then
    [[ $host =~ $ipv4_re ]] || return 1
    for octet in "${BASH_REMATCH[@]:1}"; do
      if [ "$((10#$octet))" -gt 255 ]; then return 1; fi
    done
    if [ "$host" = 0.0.0.0 ]; then return 1; fi
    return 0
  fi
  [[ $host =~ $name_re ]]
}

# Prints the cleaned comma separated list, or returns 1 when none is usable.
normalise_hosts() {
  local raw item out="" items
  raw=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed 's/[[:space:]]*,[[:space:]]*/,/g')
  IFS=',' read -r -a items <<< "$raw"
  for item in ${items[@]+"${items[@]}"}; do
    case "$item" in "" | localhost | 127.0.0.1) continue ;; esac
    valid_host "$item" || return 1
    case ",$out," in
      *",$item,"*) ;;
      *) out=${out:+$out,}$item ;;
    esac
  done
  if [ -z "$out" ]; then return 1; fi
  printf '%s\n' "$out"
}

choices_ok() {
  case "$ACCESS" in local | lan) ;; *) return 1 ;; esac
  case "$SCANNER" in 0 | 1) ;; *) return 1 ;; esac
  case "$RFID" in 0 | 1) ;; *) return 1 ;; esac
  case "$CHANNEL" in main | dev) ;; *) return 1 ;; esac
  valid_port "$PORT" || return 1
  if [ "$ACCESS" = lan ]; then
    HOSTS=$(normalise_hosts "$HOSTS") || return 1
  else
    HOSTS=""
  fi
}

check_system() {
  local ids="" arch tool missing=""
  if [ "$(id -u)" -eq 0 ]; then
    fail "Run this as your normal login user, not root. It asks for sudo when needed."
  fi
  ids=$(sed -n 's/^ID=//p; s/^ID_LIKE=//p' "$ROOT/etc/os-release" 2>/dev/null | tr -d '"' | tr '\n' ' ') || true
  case " $ids " in
    *" debian "*) ;;
    *) fail "This installer supports 64-bit Debian and Raspberry Pi OS. On other systems use Docker or the manual steps in docs/raspberry-pi.md." ;;
  esac
  if [ ! -d "$ROOT/run/systemd/system" ]; then
    fail "systemd is not running on this system. Use Docker or the manual steps in docs/raspberry-pi.md."
  fi
  for tool in dpkg git curl sudo systemctl systemd-analyze ss getent stat install tar sha256sum find; do
    if ! command -v "$tool" > /dev/null 2>&1; then missing="$missing $tool"; fi
  done
  if [ -n "$missing" ]; then
    fail "Missing required commands:$missing. Install them, for example: sudo apt install git curl iproute2"
  fi
  arch=$(dpkg --print-architecture)
  case "$arch" in
    arm64) UV_ASSET=uv-aarch64-unknown-linux-gnu.tar.gz ;;
    amd64) UV_ASSET=uv-x86_64-unknown-linux-gnu.tar.gz ;;
    *) fail "This system is $arch. Chroma needs a 64-bit system (arm64 or amd64)." ;;
  esac
}

# The file is data: known keys are copied and validated, nothing is executed.
load_config() {
  local key value
  STEP="read saved installer choices"
  if [ ! -f "$CONFIG" ]; then return 0; fi
  while IFS='=' read -r key value || [ -n "$key" ]; do
    case "$key" in
      access) ACCESS=$value ;;
      hosts) HOSTS=$value ;;
      port) PORT=$value ;;
      scanner) SCANNER=$value ;;
      rfid) RFID=$value ;;
      channel) CHANNEL=$value ;;
    esac
  done < "$CONFIG"
  if ! choices_ok; then
    fail "$CONFIG has a value this installer does not accept. Correct or remove that file, then run this again."
  fi
  SAVED_PORT=$PORT
}

ask_choices() {
  local lan=0
  STEP="read your answers"
  if [ "$ACCESS" = lan ]; then lan=1; fi
  lan=$(ask_flag "Allow other devices on your network to open Chroma?" "$lan")
  if [ "$lan" = 1 ]; then
    ACCESS=lan
    say "Chroma has no login. Anyone who can reach it on your network can use its"
    say "shared settings and integrations. Only continue on a network you trust."
    HOSTS=$(ask "Names or IPv4 addresses you will type to reach this Pi, comma separated [${HOSTS:-none}]:" "$HOSTS")
  else
    ACCESS=local
  fi
  PORT=$(ask "Port [$PORT]:" "$PORT")
  SCANNER=$(ask_flag "Install TD1S scanner support?" "$SCANNER")
  RFID=$(ask_flag "Install MQTT support for an RFID reader?" "$RFID")
  valid_port "$PORT" || fail "Port must be a number from 1024 to 65535."
  if [ "$ACCESS" = lan ]; then
    HOSTS=$(normalise_hosts "$HOSTS") || fail "Enter at least one host name or IPv4 address, such as chroma.example.com or 192.0.2.10. Wildcards and 0.0.0.0 are not accepted."
  else
    HOSTS=""
  fi
}

check_targets() {
  local entry home shell
  STEP="check the port, account and folders"
  if [ "$PORT" != "$SAVED_PORT" ] || ! systemctl is-active --quiet "$SERVICE.service"; then
    if [ -n "$(ss -Hltn "sport = :$PORT" 2> /dev/null)" ]; then
      fail "Port $PORT is already in use. Choose another port, or find the program using it with: sudo ss -ltnp"
    fi
  fi
  if entry=$(getent passwd "$ACCOUNT"); then
    home=$(printf '%s' "$entry" | cut -d: -f6)
    shell=$(printf '%s' "$entry" | cut -d: -f7)
    if [ "$home" != "$STATE_DIR" ]; then
      fail "An account named $ACCOUNT already exists with home $home instead of $STATE_DIR. It was left alone."
    fi
    case "$shell" in
      */nologin | */false) ;;
      *) fail "An account named $ACCOUNT already exists with a login shell. It was left alone." ;;
    esac
    ACCOUNT_EXISTS=1
  fi
  if [ -e "$STATE_DIR" ] && [ "$(stat -c %U "$STATE_DIR")" != "$ACCOUNT" ]; then
    fail "$STATE_DIR exists but does not belong to the $ACCOUNT account. It was left alone."
  fi
  if [ -e "$APP_DIR/.git" ] && grep -q '^name = "spoolsense-chroma"$' "$APP_DIR/pyproject.toml" 2> /dev/null; then
    if [ "$(stat -c %U "$APP_DIR")" != "$ACCOUNT" ]; then
      fail "$APP_DIR holds a Chroma checkout that does not belong to the $ACCOUNT account. It was left alone."
    fi
    CHECKOUT_EXISTS=1
  elif [ -e "$APP_DIR" ] && [ -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit 2> /dev/null)" ]; then
    fail "$APP_DIR already contains other files. Move them away, then run this again."
  fi
}


recover_checkout_channel() {
  local retained_channel
  if [ -f "$CONFIG" ] || [ "$CHECKOUT_EXISTS" != 1 ]; then return 0; fi
  STEP="recover the existing checkout channel"
  retained_channel=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR \
    git -c safe.directory="$APP_DIR" -C "$APP_DIR" symbolic-ref --quiet --short HEAD) \
    || fail 'Cannot establish the existing checkout channel. No files were changed.'
  case "$retained_channel" in
    main | dev) ;;
    *) fail 'The existing checkout must be on main or dev. No files were changed.' ;;
  esac
  if [ -n "$1" ] && [ "$1" != "$retained_channel" ]; then
    fail 'The retained checkout follows a different channel. No files were changed.'
  fi
  CHANNEL=$retained_channel
}

show_plan() {
  local address="http://127.0.0.1:$PORT (this computer only)" extras="none"
  if [ "$ACCESS" = lan ]; then
    address="http://${HOSTS%%,*}:$PORT (trusted network, no login)"
  fi
  case "$SCANNER$RFID" in
    10) extras="TD1S scanner" ;;
    01) extras="MQTT" ;;
    11) extras="TD1S scanner and MQTT" ;;
  esac
  say ""
  say "This will set up SpoolSense Chroma:"
  say "  Program folder    $APP_DIR (branch $CHANNEL)"
  say "  Data folder       $STATE_DIR (existing data is kept)"
  say "  Service account   $ACCOUNT"
  say "  Service           $SERVICE.service: one CPU's worth of time, low priority, one job"
  say "  Address           $address"
  say "  Optional support  $extras"
  say "  Saved answers     $CONFIG"
  say "Chroma gets its own uv-managed Python 3.12. System Python, Klipper,"
  say "Moonraker and middleware environments are not changed. sudo is used only"
  say "for the account, folders and service."
}

check_checkout_ownership() {
  local foreign
  [ "$CHECKOUT_EXISTS" = 1 ] || return 0
  STEP="check program file ownership"
  foreign=$(sudo find "$APP_DIR" ! -path "$UV" ! -user "$ACCOUNT" -print -quit) \
    || fail 'Could not check program file ownership. Chroma was not stopped.'
  if [ -n "$foreign" ]; then
    say "A program file belongs to another account: $foreign"
    say 'Review the ownership, then repair only the program folder with:'
    printf '  sudo find %q ! -path %q ! -user %q -exec chown -h %q {} +\n' \
      "$APP_DIR" "$UV" "$ACCOUNT" "$ACCOUNT:$ACCOUNT"
    fail 'Program ownership must be corrected before setup. Chroma was not stopped.'
  fi
}

create_account() {
  if [ "$ACCOUNT_EXISTS" = 1 ]; then return 0; fi
  sudo useradd --system --user-group --no-create-home --home-dir "$STATE_DIR" --shell /usr/sbin/nologin "$ACCOUNT"
}

fetch_source() {
  if [ "$CHECKOUT_EXISTS" = 1 ]; then
    say "Keeping the existing program folder. This installer does not update it."
    return 0
  fi
  sudo install -d -o "$ACCOUNT" -g "$ACCOUNT" "$APP_DIR"
  sudo -u "$ACCOUNT" -H git clone --branch "$CHANNEL" "$REPO_URL" "$APP_DIR"
}

uv_ok() {
  local found
  if [ ! -x "$1" ]; then return 1; fi
  found=$(env UV_CACHE_DIR="$UV_CACHE" UV_PYTHON_INSTALL_DIR="$UV_PYTHON" "$1" --version 2> /dev/null | cut -d' ' -f2) || return 1
  if [ -z "$found" ]; then return 1; fi
  [ "$(printf '%s\n' "$UV_VERSION" "$found" | sort -V | head -n 1)" = "$UV_VERSION" ]
}

install_uv() {
  local existing expected actual
  sudo -u "$ACCOUNT" install -d "$APP_DIR/.local" "$APP_DIR/.local/bin" || return 1
  if uv_ok "$UV"; then return 0; fi
  existing=$(command -v uv || true)
  if [ -n "$existing" ] && uv_ok "$existing"; then
    say "Using the uv already installed at $existing."
    sudo install -D -m 0755 "$existing" "$UV"
    return 0
  fi
  say "Downloading uv $UV_VERSION and checking its published SHA-256 checksum."
  curl --proto '=https' --tlsv1.2 -fsSL -o "$WORK/$UV_ASSET" "$UV_RELEASES/$UV_VERSION/$UV_ASSET" \
    || fail "Could not download uv. Check the network connection, then run this again."
  curl --proto '=https' --tlsv1.2 -fsSL -o "$WORK/$UV_ASSET.sha256" "$UV_RELEASES/$UV_VERSION/$UV_ASSET.sha256" \
    || fail "Could not download the uv checksum. Check the network connection, then run this again."
  expected=$(cut -d' ' -f1 "$WORK/$UV_ASSET.sha256")
  actual=$(sha256sum "$WORK/$UV_ASSET" | cut -d' ' -f1)
  if ! [[ $expected =~ ^[0-9a-f]{64}$ ]] || [ "$expected" != "$actual" ]; then
    fail "The uv download did not match its published checksum. Nothing from it was installed."
  fi
  tar -xzf "$WORK/$UV_ASSET" -C "$WORK"
  if [ ! -f "$WORK/${UV_ASSET%.tar.gz}/uv" ]; then
    fail "The uv archive did not contain the expected program."
  fi
  sudo install -D -m 0755 "$WORK/${UV_ASSET%.tar.gz}/uv" "$UV"
}

sync_dependencies() {
  local extras=()
  if [ "$SCANNER" = 1 ]; then extras+=(--extra scanner); fi
  if [ "$RFID" = 1 ]; then extras+=(--extra rfid); fi
  if systemctl is-active --quiet "$SERVICE.service"; then
    sudo systemctl stop "$SERVICE.service"
    STOPPED=1
  fi
  say "Installing Python 3.12 and the locked dependencies. This can take several minutes on a Pi."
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

grant_serial_access() {
  if [ "$SCANNER" != 1 ]; then return 0; fi
  step "Grant serial access"
  if getent group dialout > /dev/null; then
    sudo usermod -aG dialout "$ACCOUNT"
  else
    say "Note: this system has no dialout group. See docs/scanner.md for serial permissions."
  fi
}

install_service() {
  local file
  sudo install -m 0644 "$APP_DIR/deploy/$SERVICE.service" "$UNIT"
  if [ "$ACCESS" = local ] && [ "$PORT" = 8000 ]; then
    sudo rm -f "$DROPIN"
  else
    {
      echo "# Written by scripts/install.sh. Run it again to change these values."
      echo "[Service]"
      echo "ExecStart="
      if [ "$ACCESS" = lan ]; then
        echo "ExecStart=$APP_DIR/.venv/bin/spoolsense-chroma --host 0.0.0.0 --port $PORT"
        echo "Environment=CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,$HOSTS"
      else
        echo "ExecStart=$APP_DIR/.venv/bin/spoolsense-chroma --host 127.0.0.1 --port $PORT"
      fi
    } > "$WORK/dropin.conf"
    sudo install -D -m 0644 "$WORK/dropin.conf" "$DROPIN"
  fi
  for file in "$DROPIN_DIR"/*.conf; do
    if [ -f "$file" ] && [ "$file" != "$DROPIN" ] \
      && grep -Eq '^(ExecStart=|Environment=CHROMA_ALLOWED_HOSTS=)' "$file" 2> /dev/null; then
      # systemd merges drop-ins in filename order, so a file that sorts before
      # this one loses the values it shares with it.
      if [ -f "$DROPIN" ] && [[ "${file##*/}" < "${DROPIN##*/}" ]]; then
        overrides=""
        if [ "$ACCESS" = lan ] && grep -Eq '^Environment=CHROMA_ALLOWED_HOSTS=' "$file"; then
          overrides="allowed hosts"
          if grep -Eq '^ExecStart=' "$file"; then overrides="address and allowed hosts"; fi
        elif grep -Eq '^ExecStart=' "$file"; then
          overrides="address"
        fi
        if [ -z "$overrides" ]; then
          say "Note: $file sets CHROMA_ALLOWED_HOSTS, but it sorts before $DROPIN and this installer does not write an allowed hosts value, so the value in $file stays in effect. It was left unchanged."
        else
          say "Note: $file also sets the address or allowed hosts, but it sorts before $DROPIN, so the values given here take priority over its $overrides. It was left unchanged."
        fi
      else
        say "Note: $file also sets the address or allowed hosts. It was left unchanged and takes priority over the answers given here."
      fi
    fi
  done
  sudo systemd-analyze verify "$UNIT"
  sudo systemctl daemon-reload
  printf '%s\n' "access=$ACCESS" "hosts=$HOSTS" "port=$PORT" "scanner=$SCANNER" "rfid=$RFID" "channel=$CHANNEL" > "$WORK/installer.conf"
  sudo install -D -m 0644 "$WORK/installer.conf" "$CONFIG"
  sudo install -D -m 0755 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/update.sh" "$ROOT/usr/local/bin/spoolsense-chroma-update"
}

start_service() {
  sudo systemctl enable "$SERVICE.service"
  sudo systemctl restart "$SERVICE.service"
  STOPPED=0
}

wait_until_ready() {
  local attempt
  for ((attempt = 0; attempt < READY_ATTEMPTS; attempt++)); do
    if curl -fs --max-time 3 -o /dev/null "http://127.0.0.1:$PORT/"; then return 0; fi
    sleep 2
  done
  fail "Chroma did not answer on port $PORT in time."
}

show_result() {
  say ""
  say "Setup finished. Chroma is running."
  if [ "$ACCESS" = lan ]; then
    say "Open http://${HOSTS%%,*}:$PORT from a device on your network."
  else
    say "Open http://127.0.0.1:$PORT on this computer. From another computer run"
    say "  ssh -N -L $PORT:127.0.0.1:$PORT <user>@<this-host>"
    say "and open http://127.0.0.1:$PORT there."
  fi
  say "Status: systemctl status $SERVICE.service"
  say "Logs:   sudo journalctl -u $SERVICE.service -n 50"
  say "Update: $ROOT/usr/local/bin/spoolsense-chroma-update"
  say "The CPU limits do not guarantee Klipper timing. Try a conversion with the printer idle first."
}

main() {
  if [ "${1:-}" = --update ]; then
    shift
    if [ ! -x "$ROOT/usr/local/bin/spoolsense-chroma-update" ]; then
      fail "The trusted updater is not installed yet. See docs/native-updates.md."
    fi
    exec bash "$ROOT/usr/local/bin/spoolsense-chroma-update" "$@"
  fi
  local requested_channel=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --channel)
        [ "$#" -ge 2 ] || fail '--channel needs main or dev'
        requested_channel=$2
        case "$requested_channel" in main | dev) ;; *) fail '--channel must be main or dev' ;; esac
        shift 2 ;;
      --help|-h) say 'Usage: install.sh [--channel main|dev] [--update]'; return 0 ;;
      *) fail "Unknown option: $1" ;;
    esac
  done
  check_system
  load_config
  if [ -n "$requested_channel" ]; then
    if [ -f "$CONFIG" ] && [ "$requested_channel" != "$CHANNEL" ]; then
      fail 'This installation already follows a different channel. See docs/native-updates.md; no files were changed.'
    fi
    CHANNEL=$requested_channel
  fi
  ask_choices
  check_targets
  recover_checkout_channel "$requested_channel"
  show_plan
  STEP="confirm the plan"
  if [ "$(ask_flag "Continue?" 0)" != 1 ]; then fail "Setup cancelled."; fi
  STEP="confirm sudo access"
  sudo -v
  check_checkout_ownership
  WORK=$(mktemp -d)
  CHANGED=1
  step "Create the service account"
  create_account
  sudo install -d -m 0700 -o "$ACCOUNT" -g "$ACCOUNT" "$STATE_DIR"
  step "Download the program"
  fetch_source
  step "Install uv"
  install_uv
  step "Install Python dependencies"
  sync_dependencies
  grant_serial_access
  step "Install the service"
  install_service
  step "Start Chroma"
  start_service
  step "Wait for Chroma to answer"
  wait_until_ready
  show_result
}

main "$@"
