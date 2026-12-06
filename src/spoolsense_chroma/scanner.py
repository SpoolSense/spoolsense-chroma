"""Host-owned, read-only filament scanner capture. Serial support is optional."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from statistics import median
from threading import Event, Lock
from typing import Protocol, Self
from uuid import uuid4

MAX_SAMPLES = 15
MAX_FRAME_BYTES = 512
MAX_CAPTURES = 16
RETENTION_S = 600
USB_READ_TIMEOUT_S = 0.1


class ScannerUnavailable(RuntimeError):
    pass


class ScannerBusy(RuntimeError):
    pass


class ScannerNotFound(LookupError):
    pass


@dataclass(frozen=True)
class ScannerDevice:
    id: str
    label: str
    simulated: bool
    port: str = field(default="", repr=False)

    def public(self) -> dict:
        return {"id": self.id, "label": self.label, "simulated": self.simulated}


@dataclass(frozen=True)
class Sample:
    hex: str
    td_mm: float
    measured_at: str
    raw: str


class ScannerDriver(Protocol):
    """Each iterator step must return within a short read timeout, including idle."""

    def discover(self) -> list[ScannerDevice]: ...

    def connect(
        self, device: ScannerDevice
    ) -> AbstractContextManager[Iterator[Sample | None]]: ...


def _td1s_modules():
    try:
        import serial
        import td1s
    except ImportError as exc:
        raise ScannerUnavailable(
            "Install the scanner extra on the Chroma host (uv sync --extra scanner)."
        ) from exc
    return serial, td1s


def _frames(port) -> Iterator[bytes | None]:
    """Assemble fragments across timeouts. Discard a whole overlong frame."""
    pending = bytearray()
    discard = False
    while True:
        chunk = port.read_until(b"\n", size=MAX_FRAME_BYTES)
        complete = chunk.endswith(b"\n")
        if len(pending) + len(chunk) > MAX_FRAME_BYTES:
            discard = True
            pending.clear()
        if not discard:
            pending.extend(chunk)
        frame = bytes(pending).rstrip(b"\r\n") if complete and not discard else None
        if complete:
            pending.clear()
            discard = False
        yield frame


def _read_td1s(port, td1s) -> Iterator[Sample | None]:
    for frame in _frames(port):
        if (
            not frame
            or not frame.isascii()
            or not (line := frame.decode()).isprintable()
        ):
            yield None
            continue
        fields = line.split(",", 6)
        if len(fields) < 6 or not re.fullmatch(r"#?[0-9a-fA-F]{6}", fields[5].strip()):
            yield None
            continue
        reading = td1s.parse_measurement(line)
        # Reject non-finite, negative or implausibly large values. This is an
        # input bound in mm, independent of the device's calibration range.
        if reading is None or not 0 <= reading.td <= 10_000:
            yield None
            continue
        yield Sample(reading.color, reading.td, reading.measured_at.isoformat(), line)


class TD1SDriver:
    def discover(self) -> list[ScannerDevice]:
        _, td1s = _td1s_modules()
        devices = []
        for info in td1s.discover_devices():
            identity = f"{info.port}\0{info.serial_number or ''}".encode()
            device_id = "td1s-" + hashlib.sha256(identity).hexdigest()[:24]
            devices.append(
                ScannerDevice(device_id, f"BIQU TD1S ({info.port})", False, info.port)
            )
        return devices

    @contextmanager
    def connect(self, device: ScannerDevice) -> Iterator[Iterator[Sample | None]]:
        serial, td1s = _td1s_modules()
        options = {"exclusive": True} if os.name == "posix" else {}
        with serial.Serial(
            device.port, td1s.DEFAULT_BAUDRATE, timeout=USB_READ_TIMEOUT_S, **options
        ) as port:
            port.reset_input_buffer()
            yield _read_td1s(port, td1s)


class SimulatedDriver:
    def __init__(self, *, interval_s: float = USB_READ_TIMEOUT_S) -> None:
        if not 0 <= interval_s <= USB_READ_TIMEOUT_S:
            raise ValueError(
                "Simulated read interval must be between 0 and 0.1 seconds"
            )
        self.interval_s = interval_s

    def discover(self) -> list[ScannerDevice]:
        return [ScannerDevice("simulated-td1s", "Simulated BIQU TD1S", True)]

    @contextmanager
    def connect(self, device: ScannerDevice) -> Iterator[Iterator[Sample]]:
        def samples():
            while True:
                for color, td in [
                    ("#476989", 3.4),
                    ("#486A88", 3.45),
                    ("#49698A", 3.42),
                ]:
                    time.sleep(self.interval_s)
                    yield Sample(
                        color,
                        td,
                        datetime.now(UTC).isoformat(),
                        f"0,,,,{td},{color[1:]}",
                    )

        yield samples()


def _aggregate(device: ScannerDevice, samples: list[Sample]) -> dict:
    channels = [
        [int(sample.hex[start : start + 2], 16) for sample in samples]
        for start in (1, 3, 5)
    ]
    values = [sample.td_mm for sample in samples]
    td = median(values)
    color = "#" + "".join(f"{round(median(channel)):02X}" for channel in channels)
    rgb_span = max(max(channel) - min(channel) for channel in channels)
    td_span = max(values) - min(values)
    # Repeatability heuristics. A single outlier counts towards the span,
    # even when it does not affect the median.
    stability = "unknown"
    if rgb_span > 6 or td_span > max(0.1, 0.1 * td) + 1e-9:
        stability = "unstable"
    elif len(samples) >= 3:
        stability = "stable"
    return {
        "source": "simulated-td1s" if device.simulated else "biqu-td1s",
        "device": device.id,
        "sample_type": "raw_filament",
        "measured_at": samples[-1].measured_at,
        "sample_count": len(samples),
        "hex": color,
        "td_mm": td,
        "stability": stability,
        "raw_data": {
            "simulated": device.simulated,
            "device_label": device.label,
            "samples": [asdict(sample) for sample in samples],
            "rgb_max_channel_span": rgb_span,
            "td_span_mm": td_span,
        },
    }


@dataclass
class _Capture:
    device: ScannerDevice
    owner: str
    target: int
    id: str = field(default_factory=lambda: str(uuid4()))
    stopped: Event = field(default_factory=Event)
    count: int = 0
    state: str = "running"
    message: str = "Connecting to scanner."
    result: dict | None = None
    finished: float | None = None

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "device_id": self.device.id,
            "simulated": self.device.simulated,
            "state": self.state,
            "message": self.message,
            "sample_count": self.count,
            "target_count": self.target,
            "result": deepcopy(self.result),
        }


class ScannerService:
    """Serialize discovery and port access. No USB work runs on construction."""

    def __init__(self, driver: ScannerDriver | None = None) -> None:
        if driver is None:
            driver = (
                SimulatedDriver()
                if os.getenv("CHROMA_SCANNER_SIMULATED") == "1"
                else TD1SDriver()
            )
        self._driver = driver
        self._worker = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="chroma-scanner"
        )
        self._lock = Lock()
        self._devices: dict[str, ScannerDevice] = {}
        self._discovery: Future | None = None
        self._captures: dict[str, _Capture] = {}
        self._active: _Capture | None = None
        self._closed = False

    def _refresh(self) -> dict[str, ScannerDevice]:
        try:
            return {d.id: d for d in self._driver.discover()}
        except OSError as exc:
            raise ScannerUnavailable(
                "Could not enumerate serial devices on the Chroma host."
            ) from exc

    def discover(self) -> list[dict]:
        with self._lock:
            if self._closed:
                raise ScannerUnavailable("Scanner service is closed.")
            if self._active:
                return [d.public() for d in self._devices.values()]
            if self._discovery is None:
                self._discovery = self._worker.submit(self._refresh)
            future = self._discovery
        try:
            devices = future.result()
            with self._lock:
                if self._discovery is future:
                    self._devices = devices
                return [d.public() for d in devices.values()]
        finally:
            with self._lock:
                if self._discovery is future:
                    self._discovery = None

    def _expire(self) -> None:
        now = time.monotonic()
        for key, capture in list(self._captures.items()):
            if capture.finished is not None and now - capture.finished >= RETENTION_S:
                del self._captures[key]

    def start_capture(
        self,
        device_id: str,
        *,
        owner: str,
        sample_count: int = 3,
        timeout_s: float = 60,
    ) -> dict:
        if type(sample_count) is not int or not 1 <= sample_count <= MAX_SAMPLES:
            raise ValueError(f"sample_count must be an integer from 1 to {MAX_SAMPLES}")
        if type(timeout_s) not in (float, int) or not 0 < timeout_s <= 180:
            raise ValueError("timeout_s must be greater than zero and at most 180")
        if not isinstance(owner, str) or not 1 <= len(owner) <= 256:
            raise ValueError("A capture owner is required")
        with self._lock:
            if self._closed:
                raise ScannerUnavailable("Scanner service is closed.")
            if self._active:
                raise ScannerBusy("Another capture is using the scanner.")
            device = self._devices.get(device_id)
            if device is None:
                raise ScannerNotFound(
                    "Scanner was not discovered. Refresh the device list."
                )
            self._expire()
            if len(self._captures) >= MAX_CAPTURES:
                del self._captures[next(iter(self._captures))]
            capture = _Capture(device, owner, sample_count)
            self._captures[capture.id] = self._active = capture
            self._worker.submit(self._capture, capture, time.monotonic() + timeout_s)
            return capture.snapshot()

    def _capture(self, capture: _Capture, deadline: float) -> None:
        state, message = "timeout", "Timed out waiting for fresh filament readings."
        result = None
        try:
            device = self._refresh().get(capture.device.id)
            if device is None:
                raise ScannerUnavailable(
                    "Scanner was disconnected. Reconnect it and refresh devices."
                )
            if not capture.stopped.is_set() and time.monotonic() < deadline:
                with self._driver.connect(device) as stream:
                    with self._lock:
                        capture.message = "Waiting for filament. Insert or reinsert it for each reading."
                    samples = []
                    while not capture.stopped.is_set() and time.monotonic() < deadline:
                        sample = next(stream)
                        if sample is None or time.monotonic() >= deadline:
                            continue
                        samples.append(sample)
                        with self._lock:
                            capture.count = len(samples)
                        if len(samples) == capture.target:
                            result = _aggregate(device, samples)
                            state, message = "complete", "Capture complete."
                            break
        except ScannerUnavailable as exc:
            state, message = "error", str(exc)
        except (OSError, StopIteration):
            state, message = (
                "error",
                (
                    "Scanner could not be opened or disconnected. Check serial permissions, "
                    "close other scanner apps, then reconnect and refresh devices."
                ),
            )
        except Exception:
            # Ensure a failed adapter never leaves the port reserved.
            logging.getLogger(__name__).exception("Unexpected scanner driver failure")
            state, message = "error", "Scanner driver failed while reading the device."
        finally:
            with self._lock:
                if capture.stopped.is_set():
                    state, message = "cancelled", "Capture cancelled."
                capture.state, capture.message = state, message
                capture.result = result if state == "complete" else None
                capture.finished = time.monotonic()
                self._active = None

    def _owned(self, capture_id: str, owner: str) -> _Capture:
        self._expire()
        capture = self._captures.get(capture_id)
        if capture is None or owner != capture.owner:
            raise ScannerNotFound("Capture not found.")
        return capture

    def capture_status(self, capture_id: str, *, owner: str) -> dict:
        with self._lock:
            return self._owned(capture_id, owner).snapshot()

    def cancel(self, capture_id: str, *, owner: str) -> dict:
        with self._lock:
            capture = self._owned(capture_id, owner)
            if capture.state == "running":
                capture.stopped.set()
                capture.state, capture.message = "cancelled", "Capture cancelled."
            return capture.snapshot()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._active:
                self._active.stopped.set()
        self._worker.shutdown(wait=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
