import subprocess
import sys
from pathlib import Path

import pytest
from test_installer import YES, Host, privileged

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts/install.sh"

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="The installer targets Debian"
)


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


@pytest.mark.parametrize("port", ["1024", "65535", "8080"])
def test_port_boundaries_are_accepted(host, port):
    code, out, calls = host.run(["", port, "", "", "y"])
    assert code == 0, out
    assert f"port={port}\n" in host.config.read_text()
    assert f"curl -fs --max-time 3 -o /dev/null http://127.0.0.1:{port}/" in calls


@pytest.mark.parametrize("port", ["1023", "65536", "999", "100000"])
def test_port_outside_the_boundaries_is_rejected(host, port):
    code, out, calls = host.run(["", port, "", "", "y"])
    assert code != 0
    assert "Port must be a number from 1024 to 65535" in out
    assert "No changes were made." in out
    assert privileged(calls) == []


def test_local_access_on_a_non_default_port_writes_a_loopback_dropin(host):
    code, out, calls = host.run(["", "8010", "", "", "y"])
    assert code == 0, out
    assert host.dropin.read_text() == (
        "# Written by scripts/install.sh. Run it again to change these values.\n"
        "[Service]\n"
        "ExecStart=\n"
        f"ExecStart={host.app}/.venv/bin/spoolsense-chroma"
        " --host 127.0.0.1 --port 8010\n"
    )
    assert "Environment" not in host.dropin.read_text()
    saved = host.config.read_text()
    assert "access=local\nhosts=\nport=8010\n" in saved
    assert "curl -fs --max-time 3 -o /dev/null http://127.0.0.1:8010/" in calls


@pytest.mark.parametrize("answer", ["Y", "y", "YES", "Yes", "yEs"])
def test_yes_no_answers_accept_any_case(host, answer):
    code, out, _ = host.run(["", "", "", "", answer])
    assert code == 0, out


@pytest.mark.parametrize("answer", ["NO", "No", "n"])
def test_no_answers_accept_any_case(host, answer):
    code, out, calls = host.run([answer, "", "", "", "y"])
    assert code == 0, out
    assert "access=local\nhosts=\n" in host.config.read_text()
    assert "chroma.example.com" not in out
    assert not any("0.0.0.0" in call for call in calls)


def test_yes_no_question_rejects_anything_else(host):
    code, out, calls = host.run(["", "", "", "", "maybe"])
    assert code != 0
    assert "Answer y or n." in out
    assert "No changes were made." in out
    assert privileged(calls) == []


def test_end_of_input_keeps_every_shown_default(host):
    code, out, calls = host.run([])
    assert code != 0
    assert "No changes were made." in out
    assert privileged(calls) == []
    assert not host.unit.exists() and not host.config.exists()


def test_host_list_drops_localhost_and_duplicates_but_keeps_the_rest(host):
    hosts = "chroma.example.com, localhost, 127.0.0.1, CHROMA.EXAMPLE.COM, 192.0.2.10"
    code, out, _ = host.run(["y", hosts, "", "", "", "y"])
    assert code == 0, out
    assert "hosts=chroma.example.com,192.0.2.10\n" in host.config.read_text()
    assert host.dropin.read_text().endswith(
        "Environment=CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,"
        "chroma.example.com,192.0.2.10\n"
    )


@pytest.mark.parametrize("hosts", ["255.255.255.255", "10.0.0.1", "192.168.1.1"])
def test_usable_ipv4_addresses_are_accepted(host, hosts):
    code, out, _ = host.run(["y", hosts, "", "", "", "y"])
    assert code == 0, out
    assert f"hosts={hosts}\n" in host.config.read_text()


@pytest.mark.parametrize("hosts", ["1.2.3.256", "1.2.3.4.5"])
def test_unusable_ipv4_shapes_are_rejected(host, hosts):
    code, out, calls = host.run(["y", hosts, "", "", "", "y"])
    assert code != 0
    assert "No changes were made." in out
    assert privileged(calls) == []


def test_saved_lan_answers_become_the_defaults(host):
    host.config.parent.mkdir(parents=True)
    host.config.write_text(
        "access=lan\nhosts=chroma.example.com\nport=8010\n"
        "scanner=0\nrfid=0\nchannel=dev\n"
    )
    # Six prompts: the hosts question follows the kept lan answer.
    code, out, calls = host.run(["", "", "", "", "", "y"])
    assert code == 0, out
    assert "[Y/n]" in out
    assert "no login" in out
    assert host.dropin.read_text().endswith(
        "Environment=CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,chroma.example.com\n"
    )
    assert host.config.read_text() == (
        "access=lan\nhosts=chroma.example.com\nport=8010\n"
        "scanner=0\nrfid=0\nchannel=dev\n"
    )
    assert "curl -fs --max-time 3 -o /dev/null http://127.0.0.1:8010/" in calls


def test_saved_lan_access_without_hosts_is_refused(host):
    host.config.parent.mkdir(parents=True)
    host.config.write_text(
        "access=lan\nhosts=\nport=8000\nscanner=0\nrfid=0\nchannel=dev\n"
    )
    code, out, calls = host.run(["", "", "", "", "y"])
    assert code != 0
    assert "installer.conf" in out
    assert "No changes were made." in out
    assert privileged(calls) == []


def test_unknown_saved_keys_are_ignored(host):
    host.config.parent.mkdir(parents=True)
    host.config.write_text(
        "access=local\nhosts=\nport=8000\nscanner=0\nrfid=0\nchannel=dev\nbogus=x\n"
    )
    code, out, _ = host.run(YES)
    assert code == 0, out
    assert host.config.read_text() == (
        "access=local\nhosts=\nport=8000\nscanner=0\nrfid=0\nchannel=dev\n"
    )


@pytest.mark.parametrize(("version", "downloads"), [("0.12.2", True), ("1.0", False)])
def test_uv_suitability_boundary(host, version, downloads):
    env = {**host.uv_archive(), "STUB_UV_VERSION": version}
    code, out, calls = host.run(YES, **env)
    assert code == 0, out
    assert any(".tar.gz" in call for call in calls) == downloads
    installs = [
        c
        for c in calls
        if c.startswith("sudo install -D -m 0755 ")
        and c.endswith(f"{host.app}/.local/bin/uv")
    ]
    assert len(installs) == 1
    assert (host.root / "usr/local/bin/spoolsense-chroma-update").read_bytes() == (
        ROOT / "scripts/update.sh"
    ).read_bytes()
    if downloads:
        assert "Downloading uv 0.12.3" in out
    else:
        assert f"sudo install -D -m 0755 {host.bin}/uv {host.app}/.local/bin/uv" in calls
    assert (host.app / ".local/bin/uv").read_bytes() == (host.bin / "uv").read_bytes()


def test_missing_dialout_group_skips_usermod_with_a_note(host):
    code, out, calls = host.run(["", "", "y", "", "y"], STUB_NO_DIALOUT="1")
    assert code == 0, out
    assert "no dialout group" in out
    assert not any(call.startswith("usermod") for call in calls)
    assert host.sync_call(" --extra scanner") in calls


def test_installer_rejects_unknown_arguments(host):
    result = subprocess.run(
        ["bash", str(INSTALLER), "--unknown"],
        capture_output=True,
        text=True,
        timeout=30,
        env={
            "PATH": f"{host.bin}:/usr/bin:/bin",
            "HOME": str(host.tmp),
            "CHROMA_INSTALL_ROOT": str(host.root),
            "STUB_LOG": str(host.log),
        },
        check=False,
    )
    assert result.returncode != 0
    assert "takes no arguments" in result.stdout + result.stderr


def test_installer_update_requires_trusted_launcher_and_forwards_arguments(host):
    env = {
        "PATH": f"{host.bin}:/usr/bin:/bin",
        "HOME": str(host.tmp),
        "CHROMA_INSTALL_ROOT": str(host.root),
        "STUB_LOG": str(host.log),
    }
    command = ["bash", str(INSTALLER), "--update", "--yes"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "trusted updater is not installed" in result.stderr
    launcher = host.root / "usr/local/bin/spoolsense-chroma-update"
    launcher.parent.mkdir(parents=True)
    launcher.write_text('#!/bin/bash\nprintf "trusted:%s\\n" "$*"\n')
    launcher.chmod(0o755)
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert "trusted:--yes" in result.stdout


def test_port_check_runs_when_active_but_the_port_changed(host):
    host.config.parent.mkdir(parents=True)
    host.config.write_text(
        "access=local\nhosts=\nport=8000\nscanner=0\nrfid=0\nchannel=dev\n"
    )
    code, out, calls = host.run(
        ["", "8010", "", "", "y"],
        STUB_ACTIVE="0",
        STUB_SS="LISTEN 0 128 0.0.0.0:8010",
    )
    assert code != 0
    assert "Port 8010 is already in use" in out
    assert "No changes were made." in out
    assert privileged(calls) == []
