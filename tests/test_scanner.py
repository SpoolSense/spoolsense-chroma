import os
import sys
import time
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event, get_ident
from types import SimpleNamespace

import pytest

from spoolsense_chroma import scanner
from spoolsense_chroma.measurements import Measurement

DEVICE = scanner.ScannerDevice("test-device", "Test device", False)


def wait_for(callback):
    until = time.monotonic() + 3
    while time.monotonic() < until:
        if result := callback():
            return result
        time.sleep(0.002)
    pytest.fail("Timed out waiting for scanner worker")


def completed(service, capture_id, owner="test"):
    def check():
        status = service.capture_status(capture_id, owner=owner)
        return status if status["state"] != "running" else None

    return wait_for(check)


def sample(color="#162738", td=3.2):
    return scanner.Sample(
        color, td, datetime.now(UTC).isoformat(), f"0,,,,{td},{color[1:]}"
    )


class ScriptedDriver:
    def __init__(self, *events):
        self.devices = [DEVICE]
        self.events = deque(events)
        self.threads = set()
        self.opened = Event()
        self.closed = Event()

    def discover(self):
        self.threads.add(get_ident())
        return self.devices

    @contextmanager
    def connect(self, device):
        assert device in self.devices
        self.threads.add(get_ident())
        self.opened.set()

        def read():
            while True:
                self.threads.add(get_ident())
                if self.events:
                    event = self.events.popleft()
                    if isinstance(event, Exception):
                        raise event
                    yield event
                else:
                    time.sleep(0.002)
                    yield None

        try:
            yield read()
        finally:
            self.closed.set()


def test_discovery_does_not_open_serial_and_capture_requires_known_id():
    driver = ScriptedDriver()
    with scanner.ScannerService(driver) as service:
        driver.devices.clear()
        assert service.discover() == []
        with pytest.raises(scanner.ScannerNotFound):
            service.start_capture("/dev/arbitrary", owner="test")
        assert not driver.opened.is_set()
        driver.devices.append(DEVICE)
        assert service.discover() == [DEVICE.public()]
        assert not driver.opened.is_set()


def test_robust_median_flags_noisy_reading_and_preserves_individual_samples():
    driver = ScriptedDriver(sample(td=1.1), sample(td=1.2), sample("#FFFFFF", 999))
    with scanner.ScannerService(driver) as service:
        device = service.discover()[0]
        capture = service.start_capture(device["id"], owner="test")
        result = completed(service, capture["id"])["result"]
        measurement = Measurement(scope="spool", scope_id="local:test", **result)
        assert (measurement.hex, measurement.td_mm) == ("#162738", 1.2)
        assert (measurement.sample_count, measurement.stability) == (3, "unstable")
        assert len(measurement.raw_data["samples"]) == 3
        assert measurement.raw_data["samples"][2]["raw"] == "0,,,,999,FFFFFF"
        assert result["raw_data"]["simulated"] is False
        result["raw_data"]["samples"].clear()
        assert (
            len(
                service.capture_status(capture["id"], owner="test")["result"][
                    "raw_data"
                ]["samples"]
            )
            == 3
        )
        assert len(driver.threads) == 1
        assert get_ident() not in driver.threads
        assert driver.closed.is_set()


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        ([sample()], "unknown"),
        ([sample(), sample()], "unknown"),
        ([sample(), sample("#162750")], "unstable"),
        ([sample(), sample(), sample("#16273E")], "stable"),
        ([sample(), sample(), sample("#16273F")], "unstable"),
        ([sample(td=0.1), sample(td=0.2), sample(td=0.2)], "stable"),
        ([sample(td=3.2), sample(td=3.2), sample(td=3.53)], "unstable"),
    ],
)
def test_repeatability_uses_entire_sample_span(samples, expected):
    assert scanner._aggregate(DEVICE, samples)["stability"] == expected


@pytest.mark.parametrize(
    "params",
    [
        {"sample_count": 0},
        {"sample_count": 16},
        {"sample_count": True},
        {"timeout_s": float("nan")},
        {"timeout_s": float("inf")},
        {"timeout_s": 181},
        {"timeout_s": 0},
        {"owner": ""},
    ],
)
def test_invalid_request_does_not_start_worker(params):
    with scanner.ScannerService(ScriptedDriver()) as service, pytest.raises(ValueError):
        service.start_capture(DEVICE.id, **({"owner": "test"} | params))


def test_timeout_drops_partial_result_and_retry_starts_fresh():
    driver = ScriptedDriver(sample("#000000"))
    with scanner.ScannerService(driver) as service:
        service.discover()
        first = service.start_capture(DEVICE.id, owner="test", timeout_s=0.1)
        status = completed(service, first["id"])
        assert (status["state"], status["sample_count"], status["result"]) == (
            "timeout",
            1,
            None,
        )
        driver.events.extend([sample("#FFFFFF")] * 3)
        second = service.start_capture(DEVICE.id, owner="test")
        result = completed(service, second["id"])["result"]
        assert result["hex"] == "#FFFFFF" and result["stability"] == "stable"


def test_disconnection_then_replug():
    driver = ScriptedDriver(sample(), OSError("port disconnected"))
    with scanner.ScannerService(driver) as service:
        service.discover()
        failed = completed(
            service, service.start_capture(DEVICE.id, owner="test")["id"]
        )
        assert (failed["state"], failed["result"], failed["sample_count"]) == (
            "error",
            None,
            1,
        )
        assert driver.closed.is_set()
        driver.devices.clear()
        # Disappearance between last discovery and open must fail on the worker.
        missing = completed(
            service, service.start_capture(DEVICE.id, owner="test")["id"]
        )
        assert "disconnected" in missing["message"]
        assert service.discover() == []
        driver.devices.append(DEVICE)
        driver.events.append(sample())
        service.discover()
        retry = service.start_capture(DEVICE.id, owner="test", sample_count=1)
        assert completed(service, retry["id"])["state"] == "complete"


def test_exclusive_capture_owner_cancel_and_shutdown():
    driver = ScriptedDriver()
    with scanner.ScannerService(driver) as service:
        service.discover()
        capture_id = service.start_capture(DEVICE.id, owner="test")["id"]
        assert driver.opened.wait(2)
        with pytest.raises(scanner.ScannerBusy):
            service.start_capture(DEVICE.id, owner="other")
        with pytest.raises(scanner.ScannerNotFound):
            service.capture_status(capture_id, owner="other")
        with pytest.raises(scanner.ScannerNotFound):
            service.cancel(capture_id, owner="other")
        assert service.discover() == [DEVICE.public()]
        status = service.cancel(capture_id, owner="test")
        assert (status["state"], status["result"]) == ("cancelled", None)
    assert driver.closed.is_set()
    with pytest.raises(scanner.ScannerUnavailable):
        service.discover()


def test_context_closes_unfinished_capture():
    driver = ScriptedDriver()
    with scanner.ScannerService(driver) as service:
        service.discover()
        capture_id = service.start_capture(DEVICE.id, owner="test")["id"]
        assert driver.opened.wait(2)
    assert driver.closed.is_set()
    assert service.capture_status(capture_id, owner="test")["state"] == "cancelled"


def test_capture_history_is_bounded_and_expires(monkeypatch):
    monkeypatch.setattr(scanner, "MAX_CAPTURES", 2)
    driver = ScriptedDriver(sample(), sample(), sample())
    with scanner.ScannerService(driver) as service:
        service.discover()
        ids = []
        for _ in range(3):
            capture = service.start_capture(DEVICE.id, owner="test", sample_count=1)
            assert completed(service, capture["id"])["state"] == "complete"
            ids.append(capture["id"])
        with pytest.raises(scanner.ScannerNotFound):
            service.capture_status(ids[0], owner="test")
        monkeypatch.setattr(scanner, "RETENTION_S", 0)
        with pytest.raises(scanner.ScannerNotFound):
            service.capture_status(ids[-1], owner="test")


def test_simulation_runs_without_serial_packages(monkeypatch):
    monkeypatch.setitem(sys.modules, "td1s", None)
    monkeypatch.setitem(sys.modules, "serial", None)
    monkeypatch.delenv("CHROMA_SCANNER_SIMULATED", raising=False)
    with (
        scanner.ScannerService() as service,
        pytest.raises(scanner.ScannerUnavailable, match="extra scanner"),
    ):
        service.discover()
    monkeypatch.setenv("CHROMA_SCANNER_SIMULATED", "1")
    with scanner.ScannerService() as service:
        device = service.discover()[0]
        assert device["simulated"]
        capture = service.start_capture(device["id"], owner="test")
        result = completed(service, capture["id"])["result"]
        assert (result["source"], result["stability"]) == ("simulated-td1s", "stable")
        assert result["raw_data"]["simulated"] is True


def test_bounded_serial_replay_uses_upstream_parser_and_flushes_stale_input(
    monkeypatch,
):
    td1s = pytest.importorskip("td1s")
    serial = pytest.importorskip("serial")
    matching = SimpleNamespace(
        device="TEST-PORT", serial_number=None, description=None, vid=0xE4B2, pid=0x0045
    )
    other = SimpleNamespace(
        device="OTHER-PORT", serial_number=None, description=None, vid=1, pid=2
    )
    monkeypatch.setattr(td1s.td1s.list_ports, "comports", lambda: [other, matching])

    class Replay:
        def __init__(self):
            self.closed = False
            self.data = deque([b"0,,,,6.9,FFFFFF\n"])
            self.chunks = [
                b"clearScreen\r\n",
                b"",
                b"0,,,,,\r\n",
                b"0,,,,nan,FF0000\n",
                b"0,,,,inf,FF0000\n",
                b"0,,,,-1,FF0000\n",
                b"0,,,,99999,FF0000\n",
                b"0,,,,2.0,###FF0000\n",
                b"\xff0,,,,2.0,FFFFFF\n",
                b"0,,,,2.0,000000\x00\n",
                b"0" * scanner.MAX_FRAME_BYTES,
                b",,,,2.0,000000\n",
                b"0,,,,2.",
                b"",
                b"1,123456\r\n",
                b"0,,,,2.2,#123455\n",
                b"0,,,,2.2,123457\n",
            ]

        def reset_input_buffer(self):
            self.data = deque(self.chunks)

        def read_until(self, delimiter, size):
            assert delimiter == b"\n" and size == scanner.MAX_FRAME_BYTES
            return self.data.popleft()

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self.closed = True

    port = Replay()

    def serial_open(path, baudrate, timeout, **opts):
        assert path == "TEST-PORT" and baudrate == 115200
        assert 0 < timeout < 1
        if os.name == "posix":
            assert opts == {"exclusive": True}
        return port

    monkeypatch.setattr(serial, "Serial", serial_open)
    with scanner.ScannerService(scanner.TD1SDriver()) as service:
        devices = service.discover()
        assert len(devices) == 1
        assert devices[0]["label"] == "BIQU TD1S (TEST-PORT)"
        capture = service.start_capture(devices[0]["id"], owner="test")
        result = completed(service, capture["id"])["result"]
        assert port.closed and result["source"] == "biqu-td1s"
        assert result["td_mm"] == 2.2 and result["hex"] == "#123456"
        assert [s["raw"] for s in result["raw_data"]["samples"]] == [
            "0,,,,2.1,123456",
            "0,,,,2.2,#123455",
            "0,,,,2.2,123457",
        ]


@pytest.mark.skipif(os.name != "posix", reason="Pseudo-terminals require POSIX")
def test_pyserial_over_a_real_pseudoterminal(monkeypatch):
    td1s = pytest.importorskip("td1s")
    master, slave = os.openpty()
    try:
        path = os.ttyname(slave)
        monkeypatch.setattr(
            td1s, "discover_devices", lambda: [td1s.DeviceInfo(path, None, "Test")]
        )
        with scanner.ScannerService(scanner.TD1SDriver()) as service:
            device = service.discover()[0]
            capture = service.start_capture(device["id"], owner="test", sample_count=1)
            wait_for(
                lambda: (
                    "Waiting for filament"
                    in service.capture_status(capture["id"], owner="test")["message"]
                )
            )
            os.write(master, b"clearScreen\r\n0,,,,1.7,87a6f5\r\n")
            result = completed(service, capture["id"])["result"]
            assert result["td_mm"] == 1.7 and result["hex"] == "#87A6F5"
    finally:
        os.close(master)
        os.close(slave)
