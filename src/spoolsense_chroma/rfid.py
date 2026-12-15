"""Read current RFID tag identity without sending scanner or printer commands."""

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import RLock
from time import monotonic, sleep
from uuid import uuid4

import httpx

from .rfid_settings import RfidSettings

HTTP_POLL_INTERVAL = 1.0
HTTP_TIMEOUT = 1.5
HTTP_TAG_MAX_AGE = HTTP_TIMEOUT + HTTP_POLL_INTERVAL
MQTT_TAG_MAX_AGE = 180.0
MAX_STATUS_BYTES = 16384
_UID_NOISE = re.compile(r'[\s:_.\-"]+')


class RfidUnavailable(ValueError):
    pass


def normalize_uid(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 512:
        return None
    uid = _UID_NOISE.sub("", value).lower().removeprefix("0x")
    return uid if re.fullmatch(r"[a-f0-9]{1,128}", uid) else None


@dataclass(frozen=True)
class Tag:
    uid: str
    tag_data_valid: bool
    spoolman_id: int | None


def _parse_status(payload: bytes, *, device_id: str | None = None) -> Tag | None:
    if len(payload) > MAX_STATUS_BYTES:
        raise RfidUnavailable("Scanner status exceeds the response limit.")
    try:
        body = json.loads(payload)
    except (ValueError, RecursionError):
        raise RfidUnavailable("Scanner did not return valid tag status.") from None
    if not isinstance(body, dict) or type(body.get("present")) is not bool:
        raise RfidUnavailable("Scanner did not report tag presence.")
    if device_id is not None:
        observed_id = body.get("device_id")
        if not isinstance(observed_id, str) or observed_id.lower() != device_id:
            raise RfidUnavailable(
                "Scanner device ID does not match the configured reader."
            )
    if not body["present"]:
        return None
    uid = normalize_uid(body.get("uid"))
    valid = body.get("tag_data_valid")
    if uid is None or type(valid) is not bool:
        raise RfidUnavailable("Scanner did not report a valid tag UID and data status.")
    if device_id is not None:
        spoolman = body.get("spoolman")
        spool_id = spoolman.get("spool_id") if isinstance(spoolman, dict) else None
    else:
        spool_id = body.get("spoolman_id")
    return Tag(uid, valid, spool_id if type(spool_id) is int and spool_id > 0 else None)


@dataclass(frozen=True)
class Observation:
    state: str = "waiting"
    message: str = "Waiting for scanner status."
    tag: Tag | None = None
    observed_at: str | None = None
    observed_monotonic: float | None = None
    reading_id: str | None = None


class TagReader:
    def __init__(self):
        self.lock = RLock()
        self.observation = Observation()
        self.closed = False

    def _record(self, tag: Tag | None) -> None:
        reading_id = (
            self.observation.reading_id if self.observation.tag == tag else None
        )
        self.observation = Observation(
            state="present" if tag else "absent",
            message="Tag detected." if tag else "No tag present.",
            tag=tag,
            observed_at=datetime.now(UTC).isoformat(),
            observed_monotonic=monotonic(),
            reading_id=(reading_id or uuid4().hex) if tag else None,
        )

    def _clear(self, state: str, message: str) -> None:
        self.observation = Observation(state, message)

    def snapshot(self) -> Observation:
        with self.lock:
            return self.observation


class HttpTagReader(TagReader):
    def __init__(self, settings: RfidSettings, *, transport=None):
        super().__init__()
        self.device_id = settings.device_id
        self.url = f"http://{settings.scanner_host}/api/status"
        self.http = httpx.Client(
            timeout=HTTP_TIMEOUT,
            trust_env=False,
            follow_redirects=False,
            headers={
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "Cache-Control": "no-cache",
            },
            transport=transport,
        )
        self.next_poll = 0.0

    def _poll(self) -> Tag | None:
        started = monotonic()
        with self.http.stream("GET", self.url) as response:
            response.raise_for_status()
            if (
                response.headers.get("content-encoding", "identity").lower()
                != "identity"
            ):
                raise RfidUnavailable("Scanner returned an unsupported encoding.")
            data = bytearray()
            for chunk in response.iter_bytes():
                if len(data) + len(chunk) > MAX_STATUS_BYTES:
                    raise RfidUnavailable("Scanner status exceeds the response limit.")
                if monotonic() - started > HTTP_TIMEOUT:
                    raise RfidUnavailable("Scanner status request timed out.")
                data.extend(chunk)
        return _parse_status(data, device_id=self.device_id)

    def read(self, *, refresh=False) -> Observation:
        if refresh:
            with self.lock:
                delay = self.next_poll - monotonic()
            if delay > 0:
                sleep(delay)
        with self.lock:
            if self.closed or monotonic() < self.next_poll:
                return self.observation
            self.next_poll = monotonic() + HTTP_POLL_INTERVAL
            try:
                self._record(self._poll())
            except RfidUnavailable as exc:
                self._clear("unavailable", str(exc))
            except (httpx.HTTPError, OSError):
                self._clear("unavailable", "Could not read the scanner's HTTP status.")
            return self.observation

    def snapshot(self) -> Observation:
        with self.lock:
            reading = self.observation
            if (
                reading.observed_monotonic is not None
                and monotonic() - reading.observed_monotonic > HTTP_TAG_MAX_AGE
            ):
                return Observation(
                    "stale", "Scanner status is stale. Refresh the reader."
                )
            return reading

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self._clear("unavailable", "The scanner connection changed.")
            self.http.close()


class MqttTagReader(TagReader):
    def __init__(self, settings: RfidSettings, *, mqtt=None, http_transport=None):
        super().__init__()
        if mqtt is None:
            try:
                import paho.mqtt.client as mqtt
            except ImportError:
                raise RfidUnavailable(
                    "Install the RFID extra on the Chroma host to use MQTT."
                ) from None
        self.tag_topic = f"spoolsense/{settings.device_id}/tag/state"
        self.availability_topic = f"spoolsense/{settings.device_id}/availability"
        self.subscription_id = None
        self.subscribed = False
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311
        )
        self.client.on_connect = self._connected
        self.client.on_connect_fail = self._connect_failed
        self.client.on_disconnect = self._disconnected
        self.client.on_subscribe = self._subscribed
        self.client.on_message = self._message
        if settings.broker_username:
            self.client.username_pw_set(
                settings.broker_username, settings.broker_password
            )
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.connect_async(
            settings.broker_host, settings.broker_port, keepalive=15
        )
        self.verifier = (
            HttpTagReader(settings, transport=http_transport) if settings.scanner_host else None
        )
        if self.client.loop_start() != mqtt.MQTT_ERR_SUCCESS:
            if self.verifier is not None:
                self.verifier.close()
            raise RfidUnavailable("Could not start the MQTT scanner connection.")

    def _connected(self, client, _userdata, _flags, reason_code, _properties):
        with self.lock:
            if self.closed:
                return
            self.subscription_id = None
            self.subscribed = False
            if reason_code.is_failure:
                self._clear(
                    "unavailable", "MQTT broker rejected the scanner connection."
                )
                return
            result, subscription_id = client.subscribe(
                [(self.tag_topic, 0), (self.availability_topic, 0)]
            )
            if result != 0:
                self._clear(
                    "unavailable", "Could not subscribe to the configured scanner."
                )
                return
            self.subscription_id = subscription_id
            self._clear("waiting", "Waiting for the MQTT scanner subscriptions.")

    def _subscribed(self, _client, _userdata, mid, reason_codes, _properties):
        with self.lock:
            if (
                self.closed
                or self.subscription_id is None
                or self.subscription_id != mid
            ):
                return
            self.subscription_id = None
            self.subscribed = len(reason_codes) == 2 and not any(
                code.is_failure for code in reason_codes
            )
            if self.subscribed:
                self._clear("waiting", "Scan a tag to receive a live MQTT reading.")
            else:
                self._clear("unavailable", "MQTT broker denied a scanner subscription.")

    def _connect_failed(self, _client, _userdata):
        with self.lock:
            if not self.closed:
                self.subscription_id = None
                self.subscribed = False
                self._clear("unavailable", "Could not reach the MQTT broker.")

    def _disconnected(self, _client, _userdata, _flags, _reason_code, _properties):
        with self.lock:
            if not self.closed:
                self.subscription_id = None
                self.subscribed = False
                self._clear(
                    "unavailable",
                    "MQTT broker disconnected. Scan again after reconnecting.",
                )

    def _message(self, _client, _userdata, message):
        with self.lock:
            if self.closed or not self.subscribed:
                return
            if message.topic == self.availability_topic:
                if message.payload == b"offline":
                    self._clear("unavailable", "The RFID reader is offline.")
                elif (
                    message.payload == b"online"
                    and self.observation.state == "unavailable"
                ):
                    self._clear("waiting", "Scan a tag to receive a live MQTT reading.")
                return
            if message.topic != self.tag_topic or message.dup:
                return
            if message.retain:
                if self.observation.state == "waiting":
                    self._clear(
                        "stale",
                        "MQTT replayed stored tag status. Scan again for a live reading.",
                    )
                return
            try:
                self.snapshot()
                self._record(_parse_status(message.payload))
            except RfidUnavailable as exc:
                self._clear("unavailable", str(exc))

    def snapshot(self) -> Observation:
        with self.lock:
            observation = self.observation
            timestamp = observation.observed_monotonic
            if observation.tag and (timestamp is None or monotonic() - timestamp >= MQTT_TAG_MAX_AGE):
                if self.verifier is None:
                    self._clear("stale", "The MQTT tag reading expired. Scan again.")
                    return self.observation
                return Observation("stale", "Could not verify the MQTT tag with the scanner's HTTP status.")
            return observation

    def read(self, *, refresh=False) -> Observation:
        with self.lock:
            current = self.snapshot()
            pending = self.observation
            if self.verifier is None or pending.tag is None or (not refresh and current.state != "stale"):
                return current
        # MQTT remains the identity source. HTTP confirms continued presence of
        # a held tag and detects removal even if the MQTT transition was lost.
        verified = self.verifier.read(refresh=refresh)
        with self.lock:
            if self.observation.reading_id != pending.reading_id:
                return self.snapshot()
            if verified.state == "absent":
                self._record(None)
            elif verified.tag is None:
                self.observation = replace(self.observation, observed_monotonic=None)
            elif verified.tag.uid != pending.tag.uid or (
                pending.tag.spoolman_id is not None
                and verified.tag.spoolman_id not in (None, pending.tag.spoolman_id)
            ):
                self._clear("stale", "The scanner tag changed. Scan the current tag again.")
            else:
                self._record(pending.tag)
            return self.snapshot()

    def recheck_presence(self, observation: Observation) -> Observation:
        """Refresh a selection's HTTP verification if Spoolman took too long."""
        current = self.snapshot()
        checked_at = observation.observed_monotonic
        if (
            self.verifier is not None
            and current.reading_id == observation.reading_id
            and checked_at is not None
            and monotonic() - checked_at > HTTP_TAG_MAX_AGE
        ):
            return self.read(refresh=True)
        return current

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self._clear("unavailable", "The scanner connection changed.")
        self.client.disconnect()
        self.client.loop_stop()
        if self.verifier is not None:
            self.verifier.close()


def spool_uid_links(spool: dict) -> tuple[set[str], str | None]:
    tags = spool.get("tags")
    native = (
        {
            uid
            for tag in tags
            if isinstance(tag, dict)
            and (uid := normalize_uid(tag.get("uid"))) is not None
        }
        if isinstance(tags, list)
        else set()
    )
    extra = spool.get("extra")
    legacy = normalize_uid(extra.get("nfc_id")) if isinstance(extra, dict) else None
    return native, legacy


def candidate_agrees_with_uid(spool: dict, uid: str) -> bool:
    native, legacy = spool_uid_links(spool)
    if native:
        return uid in native
    return legacy in (None, uid)


def find_uid_spool(spools: list[dict], uid: str) -> tuple[int | None, str]:
    native = set()
    legacy = set()
    for spool in spools:
        if spool.get("archived", False) is not False:
            continue
        native_uids, legacy_uid = spool_uid_links(spool)
        if uid in native_uids:
            native.add(spool["id"])
        if not native_uids and legacy_uid == uid:
            legacy.add(spool["id"])
    matches = native or legacy
    if len(matches) == 1:
        return next(iter(matches)), "native_uid" if native else "legacy_uid"
    return None, "ambiguous" if matches else "unknown"
