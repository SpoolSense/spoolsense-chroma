"""Manage a private Windows installation and its local web server."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
import webbrowser
from contextlib import contextmanager
from pathlib import Path

MARKER = "spoolsense-chroma-windows-v1"
REF_PATTERN = r"[A-Za-z0-9._/-]+"


class InstallError(RuntimeError):
    pass


def write_json(path, value):
    write_bytes_atomic(path, (json.dumps(value, indent=2) + "\n").encode("utf-8"))


def write_bytes_atomic(path, content):
    temporary = path.with_name(path.name + ".new")
    try:
        temporary.write_bytes(content)
        for attempt in range(10):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def real_directory(path):
    if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_dir()):
        raise InstallError(f"Expected a real directory: {path}")


def ensure_root(root, initialize=False):
    real_directory(root)
    marker = root / ".chroma-managed"
    if marker.is_file() and marker.read_text().strip() == MARKER:
        for name in ("data", "logs", "releases", "tools", "python", "cache"):
            real_directory(root / name)
        return
    if not initialize or (root.exists() and any(root.iterdir())):
        raise InstallError("Choose an empty folder or an existing managed Chroma installation.")
    root.mkdir(parents=True, exist_ok=True)
    marker.write_text(MARKER + "\n")


@contextmanager
def lock(path):
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise InstallError("Another Chroma operation is running. Retry when it finishes.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def running(root):
    try:
        with lock(root / "server.lock"):
            return False
    except InstallError:
        return True


def release_path(root, settings=None):
    ident = (settings or read_json(root / "install.json"))["release"]
    if not re.fullmatch(r"[a-f0-9]{32}", ident):
        raise InstallError("Invalid installed release identifier")
    result = root / "releases" / ident
    real_directory(result)
    return result


def python_path(release):
    return release / ".venv/Scripts/python.exe"


def port_available(port):
    try:
        with socket.socket() as sock:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def runtime_environment(root):
    return dict(os.environ, CHROMA_DB=str(root / "data/colors.sqlite3"), CHROMA_PUBLIC="0",
                CHROMA_ALLOWED_HOSTS="localhost,127.0.0.1,[::1]", CHROMA_COMPUTE_JOBS="1",
                CHROMA_UPLOAD_CONCURRENCY="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")


def start(root, open_browser=True):
    settings = read_json(root / "install.json")
    if running(root):
        state = read_json(root / "run.json")
        if not state.get("ready"):
            raise InstallError("Chroma is starting or stopping. Retry shortly.")
    else:
        if not port_available(settings["port"]):
            raise InstallError(f"Port {settings['port']} is in use. Reinstall with -Port 8001.")
        release = release_path(root, settings)
        token = uuid.uuid4().hex
        write_json(root / "run.json", {"token": token, "ready": False})
        command = [str(python_path(release)), str(release / "scripts/windows-manager.py"),
                   "--root", str(root), "serve", "--token", token]
        with (root / "logs/server.log").open("ab") as log:
            child = subprocess.Popen(
                command, cwd=root, env=runtime_environment(root), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        for _ in range(120):
            if child.poll() is not None:
                raise InstallError(f"Chroma did not start. See {root / 'logs/server.log'}")
            state = read_json(root / "run.json")
            if state.get("token") == token and state.get("ready") and running(root):
                break
            time.sleep(0.25)
        else:
            write_json(root / "stop.json", {"token": token})
            stop(root)
            raise InstallError(f"Startup timed out. See {root / 'logs/server.log'}")
    url = f"http://127.0.0.1:{settings['port']}"
    print(f"Chroma is running at {url}")
    if open_browser:
        webbrowser.open(url)


def stop(root):
    if not running(root):
        return
    state = read_json(root / "run.json")
    write_json(root / "stop.json", {"token": state["token"]})
    for _ in range(120):
        if not running(root):
            return
        time.sleep(0.25)
    raise InstallError("Chroma is still stopping. Retry shortly; no process was forcibly killed.")


def serve(root, token):
    import uvicorn

    with lock(root / "server.lock"):
        if read_json(root / "run.json")["token"] != token:
            raise InstallError("This launch was superseded")
        if (root / "stop.json").exists() and read_json(root / "stop.json").get("token") == token:
            return
        os.environ.update(runtime_environment(root))
        server = uvicorn.Server(uvicorn.Config(
            "spoolsense_chroma.app:app", host="127.0.0.1",
            port=read_json(root / "install.json")["port"], timeout_graceful_shutdown=20,
        ))

        async def monitor():
            task = asyncio.create_task(server.serve())
            ready = False
            while not task.done():
                if server.started and not ready:
                    write_json(root / "run.json", {"token": token, "ready": True})
                    ready = True
                if (root / "stop.json").exists() and read_json(root / "stop.json").get("token") == token:
                    server.should_exit = True
                await asyncio.sleep(0.2)
            await task
        try:
            asyncio.run(monitor())
        finally:
            write_json(root / "run.json", {"token": token, "ready": False})


def powershell(script, env):
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    try:
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            env=env, check=True, capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or b"").decode(errors="replace").strip()
        raise InstallError(f"Shortcut operation failed: {detail[:1000] or 'PowerShell returned an error'}") from exc


def shortcut(root, path, action):
    marker = MARKER + "-" + hashlib.sha256(str(root).encode()).hexdigest()[:12]
    powershell('''$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($env:CHROMA_SHORTCUT)
if ((Test-Path -LiteralPath $env:CHROMA_SHORTCUT) -and $link.Description -ne $env:CHROMA_OWNER) {
    throw 'The desktop shortcut belongs to another application or installation.'
}
if ($env:CHROMA_ACTION -eq 'write') {
    $link.TargetPath = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
    $link.Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $env:CHROMA_WRAPPER + '" start'
    $link.WorkingDirectory = $env:CHROMA_ROOT
    $link.Description = $env:CHROMA_OWNER
    $link.WindowStyle = 7
    $link.Save()
}
if ($env:CHROMA_ACTION -eq 'remove' -and (Test-Path -LiteralPath $env:CHROMA_SHORTCUT)) {
    Remove-Item -LiteralPath $env:CHROMA_SHORTCUT
}
''', dict(os.environ, CHROMA_SHORTCUT=str(path), CHROMA_OWNER=marker, CHROMA_ACTION=action,
          CHROMA_ROOT=str(root), CHROMA_WRAPPER=str(root / "chroma.ps1")))


WRAPPER = '''# spoolsense-chroma-windows-v1
param([ValidateSet('start','stop','status','update','uninstall')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
try {
    $config = Get-Content -LiteralPath "$PSScriptRoot/install.json" -Raw | ConvertFrom-Json
    if ($config.release -notmatch '^[a-f0-9]{32}$') { throw 'Invalid Chroma release' }
    $release = Join-Path $PSScriptRoot "releases/$($config.release)"
    & "$release/.venv/Scripts/python.exe" "$release/scripts/windows-manager.py" --root $PSScriptRoot $Action
    if ($LASTEXITCODE -ne 0) { throw "Chroma $Action failed. See the message above." }
} catch {
    Write-Host $_ -ForegroundColor Red
    if ($Action -eq 'start') { Read-Host 'Press Enter to close' }
    exit 1
}
'''
COMMAND = '@echo off\r\nrem spoolsense-chroma-windows-v1\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0chroma.ps1" %*\r\n'


def install(args):
    root, source = args.root, args.source.resolve()
    if not 1024 <= args.port <= 65535 or not re.fullmatch(REF_PATTERN, args.ref):
        raise InstallError("Invalid port or Git ref")
    for name in ("pyproject.toml", "uv.lock", "scripts/windows-manager.py", "scripts/install-windows.ps1"):
        if not (source / name).is_file():
            raise InstallError(f"Incomplete source folder: missing {name}")
    if source == root or root.is_relative_to(source) or source.is_relative_to(root):
        raise InstallError("The source and installation folders must be separate.")
    for path in (root / "chroma.ps1", root / "chroma.cmd"):
        if path.is_symlink() or (path.exists() and MARKER not in path.read_text(encoding="utf-8")):
            raise InstallError(f"Refusing to overwrite an unrelated launcher: {path}")
    previous = read_json(root / "install.json") if (root / "install.json").exists() else None
    if args.expected_release and (not previous or previous["release"] != args.expected_release):
        raise InstallError("The installation changed or was removed while updating. Run update again if needed.")
    shortcut(root, args.launcher, "check")
    old_launcher = Path(previous["launcher"]) if previous else args.launcher
    if old_launcher != args.launcher:
        shortcut(root, old_launcher, "check")
    was_running = running(root)
    should_start = not args.no_start and (was_running if args.expected_release else True)
    if not port_available(args.port) and not (was_running and previous and previous["port"] == args.port):
        raise InstallError(f"Port {args.port} is in use. Retry with -Port 8001.")
    release = root / "releases" / uuid.uuid4().hex
    release.parent.mkdir(exist_ok=True)
    # Only application source is copied; local settings and development artifacts stay behind.
    release.mkdir()
    for name in ("src", "scripts"):
        shutil.copytree(source / name, release / name, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.egg-info", "*-settings.json", ".env"))
    for name in ("pyproject.toml", "uv.lock", "README.md", "LICENSE"):
        shutil.copy2(source / name, release / name)
    for name in ("data", "logs"):
        (root / name).mkdir(exist_ok=True)
    try:
        with (root / "logs/install.log").open("a") as log:
            subprocess.run([str(root / "tools/uv.exe"), "sync", "--locked", "--python", "3.12",
                            "--no-dev", "--extra", "scanner", "--extra", "nix", "--extra", "rfid"],
                           cwd=release, check=True, stdout=log, stderr=subprocess.STDOUT,
                           env=dict(os.environ, UV_PYTHON_INSTALL_DIR=str(root / "python"),
                                    UV_CACHE_DIR=str(root / "cache"), UV_PYTHON_PREFERENCE="only-managed"))
    except subprocess.CalledProcessError:
        shutil.rmtree(release)
        raise InstallError(f"Dependency installation failed. See {root / 'logs/install.log'}") from None
    paths = (root / "install.json", root / "chroma.ps1", root / "chroma.cmd", args.launcher, old_launcher)
    originals = {p: p.read_bytes() if p.exists() else None for p in paths}
    try:
        stop(root)
        write_json(root / "install.json", {"release": release.name, "port": args.port,
                                               "ref": args.ref, "launcher": str(args.launcher)})
        (root / "chroma.ps1").write_text(WRAPPER, encoding="utf-8")
        (root / "chroma.cmd").write_bytes(COMMAND.encode("ascii"))
        shortcut(root, args.launcher, "write")
        if old_launcher != args.launcher:
            shortcut(root, old_launcher, "remove")
        if should_start:
            start(root, open_browser=not args.no_open)
    except (InstallError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        recovery_errors = []
        try:
            stop(root)
        except (InstallError, OSError, ValueError) as error:
            raise InstallError(f"Activation failed ({exc}); could not stop the server: {error}") from exc
        config_restored = True
        for path, content in originals.items():
            try:
                if content is None:
                    path.unlink(missing_ok=True)
                elif not path.exists() or path.read_bytes() != content:
                    if path == root / "install.json":
                        write_bytes_atomic(path, content)
                    else:
                        path.write_bytes(content)
            except OSError as error:
                recovery_errors.append(str(error))
                if path == root / "install.json":
                    config_restored = False
        if previous and was_running and config_restored:
            try:
                start(root, open_browser=False)
            except (InstallError, OSError, ValueError) as error:
                recovery_errors.append(str(error))
        if recovery_errors:
            raise InstallError(f"Activation failed ({exc}); recovery reported: " + "; ".join(recovery_errors)) from exc
        raise InstallError(f"Installation failed; previous configuration restored: {exc}") from exc
    print(f"Installed. Double-click {args.launcher.name} on your desktop to open Chroma.")


def update(root):
    saved = read_json(root / "install.json")
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(release_path(root) / "scripts/install-windows.ps1"), "-Root", str(root),
               "-Ref", saved["ref"], "-Port", str(saved["port"]), "-Launcher", saved["launcher"],
               "-ExpectedRelease", saved["release"], "-NoOpen"]
    # The bootstrap takes the operation lock when it invokes the new manager.
    subprocess.run(command, check=True)


def uninstall(root):
    saved = read_json(root / "install.json")
    stop(root)
    shortcut(root, Path(saved["launcher"]), "remove")
    for name in ("install.json", "chroma.ps1"):
        (root / name).unlink(missing_ok=True)
    # Keep the CMD entry point: deleting a running batch file makes CMD fail on return.
    # The current Python executable is locked by Windows until this command exits.
    # Keep runtime files with the preserved data so the user can delete them later.
    print(f"Chroma stopped and its shortcut removed. Data and runtime files remain in {root}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("install")
    setup.add_argument("--source", type=Path, required=True)
    setup.add_argument("--launcher", type=Path, required=True)
    setup.add_argument("--ref", default="main")
    setup.add_argument("--port", type=int, default=8000)
    setup.add_argument("--expected-release")
    setup.add_argument("--no-start", action="store_true")
    setup.add_argument("--no-open", action="store_true")
    launch = commands.add_parser("start")
    launch.add_argument("--no-open", action="store_true")
    service = commands.add_parser("serve")
    service.add_argument("--token", required=True)
    for name in ("stop", "status", "update", "uninstall"):
        commands.add_parser(name)
    args = parser.parse_args()
    args.root = args.root.absolute()
    if sys.platform != "win32":
        parser.error("This manager is for Windows")
    try:
        ensure_root(args.root, initialize=args.action == "install")
        if args.action == "serve":
            serve(args.root, args.token)
        elif args.action == "update":
            update(args.root)
        else:
            with lock(args.root / "operation.lock"):
                if args.action == "install":
                    install(args)
                elif args.action == "start":
                    start(args.root, open_browser=not args.no_open)
                elif args.action == "stop":
                    stop(args.root)
                    print("Chroma stopped.")
                elif args.action == "status":
                    print("Running" if running(args.root) else "Stopped")
                else:
                    uninstall(args.root)
    except (InstallError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
