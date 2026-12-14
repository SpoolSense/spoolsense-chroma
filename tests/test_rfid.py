import json
import stat
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from spoolsense_chroma import rfid
from spoolsense_chroma.inventory import SpoolmanClient
from spoolsense_chroma.inventory_api import InventoryAccess
from spoolsense_chroma.inventory_settings import SettingsInput
from spoolsense_chroma.rfid import HttpTagReader, MqttTagReader, find_uid_spool
from spoolsense_chroma.rfid_api import RfidAccess
from spoolsense_chroma.rfid_settings import RfidSettings


def scanner_status(**changes):
    return {
        "device_id": "aabbcc",
        "firmware_version": "test",
        "present": True,
        "uid": "AA:01",
        "tag_data_valid": True,
        **changes,
    }


def spool(spool_id, **changes):
    return {
        "id": spool_id,
        "archived": False,
        "filament": {
            "id": 1,
            "name": "Sample",
            "material": "PLA",
            "color_hex": "123456",
        },
        **changes,
    }


def spool_list(*records):
    return httpx.Response(
        200, json=records, headers={"X-Total-Count": str(len(records))}
    )


def access(tmp_path, *, scanner=None, spoolman=None, public=False, reader_factory=None):
    db_path = tmp_path / "catalogue.sqlite3"
    inventory = InventoryAccess(
        db_path,
        public=public,
        client=SpoolmanClient(
            "http://spoolman.example.com", transport=httpx.MockTransport(spoolman)
        )
        if spoolman
        else None,
    )
    if scanner:

        def reader_factory(settings):
            assert settings.transport == "http"
            return HttpTagReader(settings, transport=httpx.MockTransport(scanner))

    service = RfidAccess(
        db_path, inventory, public=public, reader_factory=reader_factory
    )
    app = FastAPI()
    app.include_router(service.router())
    return service, TestClient(app)


def test_http_identity_validates_candidate_and_polls_at_most_once_per_second(
    tmp_path, monkeypatch
):
    clock = [100.0]
    monkeypatch.setattr(rfid, "monotonic", lambda: clock[0])
    reports = iter(
        [
            scanner_status(spoolman={"spool_id": 7}),
            scanner_status(present=False, uid="", tag_data_valid=False),
            scanner_status(device_id="112233"),
        ]
    )
    scanner_calls = []
    inventory_calls = []

    def scanner(request):
        scanner_calls.append(request)
        assert str(request.url) == "http://reader.local/api/status"
        assert request.method == "GET"
        return httpx.Response(200, json=next(reports))

    def spoolman(request):
        inventory_calls.append(request)
        assert request.method == "GET"
        if request.url.path == "/api/v1/spool":
            return spool_list(spool(7, tags=[{"uid": "aa01"}]))
        assert request.url.path == "/api/v1/spool/7"
        return httpx.Response(200, json=spool(7, tags=[{"uid": "aa01"}]))

    rfid_access, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    with http:
        assert http.get("/api/rfid/identity").json()["state"] == "unconfigured"
        assert (
            http.post(
                "/api/rfid/settings",
                json={"device_id": "AABBCC", "scanner_host": "reader.local"},
            ).status_code
            == 200
        )
        assert scanner_calls == []
        current = http.get("/api/rfid/identity").json()
        assert current["state"] == "present" and current["uid"] == "aa01"
        assert current["observed_at"] and current["reading_id"]
        assert current["resolution"] == "native_uid"
        assert current["spool"]["spool_scope_id"].endswith(":spool:7")
        assert http.get("/api/rfid/identity").json() == current
        assert len(scanner_calls) == 1 and len(inventory_calls) == 2

        clock[0] += 1
        removed = http.get("/api/rfid/identity").json()
        assert removed["state"] == "absent"
        assert removed["uid"] is removed["spool"] is removed["reading_id"] is None

        clock[0] += 1
        mismatch = http.get("/api/rfid/identity").json()
        assert mismatch["state"] == "unavailable"
        assert "does not match" in mismatch["message"]
        assert mismatch["spool"] is None
    rfid_access.close()


@pytest.mark.parametrize(
    "candidate",
    [
        spool(2, archived=True),
        spool(2, tags=[{"uid": "bb01"}]),
        spool(2, extra={"nfc_id": "bb01"}),
        None,
    ],
)
def test_http_uses_uid_fallback_when_scanner_candidate_is_invalid(tmp_path, candidate):
    def scanner(request):
        assert request.method == "GET"
        return httpx.Response(200, json=scanner_status(spoolman={"spool_id": 2}))

    def spoolman(request):
        assert request.method == "GET"
        if request.url.path == "/api/v1/spool/2":
            return (
                httpx.Response(200, json=candidate)
                if candidate is not None
                else httpx.Response(404)
            )
        if request.url.path == "/api/v1/spool":
            assert request.url.params["allow_archived"] == "false"
            return spool_list(
                spool(2, archived=True, tags=[{"uid": "aa01"}]),
                spool(3, extra={"nfc_id": '"0xAA-01"'}),
                spool(4, tags=[{"uid": "AA:01"}]),
            )
        assert request.url.path == "/api/v1/spool/4"
        return httpx.Response(200, json=spool(4, tags=[{"uid": "aa01"}]))

    rfid_access, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        settings.update(
            trust_spoolman_ids=True,
            spoolman_namespace=http.get("/api/rfid/settings").json()[
                "spoolman_namespace"
            ],
        )
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity").json()
        assert result["resolution"] == "native_uid"
        assert result["spool"]["spool_id"] == 4
    rfid_access.close()


def test_numeric_spool_id_confirmation_binds_to_current_spoolman_namespace(tmp_path):
    def scanner(_request):
        return httpx.Response(200, json=scanner_status(spoolman={"spool_id": 7}))

    def spoolman(request):
        assert request.method == "GET"
        if request.url.path == "/api/v1/spool/7":
            return httpx.Response(200, json=spool(7))
        assert request.url.path == "/api/v1/spool"
        return spool_list(spool(7))

    service, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    service.inventory.client_factory = lambda url, **_kwargs: SpoolmanClient(
        url, transport=httpx.MockTransport(spoolman)
    )
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        assert http.get("/api/rfid/identity").json()["resolution"] == "unknown"
        first = http.get("/api/rfid/settings").json()
        settings.update(
            trust_spoolman_ids=True, spoolman_namespace=first["spoolman_namespace"]
        )
        assert http.post("/api/rfid/settings", json=settings).json()[
            "trust_spoolman_ids"
        ]
        selected = http.get("/api/rfid/identity").json()
        assert selected["resolution"] == "scanner_id"
        assert first["spoolman_namespace"] in selected["spool"]["spool_scope_id"]
        service.inventory.update_settings(
            SettingsInput(url="http://other.example.com"), save=True
        )
        current = http.get("/api/rfid/settings").json()
        assert current["spoolman_namespace"] != first["spoolman_namespace"]
        assert not current["trust_spoolman_ids"]
        assert http.get("/api/rfid/identity").json()["spool"] is None
        assert http.post("/api/rfid/settings", json=settings).status_code == 409
    service.close()
    service.inventory.close()


@pytest.mark.parametrize(
    ("listed", "detail"),
    [
        (spool(7, tags=[{"uid": "aa01"}]), spool(7, tags=[{"uid": "bb01"}])),
        (
            spool(7, extra={"nfc_id": "aa01"}),
            spool(7, extra={"nfc_id": "aa01"}, tags=[{"uid": "bb01"}]),
        ),
    ],
)
def test_uid_lookup_rechecks_link_on_detail_response(tmp_path, listed, detail):
    def scanner(_request):
        return httpx.Response(200, json=scanner_status())

    def spoolman(request):
        if request.url.path == "/api/v1/spool":
            return spool_list(listed)
        assert request.url.path == "/api/v1/spool/7"
        return httpx.Response(200, json=detail)

    service, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity").json()
        assert result["resolution"] == "unknown"
        assert "tag link changed" in result["resolution_message"]
        assert result["spool"] is None
    service.close()


@pytest.mark.parametrize(
    ("other_link", "expected"),
    [
        ({"tags": [{"uid": "aa01"}]}, "native_uid"),
        ({"extra": {"nfc_id": "aa01"}}, "ambiguous"),
    ],
)
def test_untrusted_scanner_id_does_not_bypass_ranking_or_completeness(
    tmp_path, other_link, expected
):
    def scanner(_request):
        return httpx.Response(200, json=scanner_status(spoolman={"spool_id": 50}))

    records = [spool(index) for index in range(1, 102)]
    records[49] = spool(50, extra={"nfc_id": "aa01"})
    records[100] = spool(101, **other_link)
    list_requests = []

    def spoolman(request):
        if request.url.path == "/api/v1/spool":
            list_requests.append(request)
            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            return httpx.Response(200, json=records[offset:offset + limit],
                                  headers={"x-total-count": str(len(records))})
        assert request.url.path == "/api/v1/spool/101"
        return httpx.Response(200, json=records[100])

    service, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity").json()
        assert result["resolution"] == expected
        if expected == "ambiguous":
            assert result["spool"] is None
        else:
            assert result["spool"]["spool_id"] == 101
        assert [p.url.params["offset"] for p in list_requests] == ["0", "100", "0", "100"]
    service.close()


def test_uid_lookup_rejects_active_membership_changes_with_stable_count(tmp_path):
    legacy = spool(2, extra={"nfc_id": "aa01"})
    native = spool(101, tags=[{"uid": "aa01"}])
    records = [spool(1), legacy, *map(spool, range(3, 101)), native]
    requests = []

    def spoolman(request):
        assert request.url.path == "/api/v1/spool"
        offset = int(request.url.params["offset"])
        limit = int(request.url.params["limit"])
        if len(requests) == 1:
            # An archive and an unarchive balance each other out. The first
            # traversal skips the native match while count and order still look right.
            records.pop(0)
            records.append(spool(102))
        requests.append(offset)
        return httpx.Response(200, json=records[offset:offset + limit],
                              headers={"X-Total-Count": str(len(records))})

    service, http = access(
        tmp_path, spoolman=spoolman,
        scanner=lambda _request: httpx.Response(200, json=scanner_status()),
    )
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity").json()
        assert result["resolution"] == "unavailable"
        assert result["spool"] is None
        assert requests == [0, 100, 0, 100]
    service.close()


@pytest.mark.parametrize(
    "headers", [{}, {"X-Total-Count": "2"}, {"X-Total-Count": "unknown"}]
)
def test_uid_lookup_rejects_incomplete_active_spool_list(tmp_path, headers):
    def scanner(_request):
        return httpx.Response(200, json=scanner_status())

    def spoolman(request):
        assert request.url.path == "/api/v1/spool"
        return httpx.Response(
            200, json=[spool(7, extra={"nfc_id": "aa01"})], headers=headers
        )

    service, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity").json()
        assert result["resolution"] == "unavailable"
        assert "complete Spoolman inventory" in result["resolution_message"]
        assert result["spool"] is None
    service.close()


@pytest.mark.parametrize(
    "replacement_host", ["spoolman.example.com", "other.example.com"]
)
def test_selection_refresh_discards_result_from_replaced_inventory(
    tmp_path, monkeypatch, replacement_host
):
    def scanner(_request):
        return httpx.Response(200, json=scanner_status())

    linked = spool(7, tags=[{"uid": "aa01"}])

    def spoolman(request):
        if request.url.path == "/api/v1/spool":
            return spool_list(linked)
        assert request.url.path == "/api/v1/spool/7"
        return httpx.Response(200, json=linked)

    service, http = access(tmp_path, scanner=scanner, spoolman=spoolman)
    service.inventory.client_factory = lambda url, **_kwargs: SpoolmanClient(
        url, transport=httpx.MockTransport(spoolman)
    )
    resolve = service._resolve

    def replace_inventory(*args, **kwargs):
        result = resolve(*args, **kwargs)
        service.inventory.update_settings(
            SettingsInput(url=f"http://{replacement_host}"), save=True
        )
        return result

    monkeypatch.setattr(service, "_resolve", replace_inventory)
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        result = http.get("/api/rfid/identity?refresh=true").json()
        assert result["state"] == "waiting"
        assert result["spool"] is None and result["reading_id"] is None
        assert "Spoolman connection changed" in result["message"]
    service.close()
    service.inventory.close()


def test_selection_refresh_checks_reader_even_inside_poll_interval(
    tmp_path, monkeypatch
):
    clock = [100.0]
    monkeypatch.setattr(rfid, "monotonic", lambda: clock[0])

    def advance(delay):
        clock[0] += delay

    monkeypatch.setattr(rfid, "sleep", advance)
    reports = iter([scanner_status(), scanner_status(uid="bb01")])
    rfid_access, http = access(
        tmp_path, scanner=lambda request: httpx.Response(200, json=next(reports))
    )
    with http:
        settings = {"device_id": "aabbcc", "scanner_host": "reader.local"}
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        first = http.get("/api/rfid/identity?resolve=false").json()
        fresh = http.get("/api/rfid/identity?resolve=false&refresh=true").json()
        assert first["uid"] == "aa01" and fresh["uid"] == "bb01"
        assert fresh["reading_id"] != first["reading_id"]
        assert clock[0] == 101
    rfid_access.close()


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ([spool(1, extra={"nfc_id": '"0xAA:01"'})], (1, "legacy_uid")),
        (
            [spool(1, extra={"nfc_id": "AA-01"}), spool(2, extra={"nfc_id": "aa01"})],
            (None, "ambiguous"),
        ),
        (
            [spool(1, tags=[{"uid": "AA-01"}]), spool(2, tags=[{"uid": "aa01"}])],
            (None, "ambiguous"),
        ),
        ([spool(1, archived=True, tags=[{"uid": "aa01"}])], (None, "unknown")),
        (
            [spool(1, extra={"nfc_id": "aa01"}, tags=[{"uid": "bb01"}])],
            (None, "unknown"),
        ),
    ],
)
def test_uid_resolution_does_not_guess_between_claimants(records, expected):
    assert find_uid_spool(records, "aa01") == expected


class BrokerClient:
    def __init__(self, *_args, **_kwargs):
        self.calls = []

    def username_pw_set(self, *args):
        self.calls.append(("credentials", args))

    def reconnect_delay_set(self, **_kwargs):
        pass

    def connect_async(self, host, port, *, keepalive):
        self.calls.append(("connect", host, port, keepalive))

    def loop_start(self):
        self.calls.append(("start",))
        return 0

    def subscribe(self, topics):
        self.calls.append(("subscribe", topics))
        return 0, 1

    def disconnect(self):
        self.calls.append(("disconnect",))

    def loop_stop(self):
        self.calls.append(("stop",))

    def connected(self):
        self.on_connect(self, None, None, SimpleNamespace(is_failure=False), None)

    def suback(self, *failures, mid=1):
        codes = [SimpleNamespace(is_failure=failed) for failed in failures]
        self.on_subscribe(self, None, mid, codes, None)

    def send(self, topic, payload, *, retained=False, duplicate=False):
        self.on_message(
            self,
            None,
            SimpleNamespace(
                topic=topic, payload=payload, retain=retained, dup=duplicate
            ),
        )


@pytest.fixture
def mqtt():
    return SimpleNamespace(
        Client=BrokerClient,
        CallbackAPIVersion=SimpleNamespace(VERSION2=2),
        MQTTv311=4,
        MQTT_ERR_SUCCESS=0,
    )


def test_mqtt_exact_topics_and_unverified_reading_expiry(tmp_path, monkeypatch, mqtt):
    clock = [100.0]
    monkeypatch.setattr(rfid, "monotonic", lambda: clock[0])
    rfid_access, http = access(
        tmp_path, reader_factory=lambda settings: MqttTagReader(settings, mqtt=mqtt)
    )
    settings = {
        "device_id": "aabbcc",
        "broker_host": "broker.local",
        "broker_username": "example",
        "broker_password": "fixture-password",
    }
    request_path = "/api/rfid/identity?resolve=false"
    topic = "spoolsense/aabbcc/tag/state"
    payload = json.dumps(
        {"present": True, "uid": "aa01", "tag_data_valid": False, "spoolman_id": -1}
    ).encode()

    with http:
        saved = http.post("/api/rfid/settings", json=settings).json()
        assert saved["transport"] == "mqtt" and saved["password_configured"]
        assert "broker_password" not in saved and rfid_access.reader is None
        assert http.get(request_path).json()["state"] == "waiting"
        broker = rfid_access.reader.client
        broker.connected()
        assert broker.calls == [
            ("credentials", ("example", "fixture-password")),
            ("connect", "broker.local", 1883, 15),
            ("start",),
            ("subscribe", [(topic, 0), ("spoolsense/aabbcc/availability", 0)]),
        ]

        broker.suback(False, False)
        broker.send("spoolsense/112233/tag/state", payload)
        assert http.get(request_path).json()["state"] == "waiting"
        broker.send(topic, payload, retained=True)
        assert http.get(request_path).json()["state"] == "stale"
        broker.send(topic, payload, duplicate=True)
        assert http.get(request_path).json()["uid"] is None
        broker.send(topic, payload)
        reading = http.get(request_path).json()
        assert reading["state"] == "present" and reading["uid"] == "aa01"
        assert not reading["tag_data_valid"]

        clock[0] += rfid.MQTT_TAG_MAX_AGE
        expired = http.get(request_path).json()
        assert expired["state"] == "stale" and expired["reading_id"] is None
        broker.send(topic, payload)
        assert http.get(request_path).json()["reading_id"] != reading["reading_id"]
        broker.send("spoolsense/aabbcc/availability", b"offline")
        assert http.get(request_path).json()["state"] == "unavailable"
        broker.send(topic, payload)
        broker.on_disconnect(broker, None, None, None, None)
        assert http.get(request_path).json()["uid"] is None
        broker.connected()
        broker.suback(False, False)
        broker.send(topic, payload)
        broker.send(topic, b'{"present":false,"uid":"","spoolman_id":-1}')
        assert http.get(request_path).json()["state"] == "absent"
    rfid_access.close()
    assert broker.calls[-2:] == [("disconnect",), ("stop",)]


def test_mqtt_uses_http_to_verify_held_tags_and_detect_missed_removal(monkeypatch, mqtt):
    clock = [100.0]
    monkeypatch.setattr(rfid, "monotonic", lambda: clock[0])
    reports = iter([scanner_status(), scanner_status(present=False)])
    calls = []
    payload = b'{"present":true,"uid":"aa01","tag_data_valid":true}'

    def status(request):
        calls.append(request)
        assert str(request.url) == "http://reader.local/api/status"
        assert request.method == "GET"
        if len(calls) == 2:
            broker.send(reader.tag_topic, payload)
        return httpx.Response(200, json=next(reports))

    reader = MqttTagReader(
        RfidSettings(device_id="aabbcc", broker_host="broker.local", scanner_host="reader.local"),
        mqtt=mqtt, http_transport=httpx.MockTransport(status),
    )
    try:
        broker = reader.client
        broker.connected()
        broker.suback(False, False)
        broker.send(reader.tag_topic, payload)
        first = reader.read()
        assert first.state == "present" and not calls

        clock[0] += rfid.MQTT_TAG_MAX_AGE
        assert reader.read().reading_id == first.reading_id
        assert len(calls) == 1

        clock[0] += rfid.HTTP_POLL_INTERVAL
        # The MQTT removal was lost, but explicitly selecting the spool still
        # verifies physical presence to avoid accepting the old observation.
        assert reader.read(refresh=True).state == "absent"
        assert len(calls) == 2
        assert reader.snapshot().reading_id is None
    finally:
        reader.close()


def test_mqtt_offline_notification_wins_over_http_verification(mqtt):
    def status(_request):
        reader.client.send(reader.availability_topic, b"offline")
        return httpx.Response(200, json=scanner_status())

    reader = MqttTagReader(
        RfidSettings(device_id="aabbcc", broker_host="broker.local", scanner_host="reader.local"),
        mqtt=mqtt, http_transport=httpx.MockTransport(status),
    )
    try:
        broker = reader.client
        broker.connected()
        broker.suback(False, False)
        broker.send(reader.tag_topic, b'{"present":true,"uid":"aa01","tag_data_valid":true}')
        assert reader.read(refresh=True).state == "unavailable"
        assert reader.snapshot().reading_id is None
    finally:
        reader.close()


@pytest.mark.parametrize(
    ("lookup_seconds", "tag_remains", "http_checks"),
    [(1.0, True, 1), (5.0, True, 2), (5.0, False, 2)],
)
def test_mqtt_selection_rechecks_presence_after_a_slow_spool_lookup(
    tmp_path, monkeypatch, mqtt, lookup_seconds, tag_remains, http_checks
):
    clock = [100.0]
    monkeypatch.setattr(rfid, "monotonic", lambda: clock[0])
    checks = []
    present = True
    linked = spool(7, tags=[{"uid": "aa01"}])

    def scanner(_request):
        checks.append(present)
        return httpx.Response(200, json=scanner_status(present=present))

    def spoolman(request):
        nonlocal present
        if request.url.path == "/api/v1/spool":
            clock[0] += lookup_seconds
            # The scanner can lose the tag while Spoolman responds, without
            # Chroma receiving the MQTT removal notification.
            present = tag_remains
            return spool_list(linked)
        assert request.url.path == "/api/v1/spool/7"
        return httpx.Response(200, json=linked)

    service, http = access(
        tmp_path,
        spoolman=spoolman,
        reader_factory=lambda settings: MqttTagReader(
            settings, mqtt=mqtt, http_transport=httpx.MockTransport(scanner)
        ),
    )
    with http:
        settings = {
            "device_id": "aabbcc",
            "broker_host": "broker.local",
            "scanner_host": "reader.local",
        }
        assert http.post("/api/rfid/settings", json=settings).status_code == 200
        assert http.get("/api/rfid/identity?resolve=false").json()["state"] == "waiting"
        reader = service.reader
        broker = reader.client
        broker.connected()
        broker.suback(False, False)
        broker.send(reader.tag_topic, b'{"present":true,"uid":"aa01","tag_data_valid":true}')
        reading_id = reader.snapshot().reading_id

        result = http.get("/api/rfid/identity?refresh=true").json()
        assert len(checks) == http_checks
        if tag_remains:
            assert result["state"] == "present"
            assert result["reading_id"] == reading_id
            assert result["spool"]["spool_id"] == 7
        else:
            assert result["state"] == "absent"
            assert result["reading_id"] is None and result["spool"] is None
    service.close()
    service.inventory.close()


@pytest.mark.parametrize("failures", [(False, True), (True, False), (False,)])
def test_mqtt_requires_both_subscription_grants_after_each_connect(failures, mqtt):
    reader = MqttTagReader(
        RfidSettings(device_id="aabbcc", broker_host="broker.local"), mqtt=mqtt
    )
    broker = reader.client
    payload = b'{"present":true,"uid":"aa01","tag_data_valid":true}'
    try:
        broker.connected()
        broker.suback(False, False, mid=2)
        broker.send(reader.tag_topic, payload)
        assert reader.read().state == "waiting"
        broker.suback(*failures)
        broker.send(reader.availability_topic, b"online")
        broker.send(reader.tag_topic, payload)
        assert reader.read().state == "unavailable" and reader.read().tag is None

        broker.on_disconnect(broker, None, None, None, None)
        broker.connected()
        broker.suback(False, False)
        broker.send(reader.tag_topic, payload)
        assert reader.read().state == "present"

        broker.on_disconnect(broker, None, None, None, None)
        broker.send(reader.tag_topic, payload)
        assert reader.read().state == "unavailable" and reader.read().tag is None
    finally:
        reader.close()


def test_settings_store_masks_password_and_does_not_copy_it_to_a_new_broker(tmp_path):
    settings = {
        "device_id": "aabbcc",
        "broker_host": "broker.local",
        "broker_username": "example",
        "broker_password": "fixture-password",
    }
    rfid_access, http = access(tmp_path)
    with http:
        response = http.post("/api/rfid/settings", json=settings)
        assert response.status_code == 200
        assert "fixture-password" not in response.text
        assert "fixture-password" not in http.get("/api/rfid/settings").text
        assert stat.S_IMODE(rfid_access.store.path.stat().st_mode) == 0o600
        assert rfid_access.store.load().broker_password == "fixture-password"
        del settings["broker_password"]
        assert http.post("/api/rfid/settings", json=settings).json()[
            "password_configured"
        ]
        settings["broker_host"] = "other.local"
        assert not http.post("/api/rfid/settings", json=settings).json()[
            "password_configured"
        ]
        settings.update(device_id="invalid", broker_password="fixture-password")
        response = http.post("/api/rfid/settings", json=settings)
        assert response.status_code == 400 and "fixture-password" not in response.text


def test_public_mode_does_not_read_settings_or_create_reader(tmp_path, monkeypatch):
    def fail(*_args, **_kwargs):
        pytest.fail("Public mode must not read RFID settings or connect to the scanner")

    monkeypatch.setattr("spoolsense_chroma.rfid_api.RfidSettingsStore.load", fail)
    _rfid_access, http = access(tmp_path, public=True, reader_factory=fail)
    with http:
        assert http.get("/api/rfid/identity").status_code == 403
        assert http.get("/api/rfid/settings").status_code == 403
        assert http.post("/api/rfid/settings", content=b"not JSON").status_code == 403


def test_port_and_ipv6_settings_round_trip():
    settings = RfidSettings(
        device_id="aabbcc",
        scanner_host="[2001:db8::1]:8080",
        broker_host="[2001:db8::2]",
    )
    assert settings.scanner_host == "[2001:db8::1]:8080"
    assert settings.broker_host == "2001:db8::2"
    assert RfidSettings.model_validate_json(settings.model_dump_json()) == settings
