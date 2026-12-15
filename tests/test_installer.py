import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts/install.sh"
REPO_URL = "https://github.com/SpoolSense/spoolsense-chroma.git"
YES = ["", "", "", "", "y"]

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="The installer targets Debian"
)

PROLOGUE = """#!/bin/bash
name=${0##*/}
echo "$name $*" >> "$STUB_LOG"
case ",${STUB_FAIL:-}," in *",$name,"* | *",$name ${1:-},"*) exit 1 ;; esac
"""

STUBS = {
    "sudo": """if [ "${1:-}" = -v ]; then exit 0; fi
while [ $# -gt 0 ]; do
  case "$1" in -u) shift 2 ;; -H) shift ;; *) break ;; esac
done
exec "$@"
""",
    "id": """echo "${STUB_UID:-1000}"
""",
    "dpkg": """echo "${STUB_ARCH:-arm64}"
""",
    "getent": """case "$1" in
  passwd) [ -n "${STUB_PASSWD:-}" ] || exit 2; echo "$STUB_PASSWD" ;;
  group) [ -z "${STUB_NO_DIALOUT:-}" ] || exit 2; echo "dialout:x:20:" ;;
esac
""",
    "stat": """echo "${STUB_OWNER:-spoolsense-chroma}"
""",
    "find": """if [[ "$*" == *"! -user spoolsense-chroma"* ]]; then exit 0; fi
exec /usr/bin/find "$@"
""",
    "ss": """printf '%s' "${STUB_SS:-}"
""",
    "systemctl": """case "$1" in
  is-active) exit "${STUB_ACTIVE:-3}" ;;
  show) echo "ActiveState=failed" ;;
esac
""",
    "git": """if [ "$1" = clone ]; then
  for dest; do :; done
  mkdir -p "$dest/.git" "$dest/deploy"
  printf 'ref: refs/heads/%s\\n' "$3" > "$dest/.git/HEAD"
  cp "$STUB_SOURCE/pyproject.toml" "$dest/"
  cp "$STUB_SOURCE/deploy/spoolsense-chroma.service" "$dest/deploy/"
elif [ "$1" = -c ] && [ "$5" = symbolic-ref ]; then
  head=$(cat "$4/.git/HEAD") || exit 1
  case "$head" in
    'ref: refs/heads/'*) echo "${head#ref: refs/heads/}" ;;
    *) exit 1 ;;
  esac
fi
""",
    "install": """args=()
while [ $# -gt 0 ]; do
  case "$1" in -o | -g) shift 2 ;; *) args+=("$1"); shift ;; esac
done
exec /usr/bin/install "${args[@]}"
""",
    "uv": """if [ "${1:-}" = --version ]; then echo "uv ${STUB_UV_VERSION:-0.12.3}"; fi
""",
    "curl": """out="" url=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out=$2; shift ;; http*) url=$1 ;; esac
  shift
done
case "$url" in
  *.tar.gz) [ -n "${STUB_UV_ARCHIVE:-}" ] || exit 22; cp "$STUB_UV_ARCHIVE" "$out" ;;
  *.sha256) echo "${STUB_UV_SHA:-}  uv.tar.gz" > "$out" ;;
  *) exit "${STUB_CURL_READY:-0}" ;;
esac
""",
    "useradd": "",
    "usermod": "",
    "systemd-analyze": "",
    "sleep": "",
}


class Host:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.root = tmp_path / "root"
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "calls.log"
        self.app = self.root / "opt/spoolsense-chroma"
        self.state = self.root / "var/lib/spoolsense-chroma"
        self.unit = self.root / "etc/systemd/system/spoolsense-chroma.service"
        self.dropin_dir = self.unit.with_name(self.unit.name + ".d")
        self.dropin = self.dropin_dir / "10-spoolsense-installer.conf"
        self.config = self.root / "etc/spoolsense-chroma/installer.conf"
        self.passwd = f"spoolsense-chroma:x:999:999::{self.state}:/usr/sbin/nologin"
        self.unit.parent.mkdir(parents=True)
        (self.root / "run/systemd/system").mkdir(parents=True)
        (self.root / "etc/os-release").write_text("ID=debian\n")
        self.bin.mkdir()
        for name, body in STUBS.items():
            stub = self.bin / name
            stub.write_text(PROLOGUE + body)
            stub.chmod(0o755)

    def run(self, answers, *, args=(), **env):
        self.log.write_text("")
        result = subprocess.run(
            ["bash", str(INSTALLER), *args],
            check=False,
            input="".join(f"{answer}\n" for answer in answers),
            env={
                "PATH": f"{self.bin}:/usr/bin:/bin",
                "HOME": str(self.tmp),
                "CHROMA_INSTALL_ROOT": str(self.root),
                "STUB_LOG": str(self.log),
                "STUB_SOURCE": str(ROOT),
                **env,
            },
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
        )
        return result.returncode, result.stdout, self.log.read_text().splitlines()

    def sync_call(self, extras=""):
        return (
            f"sudo -u spoolsense-chroma -H env UV_CACHE_DIR={self.app}/.local/cache/uv"
            f" UV_PYTHON_INSTALL_DIR={self.app}/.local/share/uv/python {self.app}/.local/bin/uv sync --locked"
            f" --python 3.12 --managed-python --no-dev{extras}"
        )

    def uv_archive(self, asset="aarch64"):
        name = f"uv-{asset}-unknown-linux-gnu"
        archive = self.tmp / f"{name}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(self.bin / "uv", arcname=f"{name}/uv")
        return {
            "STUB_UV_VERSION": "0.1.0",
            "STUB_UV_ARCHIVE": str(archive),
            "STUB_UV_SHA": hashlib.sha256(archive.read_bytes()).hexdigest(),
        }


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def privileged(calls):
    return [call for call in calls if call.startswith("sudo")]


def test_installer_is_executable_and_parses():
    assert os.access(INSTALLER, os.X_OK)
    subprocess.run(["bash", "-n", str(INSTALLER)], check=True)


@pytest.mark.parametrize("failure", ["foreign", "unreadable"])
def test_rerun_checks_nested_ownership_before_stopping_or_syncing(host, failure):
    code, output, _ = host.run(YES)
    assert code == 0, output
    foreign = host.app / ".venv/lib/serial/__pycache__"
    stub = host.bin / "find"
    stub.write_text(PROLOGUE + (
        'if [[ "$*" == *"! -user spoolsense-chroma"* ]]; then\n'
        ' test "$3" = -path || exit 3\n'
        f' test "$4" = "{host.app}/.local/bin/uv" || exit 3\n'
        + (' echo "' + str(foreign) + '"; exit 0\n' if failure == "foreign" else ' exit 1\n')
        + 'fi\nexec /usr/bin/find "$@"\n'
    ))
    stub.chmod(0o755)
    code, output, calls = host.run(YES, STUB_PASSWD=host.passwd, STUB_ACTIVE="0")
    assert code != 0
    assert "Chroma was not stopped" in output
    assert not any("systemctl stop" in call or "uv sync" in call for call in calls)
    assert not any(call.startswith("chown ") for call in calls)
    if failure == "foreign":
        assert str(foreign) in output
        assert "-exec chown -h" in output


def test_installer_passes_shellcheck():
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        pytest.skip("ShellCheck is not installed")
    subprocess.run([shellcheck, str(INSTALLER)], check=True)


def test_fresh_install_defaults_to_this_host_only(host):
    code, out, calls = host.run(YES)
    assert code == 0, out
    assert "Setup finished." in out
    assert (
        f"useradd --system --user-group --no-create-home --home-dir {host.state}"
        " --shell /usr/sbin/nologin spoolsense-chroma"
    ) in calls
    assert (
        f"sudo -u spoolsense-chroma -H git clone --branch main {REPO_URL} {host.app}"
        in calls
    )
    assert host.sync_call() in calls
    assert f"sudo install -D -m 0755 {host.bin}/uv {host.app}/.local/bin/uv" in calls
    assert not any(".tar.gz" in call for call in calls)
    assert (
        host.unit.read_text()
        == (ROOT / "deploy/spoolsense-chroma.service").read_text()
    )
    assert not host.dropin.exists()
    assert host.config.read_text() == (
        "access=local\nhosts=\nport=8000\nscanner=0\nrfid=0\nchannel=main\n"
    )
    assert "sudo systemctl enable spoolsense-chroma.service" in calls
    assert "sudo systemctl restart spoolsense-chroma.service" in calls
    assert "curl -fs --max-time 3 -o /dev/null http://127.0.0.1:8000/" in calls
    assert "ssh -N -L 8000:127.0.0.1:8000" in out
    assert not any(call.startswith("usermod") for call in calls)
    assert "0.0.0.0" not in out


def test_debian_family_is_accepted(host):
    (host.root / "etc/os-release").write_text("ID=raspbian\nID_LIKE=debian\n")
    code, out, _ = host.run(YES)
    assert code == 0, out


def test_network_access_needs_named_hosts(host):
    code, out, calls = host.run(
        ["y", " Chroma.Example.com, 192.0.2.10 ", "8010", "", "", "y"]
    )
    assert code == 0, out
    assert host.dropin.read_text() == (
        "# Written by scripts/install.sh. Run it again to change these values.\n"
        "[Service]\n"
        "ExecStart=\n"
        f"ExecStart={host.app}/.venv/bin/spoolsense-chroma --host 0.0.0.0 --port 8010\n"
        "Environment=CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,"
        "chroma.example.com,192.0.2.10\n"
    )
    assert "hosts=chroma.example.com,192.0.2.10\n" in host.config.read_text()
    assert "port=8010\n" in host.config.read_text()
    assert "no login" in out
    assert "http://chroma.example.com:8010" in out
    assert "curl -fs --max-time 3 -o /dev/null http://127.0.0.1:8010/" in calls


@pytest.mark.parametrize(
    "hosts",
    [
        "",
        "localhost",
        "*",
        "*.example.com",
        "0.0.0.0",
        "256.1.1.1",
        "1.2.3",
        "exa mple.com",
        "-bad.example.com",
        "chroma.example.com/path",
        "http://chroma.example.com",
        "[::1]",
    ],
)
def test_network_access_rejects_unusable_hosts(host, hosts):
    code, out, calls = host.run(["y", hosts, "", "", "", "y"])
    assert code != 0
    assert "No changes were made." in out
    assert "Setup finished." not in out
    assert privileged(calls) == []
    assert not host.unit.exists() and not host.config.exists()


@pytest.mark.parametrize(
    ("scanner", "rfid", "extras"),
    [
        ("y", "", " --extra scanner"),
        ("", "y", " --extra rfid"),
        ("y", "y", " --extra scanner --extra rfid"),
    ],
)
def test_optional_extras_are_installed_and_kept_on_rerun(host, scanner, rfid, extras):
    code, out, calls = host.run(["", "", scanner, rfid, "y"])
    assert code == 0, out
    assert host.sync_call(extras) in calls
    assert ("sudo usermod -aG dialout spoolsense-chroma" in calls) == (scanner == "y")
    saved = host.config.read_text()
    assert f"scanner={int(scanner == 'y')}\nrfid={int(rfid == 'y')}\n" in saved

    code, out, calls = host.run(YES, STUB_PASSWD=host.passwd)
    assert code == 0, out
    assert host.sync_call(extras) in calls
    assert host.config.read_text() == saved
    assert not any("git clone" in call or "useradd" in call for call in calls)


def test_rerun_keeps_data_and_administrator_overrides(host):
    code, out, _ = host.run(["y", "chroma.example.com", "", "", "", "y"])
    assert code == 0, out
    assert host.dropin.exists()
    override = host.dropin_dir / "override.conf"
    kept = "[Service]\nEnvironment=FORWARDED_ALLOW_IPS=192.0.2.1\n"
    override.write_text(kept)
    assert host.state.is_dir()
    database = host.state / "colors.sqlite3"
    database.write_bytes(b"catalogue")

    code, out, calls = host.run(
        ["n", "", "", "", "y"],
        STUB_PASSWD=host.passwd,
        STUB_ACTIVE="0",
        STUB_SS="LISTEN 0 128 0.0.0.0:8000",
    )
    assert code == 0, out
    assert not host.dropin.exists()
    assert override.read_text() == kept
    assert database.read_bytes() == b"catalogue"
    assert "access=local\nhosts=\n" in host.config.read_text()
    stop = calls.index("sudo systemctl stop spoolsense-chroma.service")
    assert stop < calls.index(host.sync_call())
    assert not any(call.startswith("git") for call in calls)
    changed = [
        call
        for call in calls
        if call.startswith("systemctl ")
        and call.split()[1] in ("stop", "restart", "enable", "disable", "start")
    ]
    assert changed and all(call.endswith(" spoolsense-chroma.service") for call in changed)


def test_administrator_address_override_is_reported(host):
    host.dropin_dir.mkdir(parents=True)
    override = host.dropin_dir / "override.conf"
    kept = (
        "[Service]\nExecStart=\n"
        "ExecStart=/opt/spoolsense-chroma/.venv/bin/spoolsense-chroma --port 9000\n"
    )
    override.write_text(kept)
    code, out, _ = host.run(YES)
    assert code == 0, out
    assert str(override) in out
    assert override.read_text() == kept


def test_dropin_sorting_after_installer_file_still_takes_priority(host):
    code, out, _ = host.run(["y", "chroma.example.com", "", "", "", "y"])
    assert code == 0, out
    assert host.dropin.exists()
    late = host.dropin_dir / "20-late.conf"
    kept = "[Service]\nEnvironment=CHROMA_ALLOWED_HOSTS=localhost,192.0.2.9\n"
    late.write_text(kept)
    code, out, _ = host.run(["", "", "", "", "", "y"], STUB_PASSWD=host.passwd, STUB_ACTIVE="0")
    assert code == 0, out
    assert str(late) in out
    assert "takes priority over the answers given here" in out
    assert "sorts before" not in out
    assert late.read_text() == kept


def test_dropin_sorting_before_installer_file_is_overridden(host):
    code, out, _ = host.run(["y", "chroma.example.com", "", "", "", "y"])
    assert code == 0, out
    assert host.dropin.exists()
    early = host.dropin_dir / "00-early.conf"
    kept = (
        "[Service]\nExecStart=\n"
        "ExecStart=/opt/spoolsense-chroma/.venv/bin/spoolsense-chroma --port 9000\n"
    )
    early.write_text(kept)
    code, out, _ = host.run(["", "", "", "", "", "y"], STUB_PASSWD=host.passwd, STUB_ACTIVE="0")
    assert code == 0, out
    assert str(early) in out
    assert "sorts before" in out
    assert "takes priority over the answers given here" not in out
    assert early.read_text() == kept


@pytest.mark.parametrize(
    ("answers", "name", "body", "expected", "unexpected"),
    [
        (
            ["", "8100", "", "", "y"],
            "00-allowed.conf",
            "[Service]\nEnvironment=CHROMA_ALLOWED_HOSTS=localhost,192.0.2.7\n",
            "does not write an allowed hosts value, so the value in",
            "take priority over its",
        ),
        (
            ["", "8100", "", "", "y"],
            "00-address.conf",
            (
                "[Service]\nExecStart=\n"
                "ExecStart=/opt/spoolsense-chroma/.venv/bin/spoolsense-chroma --port 9000\n"
            ),
            "take priority over its address",
            "its allowed hosts",
        ),
        (
            ["y", "chroma.example.com", "", "", "", "y"],
            "00-both.conf",
            (
                "[Service]\nExecStart=\n"
                "ExecStart=/opt/spoolsense-chroma/.venv/bin/spoolsense-chroma --port 9000\n"
                "Environment=CHROMA_ALLOWED_HOSTS=localhost,192.0.2.7\n"
            ),
            "take priority over its address and allowed hosts",
            "",
        ),
        (
            ["y", "chroma.example.com", "", "", "", "y"],
            "00-allowed.conf",
            "[Service]\nEnvironment=CHROMA_ALLOWED_HOSTS=localhost,192.0.2.7\n",
            "take priority over its allowed hosts",
            "its address",
        ),
    ],
)
def test_dropin_sorting_before_installer_file_names_only_written_settings(
    host, answers, name, body, expected, unexpected
):
    host.dropin_dir.mkdir(parents=True)
    early = host.dropin_dir / name
    early.write_text(body)
    code, out, _ = host.run(answers)
    assert code == 0, out
    assert host.dropin.exists()
    assert str(early) in out
    assert "sorts before" in out
    assert expected in out
    if unexpected:
        assert unexpected not in out
    assert early.read_text() == body


def test_port_conflict_stops_before_any_change(host):
    code, out, calls = host.run(YES, STUB_SS="LISTEN 0 128 0.0.0.0:8000")
    assert code != 0
    assert "Port 8000 is already in use" in out
    assert "No changes were made." in out
    assert privileged(calls) == []


@pytest.mark.parametrize("port", ["80", "70000", "abc", "8000;id", "08000"])
def test_port_must_be_an_unprivileged_number(host, port):
    code, out, calls = host.run(["", port, "", "", "y"])
    assert code != 0
    assert "Port must be a number from 1024 to 65535" in out
    assert privileged(calls) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("os", "supports 64-bit Debian and Raspberry Pi OS"),
        ("arch", "needs a 64-bit system"),
        ("systemd", "systemd is not running"),
        ("root", "normal login user"),
    ],
)
def test_unsupported_systems_are_refused(host, change, message):
    env = {}
    if change == "os":
        (host.root / "etc/os-release").write_text('ID=fedora\nID_LIKE="rhel centos"\n')
    elif change == "arch":
        env["STUB_ARCH"] = "armhf"
    elif change == "systemd":
        (host.root / "run/systemd/system").rmdir()
    else:
        env["STUB_UID"] = "0"
    code, out, calls = host.run(YES, **env)
    assert code != 0
    assert message in out
    assert "No changes were made." in out
    assert privileged(calls) == []


@pytest.mark.parametrize(
    "case",
    ["account home", "login shell", "data owner", "program folder", "program owner"],
)
def test_incompatible_existing_install_is_left_alone(host, case):
    env = {}
    if case == "account home":
        env["STUB_PASSWD"] = "spoolsense-chroma:x:999:999::/home/other:/usr/sbin/nologin"
    elif case == "login shell":
        env["STUB_PASSWD"] = f"spoolsense-chroma:x:999:999::{host.state}:/bin/bash"
    elif case == "data owner":
        host.state.mkdir(parents=True)
        env["STUB_OWNER"] = "root"
    elif case == "program folder":
        host.app.mkdir(parents=True)
        (host.app / "notes.txt").write_text("keep")
    else:
        (host.app / ".git").mkdir(parents=True)
        shutil.copy(ROOT / "pyproject.toml", host.app)
        env["STUB_OWNER"] = "root"
    code, out, calls = host.run(YES, **env)
    assert code != 0
    assert "No changes were made." in out
    assert privileged(calls) == []
    if case == "program folder":
        assert (host.app / "notes.txt").read_text() == "keep"


@pytest.mark.parametrize(("arch", "asset"), [("arm64", "aarch64"), ("amd64", "x86_64")])
def test_missing_uv_is_downloaded_and_checked(host, arch, asset):
    code, out, calls = host.run(YES, STUB_ARCH=arch, **host.uv_archive(asset))
    assert code == 0, out
    url = (
        "https://github.com/astral-sh/uv/releases/download/0.12.3/"
        f"uv-{asset}-unknown-linux-gnu.tar.gz"
    )
    assert any(
        call.startswith("curl --proto =https --tlsv1.2 ") and call.endswith(" " + url)
        for call in calls
    )
    assert any(call.endswith(" " + url + ".sha256") for call in calls)
    assert (host.app / ".local/bin/uv").read_bytes() == (host.bin / "uv").read_bytes()
    assert host.sync_call() in calls


@pytest.mark.parametrize(
    ("env", "step", "message"),
    [
        ({"STUB_UV_VERSION": "0.1.0"}, "Install uv", "Could not download uv"),
        ("bad checksum", "Install uv", "did not match its published checksum"),
        ({"STUB_FAIL": "git clone"}, "Download the program", ""),
        ({"STUB_FAIL": "uv sync"}, "Install Python dependencies", ""),
        ({"STUB_FAIL": "systemd-analyze"}, "Install the service", ""),
        ({"STUB_FAIL": "systemctl restart"}, "Start Chroma", ""),
        (
            {"STUB_CURL_READY": "7"},
            "Wait for Chroma to answer",
            "did not answer on port 8000",
        ),
    ],
)
def test_failed_step_is_named_without_claiming_success(host, env, step, message):
    if env == "bad checksum":
        env = {**host.uv_archive(), "STUB_UV_SHA": "0" * 64}
    code, out, calls = host.run(YES, **env)
    assert code != 0
    assert f"Setup did not finish. Failed step: {step}." in out
    assert message in out
    assert "Setup finished." not in out
    assert "No changes were made." not in out
    assert "sudo journalctl -u spoolsense-chroma.service -n 50" in out
    assert not any(call.startswith("journalctl") for call in calls)
    probes = sum(call.startswith("curl -fs ") for call in calls)
    assert probes == (30 if step == "Wait for Chroma to answer" else 0)
    if step == "Install uv":
        assert not (host.app / ".local/bin/uv").exists()
    if step in ("Install uv", "Download the program", "Install Python dependencies"):
        assert not host.unit.exists()
        assert not any("systemctl enable" in call for call in calls)


def test_declining_the_plan_changes_nothing(host):
    code, out, calls = host.run(["", "", "", "", ""])
    assert code != 0
    assert "No changes were made." in out
    assert privileged(calls) == []


def test_sudo_refusal_changes_nothing(host):
    code, out, calls = host.run(YES, STUB_FAIL="sudo -v")
    assert code != 0
    assert "No changes were made." in out
    assert privileged(calls) == ["sudo -v"]


def test_saved_choices_are_never_run_as_shell(host):
    marker = host.tmp / "ran"
    host.config.parent.mkdir(parents=True)
    host.config.write_text(
        f"access=local\nport=8000; touch {marker}\nscanner=$(touch {marker})\n"
    )
    code, out, calls = host.run(YES)
    assert code != 0
    assert "installer.conf" in out
    assert "No changes were made." in out
    assert not marker.exists()
    assert privileged(calls) == []


def test_guides_describe_the_installer():
    script = INSTALLER.read_text()
    start = (ROOT / "docs/start-here.md").read_text()
    pi = start.split("\n## Raspberry Pi with Klipper\n")[1].split("\n## Docker")[0]
    for text in (
        "./scripts/install.sh",
        "/etc/spoolsense-chroma/installer.conf",
        "10-spoolsense-installer.conf",
        "raspberry-pi.md#native-service-on-the-printer-pi",
        "ssh -N -L 8000:127.0.0.1:8000",
    ):
        assert text in pi
    for question in (
        "Allow other devices on your network to open Chroma?",
        "Install TD1S scanner support?",
        "Install MQTT support for an RFID reader?",
    ):
        assert question in pi
        assert question in script
    for text in ("etc/spoolsense-chroma/installer.conf", "10-spoolsense-installer.conf"):
        assert text in script
    assert "sudo useradd" not in start
    assert "update.sh" not in start and "--update" not in start
    manual = (ROOT / "docs/raspberry-pi.md").read_text()
    assert "sudo useradd --system --user-group --no-create-home" in manual
    assert "start-here.md#raspberry-pi-with-klipper" in manual
    assert "./scripts/install.sh" in manual
    assert "update.sh" not in manual and "--update" not in manual




def test_uv_parents_use_service_ownership_for_later_preflight(host):
    code, out, calls = host.run(YES)
    assert code == 0, out
    assert f"sudo -u spoolsense-chroma install -d {host.app}/.local {host.app}/.local/bin" in calls

def test_fresh_install_keeps_runtime_out_of_private_state(host):
    code, out, calls = host.run(YES)
    assert code == 0, out
    assert host.state.stat().st_mode & 0o777 == 0o700
    assert list(host.state.iterdir()) == []
    assert (host.app / ".local/cache/uv").is_dir()
    assert (host.app / ".local/share/uv/python").is_dir()
    assert any("useradd" in call and "--no-create-home" in call for call in calls)
    assert host.sync_call() in calls


def test_runtime_directory_creation_uses_service_account(host):
    code, out, calls = host.run(YES)
    assert code == 0, out
    assert (
        f"sudo -u spoolsense-chroma install -d -m 0700 {host.app}/.local/cache/uv"
        f" {host.app}/.local/share/uv/python"
    ) in calls


@pytest.mark.parametrize("channel", ["main", "dev"])
def test_explicit_channel_is_saved_and_reused(host, channel):
    code, output, calls = host.run(YES, args=("--channel", channel))
    assert code == 0, output
    assert f"git clone --branch {channel} {REPO_URL} {host.app}" in calls
    assert f"channel={channel}\n" in host.config.read_text()
    code, output, calls = host.run(YES, STUB_PASSWD=host.passwd)
    assert code == 0, output
    assert f"channel={channel}\n" in host.config.read_text()
    assert not any("git clone" in call for call in calls)


def test_installer_refuses_silent_channel_switch(host):
    code, output, _ = host.run(YES, args=("--channel", "dev"))
    assert code == 0, output
    original = host.config.read_bytes()
    code, output, calls = host.run(YES, args=("--channel", "main"))
    assert code != 0
    assert "different channel" in output
    assert host.config.read_bytes() == original
    assert privileged(calls) == []


@pytest.mark.parametrize("args", [("--channel",), ("--channel", "invalid")])
def test_invalid_channel_is_rejected_before_changes(host, args):
    code, output, calls = host.run(YES, args=args)
    assert code != 0
    assert "--channel" in output
    assert privileged(calls) == []


@pytest.mark.parametrize("channel", ["main", "dev"])
def test_retry_recovers_channel_after_dependency_failure(host, channel):
    code, output, _ = host.run(
        YES, args=("--channel", channel), STUB_FAIL="uv sync"
    )
    assert code != 0, output
    assert not host.config.exists()
    code, output, calls = host.run(YES, STUB_PASSWD=host.passwd)
    assert code == 0, output
    assert f"channel={channel}\n" in host.config.read_text()
    assert not any("git clone" in call for call in calls)


@pytest.mark.parametrize("head", ["ref: refs/heads/feature", "a" * 40, None])
def test_retry_rejects_unknown_checkout_channel_without_changes(host, head):
    code, output, _ = host.run(YES, STUB_FAIL="uv sync")
    assert code != 0, output
    head_file = host.app / ".git/HEAD"
    if head is None:
        head_file.unlink()
    else:
        head_file.write_text(head + "\n")
    code, output, calls = host.run(YES, STUB_PASSWD=host.passwd)
    assert code != 0
    assert "No files were changed" in output
    assert not host.config.exists()
    assert privileged(calls) == []


def test_retry_refuses_explicit_channel_change_without_config(host):
    code, output, _ = host.run(
        YES, args=("--channel", "dev"), STUB_FAIL="uv sync"
    )
    assert code != 0, output
    code, output, calls = host.run(
        YES, args=("--channel", "main"), STUB_PASSWD=host.passwd
    )
    assert code != 0
    assert "different channel" in output
    assert not host.config.exists()
    assert privileged(calls) == []
