import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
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
        self.stub(
            "git",
            'if [[ "$*" == *"ls-remote --exit-code"* ]]; then\n'
            ' test "$GIT_CONFIG_GLOBAL" = /dev/null || exit 1\n'
            ' test "$GIT_CONFIG_COUNT" = 0 || exit 1\n'
            ' test "$2" != "$APP" || exit 1\n'
            ' printf "%s\\trefs/heads/dev\\n" "$OFFICIAL_SHA"; exit 0\n'
            'fi\nexec "' + self.git_binary + '" "$@"\n',
        )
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
        # Match GNU readlink -m on development hosts with BSD readlink.
        readlink = self.bin / "readlink"
        readlink.write_text(
            "#!" + sys.executable + "\nimport os,sys\n"
            "assert sys.argv[1] == '-m'\nprint(os.path.realpath(sys.argv[2]))\n"
        )
        readlink.chmod(0o755)
        self.stub(
            "install",
            """args=()
while [ $# -gt 0 ]; do
 case "$1" in -o|-g) shift 2 ;; *) args+=("$1"); shift ;; esac
done
exec /usr/bin/install "${args[@]}"
""",
        )
        flock = self.bin / "flock"
        flock.write_text(
            "#!" + sys.executable + "\nimport fcntl,sys\n"
            "try: fcntl.flock(int(sys.argv[-1]),fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
            "except BlockingIOError: sys.exit(1)\n"
        )
        flock.chmod(0o755)
        self.stub(
            "sudo",
            """if [ "${1:-}" = -v ]; then exit 0; fi
if [ "${FAIL_BACKUP_READER:-0}" = 1 ] && [ "${5:-}" = -I ] && [ "${6:-}" = -c ]; then exit 1; fi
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
 stop)
  if [ "${FAIL_STOP_NEW:-0}" = 1 ] && [ "$(cat "$APP/version.txt")" = two ]; then exit 1; fi
  rm -f "$ACTIVE" ;;
 show)
  case "$*" in
   *ActiveState*) if [ -f "$ACTIVE" ]; then echo active; else echo inactive; fi ;;
   *ExecStart*) echo "argv[]= chroma --host ${EFFECTIVE_HOST:-127.0.0.1} --port ${EFFECTIVE_PORT:-8123} ;" ;;
   *Environment*) echo "CHROMA_ALLOWED_HOSTS=${ALLOWED_HOSTS:-localhost,127.0.0.1}" ;;
  esac ;;
 start)
  if [ "${FAIL_START:-0}" = 1 ] && [ "$(cat "$APP/version.txt")" = two ]; then exit 1; fi
  touch "$ACTIVE" ;;
esac
""",
        )
        self.stub(
            "curl",
            """if [[ "$*" == *raw.githubusercontent.com* ]]; then
 while [ $# -gt 0 ]; do
  if [ "$1" = -o ]; then printf '#!/bin/bash\\nexit 0\\n' > "$2"; break; fi
  shift
 done
 exit 0
fi
if [ -n "${EXPECT_URL:-}" ] && [[ "$*" != *"$EXPECT_URL"* ]]; then exit 22; fi
if [ "${FAIL_READY:-0}" = 1 ] && [ "$(cat "$APP/version.txt")" = two ]; then exit 22; fi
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
            OFFICIAL_SHA=self.new,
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


def completed_backups(host):
    directory = host.root / "var/backups/spoolsense-chroma"
    return sorted(path for path in directory.iterdir() if not path.name.startswith("."))


def test_update_backup_restores_committed_sqlite_wal_and_private_settings(host, tmp_path):
    data = host.measurement.parent
    settings = data / "connection-settings.json"
    settings.write_text('{"token":"test-only-secret"}')
    database = data / "colors.sqlite3"
    # Keep the connection open so committed data remains in the WAL during backup.
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE measurements (value TEXT)")
        db.execute("INSERT INTO measurements VALUES ('retained reading')")
        db.commit()
        assert database.with_name(database.name + "-wal").is_file()
        result = host.run()
        assert result.returncode == 0, result.stdout + result.stderr
        backup, = completed_backups(host)
        assert backup.stat().st_mode & 0o777 == 0o700
        assert all(p.stat().st_mode & 0o077 == 0 for p in backup.iterdir())
        manifest = json.loads((backup / "manifest.json").read_text())
        assert manifest["revision"] == host.old
        assert "colors.sqlite3-wal" in manifest["files"]
        restored = tmp_path / "restored"
        with tarfile.open(backup / "data.tar") as archive:
            archive.extractall(restored, filter="data")
        with sqlite3.connect(restored / "data/colors.sqlite3") as recovered:
            assert recovered.execute("SELECT value FROM measurements").fetchall() == [
                ("retained reading",)
            ]
        assert (restored / "data/connection-settings.json").read_bytes() == settings.read_bytes()
    assert str(backup) in result.stdout
    assert "test-only-secret" not in result.stdout + result.stderr
    calls = host.log.read_text()
    assert calls.index("systemctl stop") < calls.index("sudo python3") < calls.index("checkout --detach")
    assert any(
        line.startswith("sudo -u spoolsense-chroma -H ") and line.endswith(" -I -c import hashlib")
        for line in calls.splitlines()
    )
    assert host.run().returncode == 0
    assert completed_backups(host) == [backup]


@pytest.mark.parametrize("running", [False, True])
def test_backup_failure_aborts_before_code_changes_and_preserves_service_state(host, running):
    if not running:
        host.active.unlink()
    host.stub("python3", "echo 'Backup could not be written' >&2; exit 1")
    result = host.run()
    assert result.returncode != 0
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old
    assert host.active.exists() == running
    assert "uv sync" not in host.log.read_text()
    assert "Data backup failed" in result.stderr
    assert "Chroma updated" not in result.stdout


def test_backup_refuses_special_files_without_publishing_incomplete_backup(host):
    os.mkfifo(host.measurement.parent / "unexpected-pipe")
    result = host.run()
    assert result.returncode != 0
    assert completed_backups(host) == []
    assert host.active.exists()
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old


def test_backup_reader_failure_leaves_no_archive_and_restarts_service(host):
    result = host.run(FAIL_BACKUP_READER="1")
    assert result.returncode != 0
    assert "Data backup failed" in result.stderr
    assert list((host.root / "var/backups/spoolsense-chroma").iterdir()) == []
    assert host.active.exists()
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old


@pytest.mark.parametrize("failure", ["FAIL_SYNC", "FAIL_START", "FAIL_READY"])
def test_completed_backup_is_retained_after_update_recovery(host, failure):
    result = host.run(**{failure: "1"})
    assert result.returncode != 0
    backup, = completed_backups(host)
    assert str(backup) in result.stderr
    assert (backup / "data.tar").is_file()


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


def test_installer_delegates_only_to_trusted_entry(host):
    installer = UPDATER.with_name("install.sh")
    subprocess.run(["bash", "-n", str(UPDATER)], check=True)
    command = host.root / "usr/local/bin/spoolsense-chroma-update"
    command.parent.mkdir(parents=True)
    shutil.copy2(UPDATER, command)
    command.chmod(0o755)
    result = subprocess.run(
        ["bash", str(installer), "--update", "--help"],
        env=dict(os.environ, CHROMA_INSTALL_ROOT=str(host.root)),
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0
    assert b"--yes" in result.stdout


def test_checked_out_files_remain_readable_to_login_user(host):
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (host.app / "added.txt").stat().st_mode & 0o044 == 0o044


def test_ignored_local_file_is_not_overwritten(host):
    (host.app / ".git/info/exclude").write_text("added.txt\n")
    (host.app / "added.txt").write_text("private setting")
    result = host.run()
    assert result.returncode != 0
    assert (host.app / "added.txt").read_text() == "private setting"
    assert host.active.exists()


def test_effective_service_address_and_port_are_used(host):
    result = host.run(
        EFFECTIVE_PORT="8555",
        EFFECTIVE_HOST="192.0.2.5",
        EXPECT_URL="http://192.0.2.5:8555/api/config",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "http://192.0.2.5:8555/api/config" in host.log.read_text()


def test_recovery_never_changes_code_under_running_service(host):
    result = host.run(FAIL_READY="1", FAIL_STOP_NEW="1")
    assert result.returncode != 0
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.new
    assert host.active.exists()
    assert (
        sum(line.startswith("uv sync ") for line in host.log.read_text().splitlines())
        == 1
    )
    assert "code and dependencies were left unchanged" in result.stderr


def test_failed_update_restores_original_branch(host):
    result = host.run(FAIL_SYNC="1")
    assert result.returncode != 0
    assert (
        host.git("-C", str(host.app), "symbolic-ref", "--short", "HEAD").strip()
        == "dev"
    )


def test_failed_git_status_stops_before_service_changes(host):
    host.stub(
        "git",
        'if [[ "$*" == *"status --porcelain"* ]]; then exit 1; fi\n'
        + 'exec "'
        + host.git_binary
        + '" "$@"\n',
    )
    result = host.run()
    assert result.returncode != 0
    assert "systemctl stop" not in host.log.read_text()
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old


def test_concurrent_update_is_refused(host):
    import fcntl

    lock = host.root / "run/spoolsense-chroma-updater/update.lock"
    lock.parent.mkdir(parents=True)
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = host.run()
    assert result.returncode != 0
    assert "already running" in result.stderr
    assert "systemctl stop" not in host.log.read_text()


def test_effective_allowed_host_is_used_for_readiness(host):
    result = host.run(ALLOWED_HOSTS="chroma.example.com")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "-H Host: chroma.example.com" in host.log.read_text()


def test_service_remote_cannot_choose_privileged_updater_revision(host):
    (host.origin / "version.txt").write_text("untrusted")
    host.commit()
    untrusted = host.git("-C", str(host.origin), "rev-parse", "HEAD").strip()
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.new
    calls = host.log.read_text()
    assert f"/{host.new}/scripts/update.sh" in calls
    assert f"/{untrusted}/scripts/update.sh" not in calls
    lock = host.root / "run/spoolsense-chroma-updater/update.lock"
    assert lock.stat().st_mode & 0o777 == 0o644


def test_invalid_official_revision_stops_before_download_or_service_change(host):
    host.new = "invalid"
    result = host.run()
    assert result.returncode != 0
    assert "Invalid official update revision" in result.stderr
    assert "raw.githubusercontent.com" not in host.log.read_text()
    assert "systemctl stop" not in host.log.read_text()


def test_updater_install_failure_does_not_report_success(host):
    original = (host.bin / "install").read_text()
    (host.bin / "install").write_text(
        original.replace(
            'args=()',
            'if [[ "$*" == *spoolsense-chroma-update.new* ]]; then exit 1; fi\nargs=()',
        )
    )
    result = host.run()
    assert result.returncode != 0
    assert "Chroma updated" not in result.stdout
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old




def test_privileged_backup_ignores_modules_in_working_directory(host, monkeypatch):
    planted = host.app / "json.py"
    planted.write_text("raise RuntimeError('Untrusted module imported')\n")
    monkeypatch.chdir(host.app)
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(completed_backups(host)) == 1
    assert "sudo python3 -I - " in host.log.read_text()
    assert planted.read_text() == "raise RuntimeError('Untrusted module imported')\n"

@pytest.mark.parametrize("fail_sync", [False, True])
def test_update_rebuilds_legacy_runtime_and_preserves_data(host, fail_sync):
    legacy = host.root / "var/lib/spoolsense-chroma/.local/share/uv/python/bin/python3.12"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy interpreter fixture")
    venv = host.app / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin/python").symlink_to(legacy)
    (venv / "old-marker").write_text("original environment")
    uv = host.app / ".local/bin/uv"
    uv.write_text(uv.read_text().replace("exit 0", '''mkdir -p "$UV_PYTHON_INSTALL_DIR/bin" .venv/bin
printf new > "$UV_PYTHON_INSTALL_DIR/bin/python3.12"
ln -sf "$UV_PYTHON_INSTALL_DIR/bin/python3.12" .venv/bin/python
exit 0'''))
    result = host.run(FAIL_SYNC="1" if fail_sync else "0")
    assert result.returncode == int(fail_sync), result.stdout + result.stderr
    assert host.measurement.read_text() == "preserve me"
    assert legacy.read_text() == "legacy interpreter fixture"
    assert (venv / "bin/python").resolve().is_relative_to(host.app / ".local/share/uv/python")
    retained = list((host.app / ".local").glob("previous-venv.*/venv/old-marker"))
    assert retained and retained[0].read_text() == "original environment"
    calls = host.log.read_text()
    assert f"sudo -u spoolsense-chroma readlink -m {host.app}/.venv/bin/python" in calls
    assert f"UV_CACHE_DIR={host.app}/.local/cache/uv" in calls
    assert f"UV_PYTHON_INSTALL_DIR={host.app}/.local/share/uv/python" in calls


def test_update_runtime_directory_creation_uses_service_account(host):
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (
        f"sudo -u spoolsense-chroma install -d -m 0700 {host.app}/.local/cache/uv"
        f" {host.app}/.local/share/uv/python"
    ) in host.log.read_text()


def test_update_recovers_environment_with_missing_legacy_runtime(host):
    legacy = host.root / "var/lib/spoolsense-chroma/.local/share/uv/python/missing/bin/python3.12"
    venv = host.app / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin/python").symlink_to(legacy)
    (venv / "old-marker").write_text("broken old environment")
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert host.measurement.read_text() == "preserve me"
    retained = list((host.app / ".local").glob("previous-venv.*/venv/old-marker"))
    assert retained and retained[0].read_text() == "broken old environment"


@pytest.mark.parametrize("running", [True, False])
def test_stable_update_preserves_measurements_and_service_state(host, running):
    host.git("-C", str(host.origin), "branch", "main")
    config = host.root / "etc/spoolsense-chroma/installer.conf"
    config.write_text(config.read_text().replace("channel=dev", "channel=main"))
    stub = host.bin / "git"
    stub.write_text(stub.read_text().replace("refs/heads/dev", "refs/heads/main"))
    if not running:
        host.active.unlink()
    result = host.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.new
    assert host.measurement.read_text() == "preserve me"
    assert host.active.exists() == running
    calls = host.log.read_text()
    assert "refs/heads/main" in calls
    assert "fetch origin main" in calls
    assert "fetch origin dev" not in calls
    assert len(completed_backups(host)) == 1


def test_update_rejects_official_revision_from_wrong_channel(host):
    config = host.root / "etc/spoolsense-chroma/installer.conf"
    config.write_text(config.read_text().replace("channel=dev", "channel=main"))
    result = host.run()
    assert result.returncode != 0
    assert "Invalid official update revision" in result.stderr
    assert host.git("-C", str(host.app), "rev-parse", "HEAD").strip() == host.old
    assert host.measurement.read_text() == "preserve me"
    assert "systemctl stop" not in host.log.read_text()
