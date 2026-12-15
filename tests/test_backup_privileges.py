import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

UPDATER = Path(__file__).resolve().parents[1] / "scripts/update.sh"
pytestmark = pytest.mark.skipif(
    sys.platform != "linux"
    or getattr(os, "geteuid", lambda: -1)() != 0
    or not shutil.which("sudo"),
    reason="The backup privilege check needs Linux, root and sudo",
)


@pytest.mark.parametrize("unreadable", [False, True])
def test_backup_reads_as_service_user_and_publishes_as_root(unreadable):
    import pwd

    try:
        account = pwd.getpwnam("nobody")
    except KeyError:
        pytest.skip("The nobody account is unavailable")

    updater = UPDATER.read_text()
    body = updater.split("\nbackup_state() {\n", 1)[1].split("\n}\n", 1)[0]
    script = (
        """set -euo pipefail
ROOT=$1
ACCOUNT=nobody
OLD=backup-test-revision
say() { printf '%s\\n' "$*"; }
fail() { say "$*" >&2; exit 1; }
backup_state() {
"""
        + body
        + "\n}\nbackup_state\n"
    )

    # pytest's own temporary directory may be private to root.
    with tempfile.TemporaryDirectory(
        prefix="chroma-backup-privileges-", dir="/tmp"
    ) as directory:
        root = Path(directory)
        source = root / "var/lib/spoolsense-chroma"
        source.mkdir(parents=True)
        for parent in (root, root / "var", root / "var/lib"):
            parent.chmod(0o755)
        os.chown(source, account.pw_uid, account.pw_gid)
        source.chmod(0o700)
        measurement = source / "measurements.json"
        measurement.write_text("saved measurement")
        os.chown(measurement, account.pw_uid, account.pw_gid)
        measurement.chmod(0o600)
        if unreadable:
            private = source / "admin-only.txt"
            private.touch(mode=0o600)

        result = subprocess.run(
            ["bash", "-c", script, "backup-test", directory],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        destination = root / "var/backups/spoolsense-chroma"
        assert result.returncode == int(unreadable), result.stdout + result.stderr
        if unreadable:
            assert "Data backup failed" in result.stderr
            assert list(destination.iterdir()) == []
            return

        (backup,) = destination.iterdir()
        for folder in (destination, backup):
            assert folder.stat().st_uid == 0
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        for file in (backup / "data.tar", backup / "manifest.json"):
            assert file.stat().st_uid == 0
            assert stat.S_IMODE(file.stat().st_mode) == 0o600
        with (
            tarfile.open(backup / "data.tar") as archive,
            archive.extractfile("data/measurements.json") as saved,
        ):
            assert saved.read() == b"saved measurement"
