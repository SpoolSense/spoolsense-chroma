import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from spoolsense_chroma.cli import main
from spoolsense_chroma.nix_usb import discover_nix_usb


def _serial_metadata(monkeypatch, ports):
    open_port = Mock(side_effect=AssertionError("Discovery opened a serial port"))
    list_ports = Mock(return_value=ports)
    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=open_port))
    monkeypatch.setitem(
        sys.modules,
        "serial.tools",
        SimpleNamespace(list_ports=SimpleNamespace(comports=list_ports)),
    )
    return open_port, list_ports


def _port(path, **metadata):
    return SimpleNamespace(
        **{
            "device": path,
            "vid": 1,
            "pid": 2,
            "manufacturer": "Nix Sensor Ltd.",
            "product": None,
            "serial_number": "example-private-serial",
            **metadata,
        }
    )


def _run_cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["spoolsense-chroma", "nix", "devices", *args])
    main()


def test_candidate_discovery_filters_and_stays_metadata_only(monkeypatch):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    ports = [
        _port("/dev/usb-example-b"),
        _port("/dev/usb-example-a", manufacturer=None, product="Nix Mini 3"),
        _port("/dev/usb-example-b", serial_number="different-example-serial"),
        _port("/dev/bluetooth-example", vid=None, pid=None),
        _port("/dev/usb-unrelated-example", manufacturer="Other vendor"),
        _port("/dev/usb-nonmatch-example", manufacturer="Nix Sensory Boards"),
        _port("/dev/usb-invalid-example", pid="2"),
        _port("/dev/usb-invalid-vid-example", vid=True),
        _port("/dev/usb-malformed-example", manufacturer=3, product=[]),
        _port(None),
        _port(" "),
        object(),
    ]
    open_port, list_ports = _serial_metadata(monkeypatch, ports)

    candidates = discover_nix_usb(show_paths=True)
    assert [candidate["path"] for candidate in candidates] == [
        "/dev/usb-example-a",
        "/dev/usb-example-b",
    ]
    assert all(candidate["status"] == "candidate" for candidate in candidates)
    assert len({candidate["id"] for candidate in candidates}) == 2
    ports.reverse()
    assert discover_nix_usb(show_paths=True) == candidates
    list_ports.assert_called_with()
    open_port.assert_not_called()


def test_devices_cli_reports_capability_and_hides_identifiers(monkeypatch, capsys):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    path = "/dev/usb-example-private-serial"
    _serial_metadata(monkeypatch, [_port(path)])

    _run_cli(monkeypatch)
    result = capsys.readouterr()
    assert result.err == ""
    assert path not in result.out
    assert "example-private-serial" not in result.out
    payload = json.loads(result.out)
    assert payload["transport"] == "usb"
    assert payload["capture"] == {
        "available": False,
        "reason": "Experimental USB capture is not enabled in the web workbench",
    }
    (device,) = payload["devices"]
    assert set(device) == {"id", "transport", "status"}
    assert device["transport"] == "usb"
    assert device["status"] == "candidate"

    _run_cli(monkeypatch, "--show-paths")
    (disclosed_device,) = json.loads(capsys.readouterr().out)["devices"]
    assert disclosed_device == {**device, "path": path}


def test_mini3_usb_id_works_without_brand_descriptors(monkeypatch):
    ports = [
        _port(
            "/dev/usb-mini3-example", vid=0x2AF6, pid=0x000A,
            manufacturer=None, product=None,
        ),
        _port(
            "/dev/usb-other-vendor-example", vid=0x0001, pid=0x000A,
            manufacturer=None, product=None,
        ),
        _port(
            "/dev/usb-mini2-example", vid=0x2AF6, pid=0x0006,
            manufacturer=None, product=None,
        ),
    ]
    open_port, _ = _serial_metadata(monkeypatch, ports)

    (device,) = discover_nix_usb(show_paths=True)
    assert device["path"] == "/dev/usb-mini3-example"
    assert device["status"] == "candidate"
    open_port.assert_not_called()


def test_missing_pyserial_is_actionable(monkeypatch, capsys):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    monkeypatch.setitem(sys.modules, "serial.tools", None)

    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch)
    assert error.value.code == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "uv sync --extra nix" in result.err
    assert "Traceback" not in result.err


def test_public_mode_refuses_before_enumeration(monkeypatch, capsys):
    monkeypatch.setenv("CHROMA_PUBLIC", "1")
    open_port, list_ports = _serial_metadata(monkeypatch, [_port("/dev/usb-example")])

    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch, "--show-paths")
    assert error.value.code == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "disabled in public mode" in result.err
    list_ports.assert_not_called()
    open_port.assert_not_called()


def test_devices_cli_omits_enumeration_error_details(monkeypatch, capsys):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    _, list_ports = _serial_metadata(monkeypatch, [])
    list_ports.side_effect = OSError("example-private-serial")

    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch)
    assert error.value.code == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "Could not enumerate USB serial devices" in result.err
    assert "example-private-serial" not in result.err
