#!/bin/bash
# Install a private, per-user Chroma instance without Docker or system Python.
set -euo pipefail
umask 077

ROOT="$HOME/Library/Application Support/SpoolSense Chroma"
REF=main
PORT=8000
START=1
OPEN=1
LAUNCHER=""
UV_VERSION=0.12.3
WORK=""

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
usage() {
  printf '%s\n' 'Usage: install-macos.sh [--port 8000] [--ref main] [--no-start] [--no-open] [--root PATH]'
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --root|--ref|--port|--launcher)
      [ "$#" -ge 2 ] || fail "$1 needs a value"
      case "$1" in --root) ROOT=$2 ;; --ref) REF=$2 ;; --port) PORT=$2 ;; --launcher) LAUNCHER=$2 ;; esac
      shift 2 ;;
    --no-start) START=0; shift ;;
    --no-open) OPEN=0; shift ;;
    --help|-h) usage; exit 0 ;;
    *) usage; fail "Unknown option: $1" ;;
  esac
done
[ "$(uname -s)" = Darwin ] || fail 'This installer is for macOS. Use install.sh on Raspberry Pi/Linux.'
[ "$EUID" -ne 0 ] || fail 'Run as your normal Mac user, without sudo.'
case "$ROOT" in /*) ;; *) fail '--root must be an absolute path' ;; esac
case "$PORT" in ''|*[!0-9]*) fail 'Port must be a number from 1024 to 65535' ;; esac
[ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || fail 'Port must be from 1024 to 65535'
case "$REF" in ''|*[!a-zA-Z0-9._/-]*) fail 'Invalid Git ref' ;; esac
case "$(uname -m)" in
  arm64) TARGET=aarch64-apple-darwin ;;
  x86_64) TARGET=x86_64-apple-darwin ;;
  *) fail 'An Apple Silicon or Intel Mac is required' ;;
esac
for command in curl tar shasum mktemp; do command -v "$command" >/dev/null || fail "Missing command: $command"; done
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chroma-macos.XXXXXXXX")
trap 'rm -rf "$WORK"' EXIT
[ ! -L "$ROOT" ] || fail 'The installation root must not be a symlink.'
if [ -e "$ROOT" ]; then
  [ -d "$ROOT" ] || fail 'The installation root is not a directory.'
  if [ "$(cat "$ROOT/.chroma-managed" 2>/dev/null || true)" != spoolsense-chroma-macos-v1 ]; then
    [ -z "$(ls -A "$ROOT")" ] || fail 'This folder is not a managed Chroma installation. Choose an empty folder.'
  fi
fi
mkdir -p "$ROOT"
printf '%s\n' spoolsense-chroma-macos-v1 > "$ROOT/.chroma-managed"
mkdir -p "$ROOT/tools" "$ROOT/logs"
LOG="$ROOT/logs/install.log"
printf 'Installing Chroma. Detailed output: %s\n' "$LOG"
ASSET="uv-$TARGET.tar.gz"
URL="https://github.com/astral-sh/uv/releases/download/$UV_VERSION"
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "$URL/$ASSET" -o "$WORK/$ASSET" 2>>"$LOG" || fail "Could not download uv. See $LOG"
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "$URL/$ASSET.sha256" -o "$WORK/checksum" 2>>"$LOG" || fail "Could not download uv checksum. See $LOG"
EXPECTED=$(cut -d' ' -f1 "$WORK/checksum")
ACTUAL=$(shasum -a 256 "$WORK/$ASSET" | cut -d' ' -f1)
[ "$EXPECTED" = "$ACTUAL" ] || fail 'uv checksum did not match; installation stopped'
tar -xzf "$WORK/$ASSET" -C "$WORK" >>"$LOG" 2>&1
cp "$WORK/uv-$TARGET/uv" "$ROOT/tools/uv.new"
chmod 700 "$ROOT/tools/uv.new"
mv "$ROOT/tools/uv.new" "$ROOT/tools/uv"
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "https://codeload.github.com/SpoolSense/spoolsense-chroma/tar.gz/$REF" -o "$WORK/chroma.tar.gz" 2>>"$LOG" || fail "Could not download Chroma. See $LOG"
mkdir "$WORK/source"
tar -xzf "$WORK/chroma.tar.gz" --strip-components=1 -C "$WORK/source" >>"$LOG" 2>&1
[ -f "$WORK/source/scripts/macos-manager.py" ] || fail 'This ref does not include the Mac installer yet. Select the installer branch.'
export UV_PYTHON_INSTALL_DIR="$ROOT/python"
export UV_CACHE_DIR="$ROOT/cache"
export UV_PYTHON_PREFERENCE=only-managed
"$ROOT/tools/uv" python install --no-bin 3.12 >>"$LOG" 2>&1 || fail "Could not install Python. See $LOG"
ARGS=(install --root "$ROOT" --source "$WORK/source" --ref "$REF" --port "$PORT")
[ "$START" = 1 ] || ARGS+=(--no-start)
[ "$OPEN" = 1 ] || ARGS+=(--no-open)
[ -z "$LAUNCHER" ] || ARGS+=(--launcher "$LAUNCHER")
"$ROOT/tools/uv" run --no-project --python 3.12 "$WORK/source/scripts/macos-manager.py" "${ARGS[@]}"
