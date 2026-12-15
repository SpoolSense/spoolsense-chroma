import argparse
import importlib.util
import json
import socket
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def manager(monkeypatch):
    path = Path(__file__).resolve().parents[1] / 'scripts/windows-manager.py'
    spec = importlib.util.spec_from_file_location('windows_manager', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'shortcut', Mock())
    monkeypatch.setattr(module.subprocess, 'run', Mock())
    monkeypatch.setattr(module, 'port_available', lambda port: True)
    return module


@pytest.fixture
def args(tmp_path, manager):
    source = tmp_path / 'source'
    (source / 'scripts').mkdir(parents=True)
    (source / 'src').mkdir()
    for name in ('pyproject.toml','uv.lock','README.md','LICENSE',
                 'scripts/install-windows.ps1','scripts/windows-manager.py'):
        (source / name).write_text('test source')
    (source / 'data').mkdir()
    (source / 'data/measurements.json').write_text('private')
    (source / 'src/secret-settings.json').write_text('private')
    root = tmp_path / 'Local AppData/Chroma'
    manager.ensure_root(root, initialize=True)
    return argparse.Namespace(root=root, source=source, ref='dev', port=8123, no_start=True,
                              no_open=True, launcher=tmp_path / 'Chroma.lnk', expected_release=None)


def test_install_isolates_dependencies_and_preserves_data(manager, args):
    manager.install(args)
    release = manager.release_path(args.root)
    assert not (release / 'data').exists()
    assert not (release / 'src/secret-settings.json').exists()
    assert (args.root / 'chroma.cmd').is_file()
    command = manager.subprocess.run.call_args.args[0]
    assert command[1:] == ['sync','--locked','--python','3.12','--no-dev',
                          '--extra','scanner','--extra','nix','--extra','rfid']
    data = args.root / 'data/measurements.json'
    data.write_text('saved')
    manager.install(args)
    assert manager.release_path(args.root) != release
    assert data.read_text() == 'saved'


def test_failed_dependency_install_keeps_previous_configuration(manager, args):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    manager.subprocess.run.side_effect = subprocess.CalledProcessError(1, 'uv')
    with pytest.raises(manager.InstallError, match='Dependency installation failed'):
        manager.install(args)
    assert (args.root / 'install.json').read_bytes() == previous
    assert len(list((args.root / 'releases').iterdir())) == 1


def test_failed_activation_restores_running_release(manager, args, monkeypatch):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    monkeypatch.setattr(manager, 'running', lambda root: True)
    monkeypatch.setattr(manager, 'stop', Mock())
    restart = Mock(side_effect=[manager.InstallError('startup failed'), None])
    monkeypatch.setattr(manager, 'start', restart)
    args.no_start = False
    args.port = 8124
    with pytest.raises(manager.InstallError, match='previous configuration restored'):
        manager.install(args)
    assert (args.root / 'install.json').read_bytes() == previous
    assert restart.call_count == 2


def test_shortcut_failure_restores_previous_files(manager, args):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    manager.shortcut.side_effect = [None, PermissionError('Desktop denied')]
    with pytest.raises(manager.InstallError, match='Desktop denied'):
        manager.install(args)
    assert (args.root / 'install.json').read_bytes() == previous


def test_unmanaged_folder_and_invalid_release_are_rejected(manager, tmp_path):
    (tmp_path / 'unrelated').write_text('keep')
    with pytest.raises(manager.InstallError, match='empty folder'):
        manager.ensure_root(tmp_path, initialize=True)
    with pytest.raises(manager.InstallError, match='release identifier'):
        manager.release_path(tmp_path, {'release': '../unrelated'})
    assert (tmp_path / 'unrelated').read_text() == 'keep'


def test_occupied_port_never_launches_or_stops_another_process(manager, args, monkeypatch):
    manager.install(args)
    monkeypatch.setattr(manager, 'port_available', lambda port: False)
    spawn = Mock()
    monkeypatch.setattr(manager.subprocess, 'Popen', spawn)
    with pytest.raises(manager.InstallError, match='in use'):
        manager.start(args.root)
    spawn.assert_not_called()


def test_operation_lock_excludes_second_manager(manager, args):
    with (manager.lock(args.root / 'operation.lock'),
          pytest.raises(manager.InstallError, match='Another Chroma operation'),
          manager.lock(args.root / 'operation.lock')):
        pytest.fail('Second lock succeeded')
    with manager.lock(args.root / 'operation.lock'):
        pass


def test_stop_uses_instance_token_and_never_kills_process(manager, args, monkeypatch):
    manager.write_json(args.root / 'run.json', {'token': 'test-instance', 'ready': True})
    monkeypatch.setattr(manager, 'running', Mock(side_effect=[True, True, False]))
    monkeypatch.setattr(manager.time, 'sleep', Mock())
    manager.stop(args.root)
    assert json.loads((args.root / 'stop.json').read_text()) == {'token':'test-instance'}
    manager.subprocess.run.assert_not_called()


def test_stop_timeout_blocks_update_activation(manager, args, monkeypatch):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    manager.write_json(args.root / 'run.json', {'token':'test-instance'})
    monkeypatch.setattr(manager, 'running', lambda root: True)
    monkeypatch.setattr(manager.time, 'sleep', Mock())
    with pytest.raises(manager.InstallError, match='still stopping'):
        manager.install(args)
    assert (args.root / 'install.json').read_bytes() == previous


@pytest.mark.parametrize("ref", ["main", "dev"])
def test_update_keeps_user_settings_and_passes_expected_release(manager, args, ref):
    args.ref = ref
    manager.install(args)
    manager.subprocess.run.reset_mock()
    manager.update(args.root)
    command = manager.subprocess.run.call_args.args[0]
    for option, value in [('-Root',str(args.root)),('-Ref',ref),('-Port','8123'),('-Launcher',str(args.launcher))]:
        assert command[command.index(option)+1] == value
    assert '-NoStart' not in command
    assert command[command.index('-ExpectedRelease')+1] == manager.release_path(args.root).name
    assert '-NoOpen' in command


def test_server_environment_is_local_and_keeps_measurements(manager, args):
    env = manager.runtime_environment(args.root)
    assert env['CHROMA_DB'] == str(args.root / 'data/colors.sqlite3')
    assert env['CHROMA_PUBLIC'] == '0'
    assert env['CHROMA_COMPUTE_JOBS'] == '1'


def test_port_probe_detects_listener(manager, monkeypatch):
    monkeypatch.undo()
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        assert not manager.port_available(listener.getsockname()[1])


def test_unrelated_management_launcher_is_not_overwritten(manager, args):
    launcher = args.root / 'chroma.cmd'
    launcher.write_text('unrelated tool')
    with pytest.raises(manager.InstallError, match='unrelated launcher'):
        manager.install(args)
    assert launcher.read_text() == 'unrelated tool'
    manager.subprocess.run.assert_not_called()


def test_web_server_starts_locally_and_stops_gracefully(manager, args, monkeypatch):
    import sys
    import time
    import urllib.request

    manager.install(args)
    monkeypatch.undo()
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1', 0))
        port = reserve.getsockname()[1]
    settings = manager.read_json(args.root / 'install.json')
    settings['port'] = port
    manager.write_json(args.root / 'install.json', settings)
    token = 'integration-instance'
    manager.write_json(args.root / 'run.json', {'token':token, 'ready':False})
    program = ('import runpy,sys; from pathlib import Path; '
               "runpy.run_path(sys.argv[1])['serve'](Path(sys.argv[2]), sys.argv[3])")
    script = Path(__file__).resolve().parents[1] / 'scripts/windows-manager.py'
    with (args.root / 'server-test.log').open('w') as log:
        child = subprocess.Popen([sys.executable,'-c',program,str(script),str(args.root),token],
                                 cwd=args.root, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            assert child.poll() is None, (args.root / 'server-test.log').read_text()
            if manager.read_json(args.root / 'run.json').get('ready'):
                break
            time.sleep(0.1)
        else:
            pytest.fail('Server did not become ready')
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/api/config', timeout=3) as response:
            assert response.status == 200
            assert json.load(response)['nix_available'] is True
        manager.stop(args.root)
        assert child.wait(timeout=5) == 0
        assert not manager.running(args.root)
        assert not manager.read_json(args.root / 'run.json')['ready']
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


def test_atomic_settings_write_retries_windows_reader_lock(manager, args, monkeypatch):
    settings = args.root / 'install.json'
    manager.write_json(settings, {'port': 8000})
    replace = Path.replace
    calls = []

    def sharing_violation(path, target):
        calls.append(path)
        if len(calls) < 3:
            raise PermissionError('file is being read')
        return replace(path, target)

    monkeypatch.setattr(Path, 'replace', sharing_violation)
    monkeypatch.setattr(manager.time, 'sleep', Mock())
    manager.write_json(settings, {'port': 8001})
    assert manager.read_json(settings) == {'port': 8001}
    assert len(calls) == 3
    assert not settings.with_name('install.json.new').exists()


def test_desktop_restore_error_does_not_prevent_server_recovery(manager, args, monkeypatch):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    args.launcher.write_bytes(b'original shortcut')
    monkeypatch.setattr(manager, 'running', lambda root: True)
    monkeypatch.setattr(manager, 'stop', Mock())
    restart = Mock()
    monkeypatch.setattr(manager, 'start', restart)

    def write_shortcut(root, path, action):
        if action == 'write':
            path.write_bytes(b'changed shortcut')
            raise PermissionError('Desktop save failed')

    write_bytes = Path.write_bytes

    def denied_restore(path, data):
        if path == args.launcher and data == b'original shortcut':
            raise PermissionError('Desktop restore failed')
        return write_bytes(path, data)

    monkeypatch.setattr(Path, 'write_bytes', denied_restore)
    manager.shortcut.side_effect = write_shortcut
    with pytest.raises(manager.InstallError, match='recovery reported'):
        manager.install(args)
    assert (args.root / 'install.json').read_bytes() == previous
    restart.assert_called_once_with(args.root, open_browser=False)


def test_start_timeout_cancels_a_child_that_has_not_acquired_the_lock(manager, args, monkeypatch):
    manager.install(args)
    child = Mock()
    child.poll.return_value = None
    monkeypatch.setattr(manager.subprocess, 'Popen', Mock(return_value=child))
    monkeypatch.setattr(manager.time, 'sleep', Mock())
    with pytest.raises(manager.InstallError, match='Startup timed out'):
        manager.start(args.root, open_browser=False)
    token = manager.read_json(args.root / 'run.json')['token']
    assert manager.read_json(args.root / 'stop.json') == {'token': token}
    # A delayed child must return without starting a server.
    import uvicorn
    server = Mock()
    monkeypatch.setattr(uvicorn, 'Server', server)
    manager.serve(args.root, token)
    server.assert_not_called()


def test_shortcut_error_includes_the_powershell_reason(manager):
    manager.subprocess.run.side_effect = subprocess.CalledProcessError(
        1, 'powershell.exe', stderr=b'The desktop shortcut belongs to another application.')
    with pytest.raises(manager.InstallError, match='belongs to another application'):
        manager.powershell('test', {})


@pytest.mark.parametrize('removed', [False, True])
def test_pending_update_rejects_changed_or_removed_installation(manager, args, removed):
    manager.install(args)
    args.expected_release = manager.release_path(args.root).name
    if removed:
        (args.root / 'install.json').unlink()
    else:
        config = manager.read_json(args.root / 'install.json')
        config['release'] = '0' * 32
        manager.write_json(args.root / 'install.json', config)
    manager.subprocess.run.reset_mock()
    manager.shortcut.reset_mock()
    with pytest.raises(manager.InstallError, match='changed or was removed'):
        manager.install(args)
    manager.subprocess.run.assert_not_called()
    manager.shortcut.assert_not_called()


@pytest.mark.parametrize('currently_running', [False, True])
def test_update_preserves_server_state_at_activation(manager, args, monkeypatch, currently_running):
    manager.install(args)
    args.expected_release = manager.release_path(args.root).name
    args.no_start = False
    monkeypatch.setattr(manager, 'running', lambda root: currently_running)
    monkeypatch.setattr(manager, 'stop', Mock())
    launch = Mock()
    monkeypatch.setattr(manager, 'start', launch)
    manager.install(args)
    assert launch.call_count == int(currently_running)


@pytest.mark.parametrize('activation_fails', [False, True])
def test_changed_shortcut_is_removed_and_restored_on_failure(manager, args, monkeypatch, activation_fails):
    manager.install(args)
    old = args.launcher
    old.write_bytes(b'old shortcut')
    args.launcher = old.with_name('New Chroma.lnk')

    def shortcut(root, path, action):
        if action == 'write':
            path.write_bytes(b'new shortcut')
        elif action == 'remove':
            path.unlink()

    manager.shortcut.side_effect = shortcut
    args.no_start = False
    monkeypatch.setattr(manager, 'start', Mock(side_effect=manager.InstallError('failed') if activation_fails else None))
    if activation_fails:
        with pytest.raises(manager.InstallError, match='previous configuration restored'):
            manager.install(args)
        assert old.read_bytes() == b'old shortcut'
        assert not args.launcher.exists()
    else:
        manager.install(args)
        assert not old.exists()
        assert args.launcher.read_bytes() == b'new shortcut'
    manager.shortcut.assert_any_call(args.root, old, 'check')


def test_config_restore_staging_failure_does_not_corrupt_live_json(manager, args, monkeypatch):
    manager.install(args)
    previous = (args.root / 'install.json').read_bytes()
    write_bytes = Path.write_bytes

    def partial_restore(path, content):
        if path.name == 'install.json.new' and content == previous:
            write_bytes(path, b'{')
            raise OSError('disk full during restore')
        return write_bytes(path, content)

    monkeypatch.setattr(Path, 'write_bytes', partial_restore)
    manager.shortcut.side_effect = [None, PermissionError('shortcut failed')]
    with pytest.raises(manager.InstallError, match='disk full during restore'):
        manager.install(args)
    assert manager.read_json(args.root / 'install.json')['port'] == args.port
    assert not (args.root / 'install.json.new').exists()
