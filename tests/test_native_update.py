import os
import shutil
import subprocess
from pathlib import Path

import pytest

UPDATER = Path(__file__).resolve().parents[1] / "scripts/update.sh"


class UpdateHost:
    def __init__(self, directory):
        self.directory = directory
        self.root = directory / "root"
        self.app = self.root / "opt/spoolsense-chroma"
        self.origin = directory / "origin"
        self.bin = directory / "bin"
        self.log = directory / "commands.log"
        self.active = directory / "active"
        self.active.touch()
        self.bin.mkdir()
        self.env = dict(os.environ, HOME=str(directory), GIT_CONFIG_NOSYSTEM="1")
        self.git_binary = shutil.which("git")
        self.git("init", "-b", "dev", str(self.origin))
        self.git("-C", str(self.origin), "config", "user.email", "test@example.com")
        self.git("-C", str(self.origin), "config", "user.name", "Test")
        (self.origin / "version.txt").write_text("one")
        self.commit()
        self.git("clone", str(self.origin), str(self.app))
        self.old = self.git("-C", str(self.app), "rev-parse", "HEAD").strip()
        (self.origin / "version.txt").write_text("two")
        (self.origin / "added.txt").write_text("upstream file")
        self.commit()
        self.new = self.git("-C", str(self.origin), "rev-parse", "HEAD").strip()
        config = self.root / "etc/spoolsense-chroma/installer.conf"
        config.parent.mkdir(parents=True)
        config.write_text("channel=dev\nport=8123\nscanner=1\nrfid=1\n")
        data = self.root / "var/lib/spoolsense-chroma"
        data.mkdir(parents=True)
        self.measurement = data / "measurements.json"
        self.measurement.write_text("preserve me")
        override = (
            self.root / "etc/systemd/system/spoolsense-chroma.service.d/local.conf"
        )
        override.parent.mkdir(parents=True)
        override.write_text("custom settings")
        self.override = override
        self.stub("id", "echo 1000")
        self.stub("stat", "echo spoolsense-chroma")
        self.stub("sleep", "exit 0")
        self.stub(
            "sudo",
            """if [ "${1:-}" = -v ]; then exit 0; fi
while [ $# -gt 0 ]; do
 case "$1" in -u) shift 2 ;; -H) shift ;; *) break ;; esac
done
exec "$@"
""",
        )
        self.stub(
            "systemctl",
            """case "$1" in
 is-active) test -f "$ACTIVE" ;;
 stop) rm -f "$ACTIVE" ;;
 start)
  if [ "${FAIL_START:-0}" = 1 ] && [ "$(cat "$APP/version.txt")" = two ]; then exit 1; fi
  touch "$ACTIVE" ;;
esac
""",
        )
        self.stub(
            "curl",
            """if [ "${FAIL_READY:-0}" = 1 ] && [ "$(cat "$APP/version.txt")" = two ]; then exit 22; fi
exit 0
""",
        )
        uv = self.app / ".local/bin/uv"
        uv.parent.mkdir(parents=True)
        uv.write_text("""#!/bin/bash
echo "uv $*" >> "$COMMAND_LOG"
if [ "${FAIL_SYNC:-0}" = 1 ] && [ "$(cat version.txt)" = two ]; then exit 1; fi
exit 0
""")
        uv.chmod(0o755)

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(
            '#!/bin/bash\necho "' + name + ' $*" >> "$COMMAND_LOG"\n' + body
        )
        path.chmod(0o755)

    def git(self, *args):
        return subprocess.run(
            [self.git_binary, *args],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def commit(self):
        self.git("-C", str(self.origin), "add", ".")
        self.git(
            "-C",
            str(self.origin),
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "Test revision",
        )

    def run(self, **overrides):
        self.log.write_text("")
        env = dict(
            self.env,
            PATH=f"{self.bin}:{os.environ['PATH']}",
            CHROMA_INSTALL_ROOT=str(self.root),
            COMMAND_LOG=str(self.log),
            ACTIVE=str(self.active),
            APP=str(self.app),
            TMPDIR=str(self.directory),
            **overrides,
        )
        return subprocess.run(
            ["bash", str(UPDATER), "--yes"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture
def host(tmp_path):
    return UpdateHost(tmp_path)


def test_update_preserves_data_overrides_extras_and_restarts(host):
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.new
    assert host.measurement.read_text() == "preserve me"
    assert host.override.read_text() == "custom settings"
    assert host.active.exists()
    calls = host.log.read_text()
    assert "--extra scanner --extra rfid" in calls
    assert "http://127.0.0.1:8123/api/config" in calls
    result = host.run()
    assert result.returncode == 0
    assert "already up to date" in result.stdout
    assert "systemctl stop" not in host.log.read_text()


@pytest.mark.parametrize("failure", ["FAIL_SYNC", "FAIL_START", "FAIL_READY"])
def test_failed_update_restores_previous_version_and_running_service(host, failure):
    result = host.run(**{failure: "1"})
    assert result.returncode != 0
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old
    assert host.active.exists()
    assert host.measurement.read_text() == "preserve me"


def test_update_does_not_start_a_stopped_service(host):
    host.active.unlink()
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert not host.active.exists()
    assert "systemctl start" not in host.log.read_text()


def test_dirty_tracked_files_are_not_overwritten(host):
    (host.app / "version.txt").write_text("local change")
    result = host.run()
    assert result.returncode != 0
    assert (host.app / "version.txt").read_text() == "local change"
    assert "systemctl stop" not in host.log.read_text()


def test_untracked_conflicts_are_not_removed(host):
    (host.app / "added.txt").write_text("local file")
    result = host.run()
    assert result.returncode != 0
    assert (host.app / "added.txt").read_text() == "local file"
    assert host.active.exists()


def test_updater_runs_from_snapshot_and_installer_delegates(host):
    installer = UPDATER.with_name("install.sh")
    subprocess.run(["bash", "-n", str(UPDATER)], check=True)
    result = subprocess.run(
        ["bash", str(installer), "--update", "--help"], capture_output=True, check=False
    )
    assert result.returncode == 0
    assert b"--yes" in result.stdout
