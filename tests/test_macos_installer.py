import argparse
import importlib.util
import json
import plistlib
import socket
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def manager(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts/macos-manager.py"
    spec = importlib.util.spec_from_file_location("macos_manager", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "loaded", lambda root: False)
    monkeypatch.setattr(module, "port_available", lambda port: True)
    monkeypatch.setattr(module, "run", Mock())
    return module


@pytest.fixture
def setup_args(tmp_path):
    source = tmp_path / "source"
    (source / "scripts").mkdir(parents=True)
    for name in ("pyproject.toml", "uv.lock", "scripts/install-macos.sh"):
        (source / name).write_text("test source\n")
    (source / "data").mkdir()
    (source / "data/private.sqlite3").write_text("do not copy")
    return argparse.Namespace(
        root=tmp_path / "Application Support/Chroma",
        source=source,
        ref="dev",
        port=8123,
        no_start=True,
        no_open=True,
        launcher=tmp_path / "Desktop/SpoolSense Chroma.command",
    )


def test_install_creates_isolated_runtime_and_local_service(manager, setup_args):
    manager.install(setup_args)
    root = setup_args.root
    assert (root / "current").is_symlink()
    assert not (root / "current/data").exists()
    service = plistlib.loads((root / "service.plist").read_bytes())
    assert service["ProgramArguments"][-4:] == ["--host", "127.0.0.1", "--port", "8123"]
    assert service["EnvironmentVariables"]["CHROMA_DB"] == str(
        root / "data/colors.sqlite3"
    )
    assert service["RunAtLoad"] is True
    assert service["Label"] == manager.label(root)
    args = manager.run.call_args.args
    assert args[1:] == (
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
    )
    assert manager.run.call_args.kwargs["env"]["UV_PYTHON_INSTALL_DIR"] == str(
        root / "python"
    )
    assert manager.MARKER in setup_args.launcher.read_text()
    subprocess.run(["/bin/bash", "-n", str(root / "chroma")], check=True)
    subprocess.run(["/bin/bash", "-n", str(setup_args.launcher)], check=True)


def test_dependency_failure_keeps_previous_release_and_measurements(
    manager, setup_args
):
    manager.install(setup_args)
    root = setup_args.root
    previous = (root / "current").resolve()
    measurement = root / "data/measurement.json"
    measurement.write_text("saved")
    manager.run.side_effect = subprocess.CalledProcessError(1, "uv")
    with pytest.raises(manager.MacInstallError, match="Dependency installation failed"):
        manager.install(setup_args)
    assert (root / "current").resolve() == previous
    assert measurement.read_text() == "saved"
    assert len(list((root / "releases").iterdir())) == 1


def test_failed_update_start_restores_running_release(manager, setup_args, monkeypatch):
    manager.install(setup_args)
    root = setup_args.root
    previous = (root / "current").resolve()
    settings = (root / "install.json").read_bytes()
    service = (root / "service.plist").read_bytes()
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    monkeypatch.setattr(manager, "stop", Mock())
    start = Mock(side_effect=[manager.MacInstallError("startup failed"), None])
    monkeypatch.setattr(manager, "start", start)
    setup_args.no_start = False
    setup_args.port = 8124
    with pytest.raises(manager.MacInstallError, match="startup failed"):
        manager.install(setup_args)
    assert (root / "current").resolve() == previous
    assert json.loads((root / "install.json").read_bytes()) == json.loads(settings)
    assert (root / "service.plist").read_bytes() == service
    assert start.call_count == 2


def test_unrelated_launcher_and_occupied_port_are_preserved(
    manager, setup_args, monkeypatch
):
    setup_args.launcher.parent.mkdir()
    setup_args.launcher.write_text("my own launcher")
    with pytest.raises(manager.MacInstallError, match="unrelated file"):
        manager.install(setup_args)
    assert setup_args.launcher.read_text() == "my own launcher"
    setup_args.launcher.unlink()
    monkeypatch.setattr(manager, "port_available", lambda port: False)
    with pytest.raises(manager.MacInstallError, match="in use"):
        manager.install(setup_args)
    manager.run.assert_not_called()


def test_uninstall_keeps_data_and_only_removes_owned_launcher(manager, setup_args):
    manager.install(setup_args)
    root = setup_args.root
    measurement = root / "data/measurements.json"
    measurement.write_text("saved")
    setup_args.launcher.write_text("user replaced this launcher")
    manager.uninstall(root)
    assert measurement.read_text() == "saved"
    assert setup_args.launcher.read_text() == "user replaced this launcher"
    assert not (root / "current").exists()
    assert not (root / "releases").exists()


@pytest.mark.parametrize("ref", ["main", "dev"])
def test_update_preserves_ref_port_launcher_and_stopped_state(manager, setup_args, ref):
    setup_args.ref = ref
    manager.install(setup_args)
    manager.run.reset_mock()
    manager.update(setup_args.root)
    args = manager.run.call_args.args
    assert args[args.index("--ref") + 1] == ref
    assert args[args.index("--port") + 1] == "8123"
    assert args[args.index("--launcher") + 1] == str(setup_args.launcher)
    assert "--no-start" in args


def test_start_does_not_open_other_application_on_occupied_port(
    manager, setup_args, monkeypatch
):
    manager.install(setup_args)
    manager.run.reset_mock()
    monkeypatch.setattr(manager, "port_available", lambda port: False)
    with pytest.raises(manager.MacInstallError, match="in use"):
        manager.start(setup_args.root)
    manager.run.assert_not_called()


def test_start_bootstraps_then_opens_browser_only_when_ready(
    manager, setup_args, monkeypatch
):
    manager.install(setup_args)
    manager.run.reset_mock()
    running = [False]
    monkeypatch.setattr(manager, "loaded", lambda root: running[0])
    monkeypatch.setattr(manager, "healthy", lambda port: running[0])

    def command(*args, **kwargs):
        if args[:2] == ("launchctl", "bootstrap"):
            running[0] = True

    manager.run.side_effect = command
    manager.start(setup_args.root)
    assert manager.run.call_args.args == ("open", "http://127.0.0.1:8123")
    manager.run.reset_mock()
    manager.start(setup_args.root, open_browser=False)
    manager.run.assert_not_called()


def test_bootstrap_syntax_and_help():
    path = Path(__file__).resolve().parents[1] / "scripts/install-macos.sh"
    subprocess.run(["/bin/bash", "-n", str(path)], check=True)
    result = subprocess.run(
        ["/bin/bash", str(path), "--help"], capture_output=True, check=True
    )
    assert b"--port" in result.stdout


def test_unmanaged_root_cannot_be_installed_or_uninstalled(manager, setup_args):
    root = setup_args.root
    (root / "tools").mkdir(parents=True)
    unrelated = root / "tools/my-program"
    unrelated.write_text("keep")
    with pytest.raises(manager.MacInstallError, match="not a managed"):
        manager.install(setup_args)
    with pytest.raises(manager.MacInstallError, match="not a managed"):
        manager.uninstall(root)
    assert unrelated.read_text() == "keep"
    manager.run.assert_not_called()


def test_another_installation_cannot_replace_or_remove_launcher(
    manager, setup_args, tmp_path
):
    manager.install(setup_args)
    original_root = setup_args.root
    original_launcher = setup_args.launcher.read_text()
    setup_args.root = tmp_path / "second-root"
    with pytest.raises(manager.MacInstallError, match="unrelated file"):
        manager.install(setup_args)
    assert setup_args.launcher.read_text() == original_launcher
    replacement = original_launcher.replace(
        manager.label(original_root), manager.label(setup_args.root)
    )
    setup_args.launcher.write_text(replacement)
    manager.uninstall(original_root)
    assert setup_args.launcher.read_text() == replacement


def test_launcher_write_failure_restores_previous_release(
    manager, setup_args, monkeypatch
):
    manager.install(setup_args)
    root = setup_args.root
    previous = (root / "current").resolve()
    settings = (root / "install.json").read_bytes()
    plist = (root / "service.plist").read_bytes()
    launcher = setup_args.launcher.read_bytes()
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    monkeypatch.setattr(manager, "stop", Mock())
    restart = Mock()
    monkeypatch.setattr(manager, "start", restart)
    original_write = manager.managed_write

    def fail_launcher(path, content, marker):
        if path == setup_args.launcher:
            raise PermissionError("Desktop access denied")
        return original_write(path, content, marker)

    monkeypatch.setattr(manager, "managed_write", fail_launcher)
    with pytest.raises(PermissionError, match="Desktop access"):
        manager.install(setup_args)
    assert (root / "current").resolve() == previous
    assert (root / "install.json").read_bytes() == settings
    assert (root / "service.plist").read_bytes() == plist
    assert setup_args.launcher.read_bytes() == launcher
    restart.assert_called_once_with(root, open_browser=False)


def test_registered_but_exited_service_is_restarted(manager, setup_args, monkeypatch):
    manager.install(setup_args)
    manager.run.reset_mock()
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    ready = [False]
    monkeypatch.setattr(manager, "healthy", lambda port: ready[0])

    def kickstart(*args, **kwargs):
        assert args[:2] == ("launchctl", "kickstart")
        ready[0] = True

    manager.run.side_effect = kickstart
    manager.start(setup_args.root, open_browser=False)
    manager.run.assert_called_once()


def test_browser_failure_keeps_running_service(manager, setup_args, monkeypatch):
    manager.install(setup_args)
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    monkeypatch.setattr(manager, "healthy", lambda port: True)
    manager.run.side_effect = subprocess.CalledProcessError(1, "open")
    manager.start(setup_args.root)


def test_persistent_desktop_write_denial_still_restarts_previous_release(
    manager, setup_args, monkeypatch
):
    manager.install(setup_args)
    root = setup_args.root
    previous = (root / "current").resolve()
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    monkeypatch.setattr(manager, "stop", Mock())
    restart = Mock()
    monkeypatch.setattr(manager, "start", restart)
    write_text = Path.write_text
    write_bytes = Path.write_bytes

    def denied_text(path, *args, **kwargs):
        if path == setup_args.launcher:
            raise PermissionError("Desktop denied")
        return write_text(path, *args, **kwargs)

    def denied_bytes(path, *args, **kwargs):
        if path == setup_args.launcher:
            raise PermissionError("Desktop denied")
        return write_bytes(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", denied_text)
    monkeypatch.setattr(Path, "write_bytes", denied_bytes)
    with pytest.raises(PermissionError, match="Desktop denied"):
        manager.install(setup_args)
    assert (root / "current").resolve() == previous
    restart.assert_called_once_with(root, open_browser=False)


def test_stop_waits_for_registration_and_listener_to_disappear(
    manager, setup_args, monkeypatch
):
    manager.install(setup_args)
    manager.run.reset_mock()
    monkeypatch.setattr(manager, "loaded", Mock(side_effect=[True, True, False, False]))
    monkeypatch.setattr(manager, "port_available", Mock(side_effect=[False, True]))
    pause = Mock()
    monkeypatch.setattr(manager.time, "sleep", pause)
    manager.stop(setup_args.root)
    manager.run.assert_called_once_with(
        "launchctl", "bootout", manager.target(setup_args.root), capture_output=True
    )
    assert pause.call_count == 2


def test_stop_timeout_refuses_to_continue(manager, setup_args, monkeypatch):
    manager.install(setup_args)
    monkeypatch.setattr(manager, "loaded", lambda root: True)
    monkeypatch.setattr(manager.time, "sleep", Mock())
    with pytest.raises(manager.MacInstallError, match="did not finish stopping"):
        manager.stop(setup_args.root)


def test_port_probe_allows_recently_closed_connections_but_not_a_listener(
    manager, monkeypatch
):
    monkeypatch.undo()
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        assert not manager.port_available(port)
        with socket.create_connection(("127.0.0.1", port)) as client:
            connection, _ = listener.accept()
            connection.close()
            assert client.recv(1) == b""
    assert manager.port_available(port)
