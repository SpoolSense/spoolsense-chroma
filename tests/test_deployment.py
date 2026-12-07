import configparser
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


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


@pytest.mark.parametrize("enabled", [False, True])
def test_docker_scanner_flag_selects_locked_uv_extra(enabled):
    dockerfile = (ROOT / "Dockerfile").read_text()
    settings = dict(
        line.removeprefix("ARG ").split("=", 1)
        for line in dockerfile.splitlines()
        if line.startswith("ARG ") and "=" in line
    )
    assert settings["CHROMA_INSTALL_SCANNER"] == "0"
    # Run the same shell block with a stub that records the arguments to uv.
    install = next(
        line.removeprefix("RUN ")
        for line in dockerfile.replace("\\\n", " ").splitlines()
        if line.startswith("RUN ") and "CHROMA_INSTALL_SCANNER" in line
    )
    if enabled:
        settings["CHROMA_INSTALL_SCANNER"] = "1"
    result = subprocess.run(
        ["sh", "-c", "uv() { printf '%s\\n' \"$@\"; }; " + install],
        env={**os.environ, **settings},
        text=True,
        capture_output=True,
        check=True,
    )
    expected = ["sync", "--locked", "--no-dev", "--no-editable"]
    if enabled:
        expected.extend(["--extra", "scanner"])
    assert result.stdout.splitlines() == expected


@pytest.mark.parametrize("setting", [None, "1"])
def test_compose_forwards_scanner_build_argument(setting):
    docker = shutil.which("docker")
    if (
        docker is None
        or subprocess.run(
            [docker, "compose", "version"], check=False, capture_output=True
        ).returncode
    ):
        pytest.skip("Docker Compose is not installed")
    env = os.environ.copy()
    env.pop("CHROMA_INSTALL_SCANNER", None)
    if setting is not None:
        env["CHROMA_INSTALL_SCANNER"] = setting
    result = subprocess.run(
        [docker, "compose", "--env-file", os.devnull, "config", "--format", "json"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    args = json.loads(result.stdout)["services"]["web"]["build"]["args"]
    assert args["CHROMA_INSTALL_SCANNER"] == (setting or "0")
