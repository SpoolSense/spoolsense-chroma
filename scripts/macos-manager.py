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
        port = config(root)["port"]
        run("launchctl", "bootout", target(root), capture_output=True)
        # bootout can return before the old registration and listener disappear.
        for _ in range(60):
            if not loaded(root) and port_available(port):
                return
            time.sleep(0.5)
        raise MacInstallError("Chroma did not finish stopping. Retry before updating.")


def port_available(port):
    try:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def healthy(port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/config", timeout=1) as response:
            payload = json.load(response)
            return (
                response.status == 200
                and isinstance(payload, dict)
                and isinstance(payload.get("nix_available"), bool)
            )
    except (OSError, urllib.error.URLError, ValueError):
        return False


def config(root):
    return json.loads((root / "install.json").read_text())


def start(root, *, open_browser=True):
    port = config(root)["port"]
    needs_bootstrap = not loaded(root)
    if needs_bootstrap:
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
    if needs_bootstrap or not healthy(port):
        run("launchctl", "kickstart", target(root), capture_output=True)
    for _ in range(60):
        if loaded(root) and healthy(port):
            url = f"http://127.0.0.1:{port}"
            if open_browser:
                try:
                    run("open", url, capture_output=True)
                except (OSError, subprocess.CalledProcessError):
                    print(
                        f"Could not open the browser automatically. Open {url} manually."
                    )
            print(f"Chroma is running at {url}")
            return
        time.sleep(0.5)
    stop(root)
    raise MacInstallError(f"Chroma did not start. See {root / 'logs/server.log'}")


def managed_write(path, content, marker):
    if path.exists() and marker not in path.read_text().splitlines():
        raise MacInstallError(f"Refusing to replace an unrelated file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o700)


def set_current(root, release):
    temporary = root / f".current-{uuid.uuid4().hex}"
    temporary.symlink_to(release, target_is_directory=True)
    temporary.replace(root / "current")


def ensure_managed_root(root, *, initialize=False):
    marker = root / ".chroma-managed"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise MacInstallError("The installation root must be a real directory.")
    if marker.is_file() and marker.read_text().strip() == "spoolsense-chroma-macos-v1":
        return
    if not initialize or (root.exists() and any(root.iterdir())):
        raise MacInstallError(
            "This folder is not a managed Chroma installation. Choose an empty folder."
        )
    root.mkdir(parents=True, exist_ok=True)
    marker.write_text("spoolsense-chroma-macos-v1\n")


def owner_marker(root):
    return f"{MARKER} {label(root)}"


def install(args):
    root = args.root
    source = args.source.resolve()
    for name in ("pyproject.toml", "uv.lock", "scripts/install-macos.sh"):
        if not (source / name).is_file():
            raise MacInstallError(f"Incomplete source checkout: missing {name}")
    if not 1024 <= args.port <= 65535:
        raise MacInstallError("Port must be from 1024 to 65535")
    ensure_managed_root(root, initialize=True)
    launcher = args.launcher or Path.home() / "Desktop/SpoolSense Chroma.command"
    marker = owner_marker(root)
    for path in (root / "chroma", launcher):
        if path.exists() and marker not in path.read_text().splitlines():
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
    paths = (root / "install.json", root / "service.plist", root / "chroma", launcher)
    originals = {
        path: (path.read_bytes(), path.stat().st_mode & 0o777)
        if path.exists()
        else None
        for path in paths
    }
    try:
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
{marker}
exec {quoted}/current/.venv/bin/python {quoted}/current/scripts/macos-manager.py --root {quoted} "$@"
""",
            marker,
        )
        managed_write(
            launcher,
            f"""#!/bin/bash
{marker}
{quoted}/chroma start
if [ "$?" -ne 0 ]; then read -r -p "Press Return to close."; fi
""",
            marker,
        )
        if not args.no_start:
            start(root, open_browser=not args.no_open)
    except (MacInstallError, OSError, subprocess.CalledProcessError) as original_error:
        recovery_errors = []
        service_restored = True
        try:
            stop(root)
            if previous is not None:
                set_current(root, previous)
            else:
                (root / "current").unlink(missing_ok=True)
        except (MacInstallError, OSError, subprocess.CalledProcessError) as error:
            recovery_errors.append(str(error))
            service_restored = False
        for path, content in originals.items():
            try:
                if content is None:
                    path.unlink(missing_ok=True)
                else:
                    if not path.exists() or path.read_bytes() != content[0]:
                        path.write_bytes(content[0])
                    if path.stat().st_mode & 0o777 != content[1]:
                        path.chmod(content[1])
            except OSError as error:
                recovery_errors.append(str(error))
                if path in (root / "install.json", root / "service.plist"):
                    service_restored = False
        if previous is not None and was_running and service_restored:
            try:
                start(root, open_browser=False)
            except (MacInstallError, OSError, subprocess.CalledProcessError) as error:
                recovery_errors.append(str(error))
        if recovery_errors:
            raise MacInstallError(
                f"Activation failed ({original_error}); recovery also reported: "
                + "; ".join(recovery_errors)
            ) from original_error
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
    ensure_managed_root(root)
    saved = config(root)
    stop(root)
    launcher = Path(saved["launcher"])
    if launcher.is_file() and owner_marker(root) in launcher.read_text().splitlines():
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
    setup.add_argument("--ref", default="main")
    setup.add_argument("--port", type=int, default=8000)
    setup.add_argument("--no-start", action="store_true")
    setup.add_argument("--no-open", action="store_true")
    setup.add_argument("--launcher", type=Path)
    launch = actions.add_parser("start")
    launch.add_argument("--no-open", action="store_true")
    for name in ("stop", "status", "update", "uninstall"):
        actions.add_parser(name)
    args = parser.parse_args()
    args.root = args.root.expanduser().absolute()
    if sys.platform != "darwin" or os.getuid() == 0:
        parser.error("Run as your normal macOS user, without sudo")
    try:
        if args.action != "install":
            ensure_managed_root(args.root)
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
