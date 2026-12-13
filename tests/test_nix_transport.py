import hashlib
import json
import struct
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from spoolsense_chroma import nix_transport as nix

# Synthetic initialization payload. No device key is kept in test fixtures.
SESSION = bytes([0xF0]) + bytes(20)
PAYLOAD = struct.pack("<31f", *([0.4] * 31))


def install_port(monkeypatch, *, replies=None, metadata=None, read_interval=0.01):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    clock = [0.0]
    monkeypatch.setattr(nix.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(nix.time, "sleep", lambda _: None)
    expected = [
        (SESSION, b"\x02"),
        (bytes.fromhex("a0 03 c0"), b"F0.0.0\0"),
        (b"\xc0", b"\x01"),
        (b"\xc5", b"\x00\x01\x01"),
        (b"\xc4\0", b"\x64\0\0\x80"),
        (b"\xc1\x02", PAYLOAD),
    ]
    if replies:
        expected = [
            (command, replies.get(command, response)) for command, response in expected
        ]

    class Port:
        def __init__(self):
            self.pending = bytearray()
            self.writes = []
            self.closed = False
            self.opened = False

        @property
        def in_waiting(self):
            return len(self.pending)

        def open(self):
            assert self.dtr and self.rts
            self.opened = True

        def close(self):
            self.closed = True

        def write(self, command):
            expected_command, response = expected[len(self.writes)]
            assert command == expected_command
            self.writes.append(command)
            self.pending.extend(response)
            return len(command)

        def read(self, count):
            clock[0] += read_interval
            # Deliberately fragment responses into one byte per read.
            data = bytes(self.pending[: min(count, 1)])
            del self.pending[: len(data)]
            return data

    port = Port()
    factory = Mock(return_value=port)
    serial = SimpleNamespace(Serial=factory, SerialException=OSError)
    ports = Mock(
        return_value=metadata
        if metadata is not None
        else [
            SimpleNamespace(device="/dev/usb-example", vid=0x2AF6, pid=0x000A),
        ]
    )
    monkeypatch.setitem(sys.modules, "serial", serial)
    monkeypatch.setitem(
        sys.modules,
        "serial.tools",
        SimpleNamespace(list_ports=SimpleNamespace(comports=ports)),
    )
    return port, factory, ports


def test_capture_handles_fragmented_responses_and_closes(monkeypatch):
    port, factory, _ = install_port(monkeypatch)
    result = nix.capture_mini3(SESSION)
    assert port.closed and len(port.writes) == 6
    factory.assert_called_once_with(
        port=None, baudrate=115200, timeout=0.1, write_timeout=1, exclusive=True
    )
    assert result["mode"] == "M2"
    assert result["device_status"] == 1
    assert result["measurement_payload_hex"] == PAYLOAD.hex()
    assert result["colors"]["D50"]["illuminant"] == "D50"
    assert result["colors"]["D65"]["lab"][0] == pytest.approx(69.4695, abs=0.02)
    assert "/dev/" not in json.dumps(result)
    assert "session_initialization" not in result


@pytest.mark.parametrize("status", [0, 3, 5, 9, 17, 33, 129])
def test_invalid_or_warning_scan_stops_before_data_reads(monkeypatch, status):
    port, _, _ = install_port(monkeypatch, replies={b"\xc0": bytes([status])})
    with pytest.raises(nix.NixCaptureError, match="measurement rejected"):
        nix.capture_mini3(SESSION)
    assert port.closed and len(port.writes) == 3


@pytest.mark.parametrize("command", [SESSION, b"\xc0", b"\xc1\x02"])
def test_incomplete_reply_times_out_and_releases_lock(monkeypatch, command):
    port, _, _ = install_port(monkeypatch, replies={command: b""})
    with pytest.raises(nix.NixCaptureError, match="timed out or was incomplete"):
        nix.capture_mini3(SESSION)
    assert port.closed
    assert not nix._LOCK.locked()


def test_public_mode_refuses_before_usb_access(monkeypatch):
    _, factory, ports = install_port(monkeypatch)
    monkeypatch.setenv("CHROMA_PUBLIC", "1")
    with pytest.raises(nix.NixCaptureError, match="public mode"):
        nix.capture_mini3(SESSION)
    ports.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize(
    "metadata",
    [
        [],
        [SimpleNamespace(device="/dev/other-device", vid=0x2AF6, pid=0x0006)],
        [
            SimpleNamespace(device="/dev/example-a", vid=0x2AF6, pid=0x000A),
            SimpleNamespace(device="/dev/example-b", vid=0x2AF6, pid=0x000A),
        ],
    ],
)
def test_wrong_or_ambiguous_device_is_not_opened(monkeypatch, metadata):
    _, factory, _ = install_port(monkeypatch, metadata=metadata)
    with pytest.raises(nix.NixCaptureError, match="Select exactly one"):
        nix.capture_mini3(SESSION)
    factory.assert_not_called()


def test_selected_device_uses_same_identifier_as_discovery(monkeypatch):
    port, _, _ = install_port(
        monkeypatch,
        metadata=[
            SimpleNamespace(device="/dev/example-a", vid=0x2AF6, pid=0x000A),
            SimpleNamespace(device="/dev/example-b", vid=0x2AF6, pid=0x000A),
        ],
    )
    identifier = hashlib.sha256(b"/dev/example-b").hexdigest()[:24]
    nix.capture_mini3(SESSION, device_id=identifier)
    assert port.port == "/dev/example-b"


def test_busy_capture_never_opens_usb(monkeypatch):
    _, factory, _ = install_port(monkeypatch)
    nix._LOCK.acquire()
    try:
        with pytest.raises(nix.NixCaptureError, match="already running"):
            nix.capture_mini3(SESSION)
        factory.assert_not_called()
    finally:
        nix._LOCK.release()


def test_serial_error_does_not_leak_path_or_identifier(monkeypatch):
    port, _, _ = install_port(monkeypatch)
    port.open = Mock(side_effect=OSError("/dev/example-private-identifier"))
    with pytest.raises(nix.NixCaptureError) as error:
        nix.capture_mini3(SESSION)
    assert "example-private" not in str(error.value)
    assert port.closed and not nix._LOCK.locked()


@pytest.mark.parametrize("packet", [b"", bytes(21), bytes([0xF0]) + bytes(19)])
def test_invalid_session_packet_refused_before_enumeration(monkeypatch, packet):
    _, factory, ports = install_port(monkeypatch)
    with pytest.raises(nix.NixCaptureError, match="Invalid local"):
        nix.capture_mini3(packet)
    ports.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        PAYLOAD[:-1],
        PAYLOAD + b"\0",
        struct.pack("<31f", float("nan"), *([0.4] * 30)),
        struct.pack("<31f", float("inf"), *([0.4] * 30)),
    ],
)
def test_invalid_measurement_data_rejected(payload):
    with pytest.raises(nix.NixCaptureError):
        nix.decode_m2_payload(payload)


def test_neutral_response_and_explicit_reference():
    for ref in ("D50", "D65"):
        result = nix.color_from_m2_payload(PAYLOAD, ref)
        assert result["observer_degrees"] == 2
        assert result["experimental"] is True
        assert result["lab"][1:] == pytest.approx([0, 0], abs=0.02)
    with pytest.raises(ValueError, match="D50 or D65"):
        nix.color_from_m2_payload(PAYLOAD, "unknown")


def test_variable_response_idle_timeout_restarts_with_each_fragment(monkeypatch):
    port, _, _ = install_port(monkeypatch, read_interval=0.1)
    assert nix._exchange(port, SESSION, 1) == b"\x02"
    assert nix._exchange(port, bytes.fromhex("a0 03 c0")) == b"F0.0.0\0"


def test_trailing_measurement_bytes_are_rejected(monkeypatch):
    port, _, _ = install_port(monkeypatch, replies={b"\xc1\x02": PAYLOAD + b"extra"})
    with pytest.raises(nix.NixCaptureError, match="trailing"):
        nix.capture_mini3(SESSION)
    assert port.closed and not nix._LOCK.locked()


@pytest.mark.parametrize("idle_reads_before_trailer", [1, 15, 24, None])
def test_measurement_waits_for_bounded_quiet_window(
    monkeypatch, idle_reads_before_trailer
):
    port, _, _ = install_port(monkeypatch, read_interval=0.01)
    original_read = port.read
    idle_reads = 0

    def delayed_read(count):
        nonlocal idle_reads
        block = original_read(count)
        if not block and port.writes[-1] == b"\xc1\x02":
            idle_reads += 1
            if idle_reads == idle_reads_before_trailer:
                return b"x"
        return block

    port.read = delayed_read
    if idle_reads_before_trailer is None:
        assert nix.capture_mini3(SESSION)["device_status"] == 1
        assert 25 <= idle_reads <= 26
    else:
        with pytest.raises(nix.NixCaptureError, match="trailing"):
            nix.capture_mini3(SESSION)
    assert port.closed and not nix._LOCK.locked()


def test_windows_com_port_capture_uses_selected_device(monkeypatch):
    metadata = [SimpleNamespace(device="COM12", vid=0x2AF6, pid=0x000A),
                SimpleNamespace(device="COM13", vid=0x2AF6, pid=0x000A)]
    port, _, _ = install_port(monkeypatch, metadata=metadata)
    selected = hashlib.sha256(b"COM13").hexdigest()[:24]
    result = nix.capture_mini3(SESSION, device_id=selected)
    assert port.port == "COM13"
    assert port.closed
    assert result["measurement_payload_hex"] == PAYLOAD.hex()
