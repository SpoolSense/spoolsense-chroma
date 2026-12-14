"""Exercise runtime setup with real Linux ownership instead of installer stubs."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or os.geteuid() != 0 or not shutil.which("runuser"),
    reason="Real runtime ownership needs a disposable root Linux environment",
)


def shell_function(source, name):
    start = f"{name}() {{"
    return start + source.split(start, 1)[1].split("\n}", 1)[0] + "\n}"


@pytest.mark.parametrize(
    ("script", "layout"),
    [
        ("install.sh", "fresh"),
        ("install.sh", "blocked"),
        ("update.sh", "fresh"),
        ("update.sh", "blocked"),
        ("update.sh", "legacy"),
        ("update.sh", "linked"),
    ],
)
def test_runtime_setup_runs_as_service_user(script, layout):
    import pwd

    account = pwd.getpwnam("nobody")
    source = (ROOT / "scripts" / script).read_text()
    functions = shell_function(source, "sync_dependencies")
    prepare = ""
    if layout in ("legacy", "linked"):
        functions += "\n" + shell_function(source, "repair_legacy_uv_parents")
        prepare = "\nrepair_legacy_uv_parents\n"
    with tempfile.TemporaryDirectory(prefix="chroma-runtime-") as directory:
        base = Path(directory)
        base.chmod(0o755)
        app = base / "app"
        app.mkdir()
        os.chown(app, account.pw_uid, account.pw_gid)
        local = app / ".local"
        uv = base / "uv"
        if layout == "blocked":
            local.mkdir()
            os.chown(local, account.pw_uid, account.pw_gid)
            (local / "cache").write_text("cannot create a directory here")
        elif layout in ("legacy", "linked"):
            legacy = local if layout == "legacy" else base / "other"
            (legacy / "bin").mkdir(parents=True)
            if layout == "linked":
                local.symlink_to(legacy, target_is_directory=True)
            uv = legacy / "bin/uv"
        uv.write_text('#!/bin/sh\ntouch "$APP_DIR/synced"\n')
        uv.chmod(0o755)
        harness = r'''set -eu
sudo() {
  if [ "${1:-}" = -u ]; then
    account=$2
    shift 2
    [ "${1:-}" != -H ] || shift
    runuser -u "$account" -- "$@"
  else
    "$@"
  fi
}
systemctl() { return 3; }
say() { :; }
''' + functions + prepare + "\nif sync_dependencies; then exit 0; else exit 1; fi\n"
        result = subprocess.run(
            ["bash", "-c", harness],
            env={**os.environ, "APP_DIR": str(app), "ROOT": str(base),
                 "ACCOUNT": account.pw_name, "UV": str(uv),
                 "UV_CACHE": str(app / ".local/cache/uv"),
                 "UV_PYTHON": str(app / ".local/share/uv/python"),
                 "SCANNER": "0", "RFID": "0", "NIX": "0", "SERVICE": "test"},
            capture_output=True, text=True, timeout=15, check=False,
        )
        succeeds = layout in ("fresh", "legacy")
        assert result.returncode == int(not succeeds), result.stdout + result.stderr
        assert (app / "synced").exists() == succeeds
        assert uv.stat().st_uid == 0
        if succeeds:
            for path in (local, *local.rglob("*")):
                if path != uv:
                    assert path.stat().st_uid == account.pw_uid, path
        elif layout == "linked":
            assert legacy.stat().st_uid == 0
            assert (legacy / "bin").stat().st_uid == 0
