"""Per-user macOS installation and on-demand launchd service management."""

import argparse
import hashlib
import json
import os
import plistlib
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

MARKER = "# SpoolSense Chroma managed launcher"


class MacInstallError(RuntimeError):
    pass


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def label(root):
    suffix = hashlib.sha256(str(root).encode()).hexdigest()[:12]
    return f"org.spoolsense.chroma.{suffix}"


def target(root):
    return f"gui/{os.getuid()}/{label(root)}"


def loaded(root):
    return (
        subprocess.run(
            ["launchctl", "print", target(root)], check=False, capture_output=True
        ).returncode
        == 0
    )


def stop(root):
    if loaded(root):
        run("launchctl", "bootout", target(root), capture_output=True)


def port_available(port):
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def healthy(port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/config", timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def config(root):
    return json.loads((root / "install.json").read_text())


def start(root, *, open_browser=True):
    port = config(root)["port"]
    if not loaded(root):
        if not port_available(port):
            raise MacInstallError(
                f"Port {port} is in use. Stop that application or reinstall with --port."
            )
        run(
            "launchctl",
            "bootstrap",
            f"gui/{os.getuid()}",
            str(root / "service.plist"),
            capture_output=True,
        )
        run("launchctl", "kickstart", target(root), capture_output=True)
    for _ in range(60):
        if loaded(root) and healthy(port):
            url = f"http://127.0.0.1:{port}"
            if open_browser:
                run("open", url, capture_output=True)
            print(f"Chroma is running at {url}")
            return
        time.sleep(0.5)
    stop(root)
    raise MacInstallError(f"Chroma did not start. See {root / 'logs/server.log'}")


def managed_write(path, content):
    if path.exists() and MARKER not in path.read_text():
        raise MacInstallError(f"Refusing to replace an unrelated file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o700)


def set_current(root, release):
    temporary = root / f".current-{uuid.uuid4().hex}"
    temporary.symlink_to(release, target_is_directory=True)
    temporary.replace(root / "current")


def install(args):
    root = args.root
    source = args.source.resolve()
    for name in ("pyproject.toml", "uv.lock", "scripts/install-macos.sh"):
        if not (source / name).is_file():
            raise MacInstallError(f"Incomplete source checkout: missing {name}")
    if not 1024 <= args.port <= 65535:
        raise MacInstallError("Port must be from 1024 to 65535")
    launcher = args.launcher or Path.home() / "Desktop/SpoolSense Chroma.command"
    for path in (root / "chroma", launcher):
        if path.exists() and MARKER not in path.read_text():
            raise MacInstallError(f"Refusing to replace an unrelated file: {path}")
    was_running = loaded(root)
    if (root / "current").exists() and not (root / "current").is_symlink():
        raise MacInstallError(
            f"Refusing to replace an unrelated directory: {root / 'current'}"
        )
    previous_config = config(root) if (root / "install.json").exists() else None
    if not port_available(args.port) and not (
        was_running and previous_config and previous_config["port"] == args.port
    ):
        raise MacInstallError(f"Port {args.port} is in use. Retry with --port 8001.")
    for name in ("data", "logs", "releases"):
        (root / name).mkdir(parents=True, exist_ok=True)
    release = root / "releases" / uuid.uuid4().hex
    shutil.copytree(
        source,
        release,
        ignore=shutil.ignore_patterns(
            ".git",
            ".venv",
            "data",
            "profiles",
            "__pycache__",
            "dist",
            "build",
            ".pytest_cache",
            ".ruff_cache",
            "*.egg-info",
            ".env",
        ),
    )
    env = dict(
        os.environ,
        UV_PYTHON_INSTALL_DIR=str(root / "python"),
        UV_CACHE_DIR=str(root / "cache"),
        UV_PYTHON_PREFERENCE="only-managed",
    )
    try:
        with (root / "logs/install.log").open("a") as log:
            run(
                str(root / "tools/uv"),
                "sync",
                "--locked",
                "--python",
                "3.12",
                "--no-dev",
                "--extra",
                "scanner",
                "--extra",
                "nix",
                "--extra",
                "rfid",
                cwd=release,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
    except subprocess.CalledProcessError:
        shutil.rmtree(release)
        raise MacInstallError(
            f"Dependency installation failed. See {root / 'logs/install.log'}"
        ) from None
    previous = (root / "current").resolve() if (root / "current").is_symlink() else None
    old_plist = (
        (root / "service.plist").read_bytes()
        if (root / "service.plist").exists()
        else None
    )
    stop(root)
    set_current(root, release)
    settings = {"port": args.port, "ref": args.ref, "launcher": str(launcher)}
    (root / "install.json").write_text(json.dumps(settings, indent=2) + "\n")
    service = {
        "Label": label(root),
        "ProgramArguments": [
            str(root / "current/.venv/bin/spoolsense-chroma"),
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
        ],
        "WorkingDirectory": str(root),
        "EnvironmentVariables": {
            "CHROMA_DB": str(root / "data/colors.sqlite3"),
            "CHROMA_COMPUTE_JOBS": "1",
            "CHROMA_UPLOAD_CONCURRENCY": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        },
        "RunAtLoad": True,
        "StandardOutPath": str(root / "logs/server.log"),
        "StandardErrorPath": str(root / "logs/server.log"),
    }
    (root / "service.plist").write_bytes(plistlib.dumps(service))
    quoted = shlex.quote(str(root))
    managed_write(
        root / "chroma",
        f"""#!/bin/bash
{MARKER}
exec {quoted}/current/.venv/bin/python {quoted}/current/scripts/macos-manager.py --root {quoted} "$@"
""",
    )
    managed_write(
        launcher,
        f"""#!/bin/bash
{MARKER}
{quoted}/chroma start
if [ "$?" -ne 0 ]; then read -r -p "Press Return to close."; fi
""",
    )
    if not args.no_start:
        try:
            start(root, open_browser=not args.no_open)
        except (MacInstallError, subprocess.CalledProcessError):
            stop(root)
            if (
                previous is not None
                and previous_config is not None
                and old_plist is not None
            ):
                set_current(root, previous)
                (root / "install.json").write_text(json.dumps(previous_config))
                (root / "service.plist").write_bytes(old_plist)
                if was_running:
                    start(root, open_browser=False)
            raise
    print(f"Installed. Desktop launcher: {launcher}")
    print(
        f"Manage with: {shlex.quote(str(root / 'chroma'))} start|stop|status|update|uninstall"
    )


def update(root):
    saved = config(root)
    command = [
        "/bin/bash",
        str(root / "current/scripts/install-macos.sh"),
        "--root",
        str(root),
        "--ref",
        saved["ref"],
        "--port",
        str(saved["port"]),
        "--launcher",
        saved["launcher"],
        "--no-open",
    ]
    if not loaded(root):
        command.append("--no-start")
    run(*command)


def uninstall(root):
    saved = config(root)
    stop(root)
    launcher = Path(saved["launcher"])
    if launcher.is_file() and MARKER in launcher.read_text():
        launcher.unlink()
    for name in ("current", "chroma", "service.plist", "install.json"):
        (root / name).unlink(missing_ok=True)
    for name in ("releases", "python", "tools", "cache"):
        path = root / name
        if path.is_symlink():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)
    print(f"Uninstalled. Measurements and settings remain in {root / 'data'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "Library/Application Support/SpoolSense Chroma",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    setup = actions.add_parser("install")
    setup.add_argument("--root", type=Path, default=argparse.SUPPRESS)
    setup.add_argument("--source", type=Path, required=True)
    setup.add_argument("--ref", default="dev")
    setup.add_argument("--port", type=int, default=8000)
    setup.add_argument("--no-start", action="store_true")
    setup.add_argument("--no-open", action="store_true")
    setup.add_argument("--launcher", type=Path)
    launch = actions.add_parser("start")
    launch.add_argument("--no-open", action="store_true")
    for name in ("stop", "status", "update", "uninstall"):
        actions.add_parser(name)
    args = parser.parse_args()
    args.root = args.root.expanduser().resolve()
    if sys.platform != "darwin" or os.getuid() == 0:
        parser.error("Run as your normal macOS user, without sudo")
    try:
        if args.action == "install":
            install(args)
        elif args.action == "start":
            start(args.root, open_browser=not args.no_open)
        elif args.action == "stop":
            stop(args.root)
            print("Chroma stopped.")
        elif args.action == "status":
            port = config(args.root)["port"]
            print("Running" if loaded(args.root) and healthy(port) else "Stopped")
        elif args.action == "update":
            update(args.root)
        elif args.action == "uninstall":
            uninstall(args.root)
    except (MacInstallError, OSError, subprocess.CalledProcessError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
