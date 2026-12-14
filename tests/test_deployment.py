import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app

ROOT = Path(__file__).resolve().parents[1]
OVERRIDE_EXAMPLE = (
    "services:\n"
    "  web:\n"
    "    devices:\n"
    '      - "/dev/ttyACM0:/dev/ttyACM0"\n'
    "    group_add:\n"
    '      - "20"'
)
IN_PLACE_EDIT = re.compile(r"`group_add`[^.]*in `compose\.yaml`")


def test_printer_pi_service_profile():
    raw = (ROOT / "deploy/spoolsense-chroma.service").read_text()
    unit = configparser.ConfigParser(interpolation=None, strict=False)
    unit.read_string(raw)
    service = unit["Service"]
    environment = dict(
        line.removeprefix("Environment=").split("=", 1)
        for line in raw.splitlines()
        if line.startswith("Environment=")
    )
    executable, *args = shlex.split(service["ExecStart"])
    work_dir = Path(service["WorkingDirectory"])
    state_dir = Path("/var/lib") / service["StateDirectory"]
    assert executable == str(work_dir / ".venv/bin/spoolsense-chroma")
    assert args == ["--host", "127.0.0.1", "--port", "8000"]
    assert environment["CHROMA_DB"] == str(state_dir / "colors.sqlite3")
    assert service["User"] == service["Group"] == "spoolsense-chroma"
    assert service["CPUQuota"] == "100%"
    assert int(service["Nice"]) >= 10
    for setting in (
        "CHROMA_COMPUTE_JOBS",
        "CHROMA_UPLOAD_CONCURRENCY",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "WEB_CONCURRENCY",
    ):
        assert environment[setting] == "1"
    guide = (ROOT / "docs/raspberry-pi.md").read_text()
    assert str(work_dir) in guide and str(state_dir) in guide


@pytest.mark.parametrize("scanner", [False, True])
@pytest.mark.parametrize("rfid", [False, True])
@pytest.mark.parametrize("nix", [False, True])
def test_docker_device_flags_select_locked_uv_extras(scanner, rfid, nix):
    dockerfile = (ROOT / "Dockerfile").read_text()
    settings = dict(
        line.removeprefix("ARG ").split("=", 1)
        for line in dockerfile.splitlines()
        if line.startswith("ARG ") and "=" in line
    )
    assert settings["CHROMA_INSTALL_SCANNER"] == "1"
    assert settings["CHROMA_INSTALL_RFID"] == "0"
    assert settings["CHROMA_INSTALL_NIX"] == "0"
    # Run the same shell block with a stub that records the arguments to uv.
    install = next(
        line.removeprefix("RUN ")
        for line in dockerfile.replace("\\\n", " ").splitlines()
        if line.startswith("RUN ") and "CHROMA_INSTALL_SCANNER" in line
    )
    settings["CHROMA_INSTALL_SCANNER"] = "1" if scanner else "0"
    if rfid:
        settings["CHROMA_INSTALL_RFID"] = "1"
    if nix:
        settings["CHROMA_INSTALL_NIX"] = "1"
    result = subprocess.run(
        ["sh", "-c", "uv() { printf '%s\\n' \"$@\"; }; " + install],
        env={**os.environ, **settings},
        text=True,
        capture_output=True,
        check=True,
    )
    expected = ["sync", "--locked", "--no-dev", "--no-editable"]
    if scanner:
        expected.extend(["--extra", "scanner"])
    if rfid:
        expected.extend(["--extra", "rfid"])
    if nix:
        expected.extend(["--extra", "nix"])
    assert result.stdout.splitlines() == expected


@pytest.mark.parametrize("scanner", [None, "0", "1"])
@pytest.mark.parametrize("rfid", [None, "1"])
@pytest.mark.parametrize("nix", [None, "1"])
def test_compose_forwards_device_build_arguments(scanner, rfid, nix):
    docker = shutil.which("docker")
    if (
        docker is None
        or subprocess.run(
            [docker, "compose", "version"], check=False, capture_output=True
        ).returncode
    ):
        pytest.skip("Docker Compose is not installed")
    env = os.environ.copy()
    for name, setting in (
        ("CHROMA_INSTALL_SCANNER", scanner),
        ("CHROMA_INSTALL_RFID", rfid),
        ("CHROMA_INSTALL_NIX", nix),
    ):
        if setting is None:
            env.pop(name, None)
        else:
            env[name] = setting
    result = subprocess.run(
        [docker, "compose", "--env-file", os.devnull, "config", "--format", "json"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    args = json.loads(result.stdout)["services"]["web"]["build"]["args"]
    assert args["CHROMA_INSTALL_SCANNER"] == ("1" if scanner is None else scanner)
    assert args["CHROMA_INSTALL_RFID"] == (rfid or "0")
    assert args["CHROMA_INSTALL_NIX"] == (nix or "0")


@pytest.mark.parametrize(
    ("allowed_hosts", "address", "expected_status"),
    [
        (None, "http://127.0.0.1:8000", 200),
        (None, "http://192.168.1.50:8000", 400),
        ("localhost,127.0.0.1,192.168.1.50", "http://192.168.1.50:8000", 200),
        ("localhost,127.0.0.1,192.168.1.50", "http://192.168.1.50:8001", 200),
        ("localhost,127.0.0.1,192.168.1.50", "http://192.168.1.51:8000", 400),
        ("localhost,127.0.0.1,192.168.1.50", "http://chroma.example.com:8000", 400),
    ],
)
def test_lan_address_must_be_listed_in_allowed_hosts(
    tmp_path, monkeypatch, allowed_hosts, address, expected_status
):
    if allowed_hosts is None:
        monkeypatch.delenv("CHROMA_ALLOWED_HOSTS", raising=False)
    else:
        monkeypatch.setenv("CHROMA_ALLOWED_HOSTS", allowed_hosts)
    app = create_app(tmp_path / "catalogue.sqlite3", public=False)
    with TestClient(app, base_url=address) as http:
        response = http.get("/")
    assert response.status_code == expected_status
    if expected_status == 400:
        assert response.text == "Invalid host header"


def test_docker_guide_shows_ip_access_and_host_error():
    guide = (ROOT / "docs/start-here.md").read_text()
    assert "CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.50" in guide
    assert "`Invalid host header`" in guide


def test_gitignore_lists_override_file_directly_after_env():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    index = lines.index("compose.override.yaml")
    assert lines[index - 1] == ".env"


def test_td1s_mapping_uses_an_ignored_override_file():
    assert "compose.override.yaml" in (ROOT / ".gitignore").read_text().splitlines()
    compose = (ROOT / "compose.yaml").read_text().splitlines()
    assert not {"devices:", "group_add:"} & {line.strip() for line in compose}
    assert any("compose.override.yaml" in line for line in compose)
    for line in OVERRIDE_EXAMPLE.splitlines()[2:]:
        assert f"    # {line[4:]}" in compose
    for name in ("start-here.md", "scanner.md", "raspberry-pi.md"):
        guide = (ROOT / "docs" / name).read_text()
        assert "compose.override.yaml" in guide
        assert not IN_PLACE_EDIT.search(guide)
        if name != "raspberry-pi.md":
            assert f"```yaml\n{OVERRIDE_EXAMPLE}\n```" in guide
