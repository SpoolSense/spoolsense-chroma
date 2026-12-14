import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.inventory import InventoryUnavailable, SpoolmanClient
from spoolsense_chroma.measurements import (
    Measurement,
    MeasurementBundle,
    MeasurementStore,
)
from spoolsense_chroma.storage import ColorStore


class Remote:
    def __init__(self, version="0.21.0"):
        self.version = version
        self.last_patch = None
        self.before_patch = None
        self.extras = {"nfc_id": '"00-AA"', "unrelated": '  "verbatim" '}
        self.fields = {}
        self.requests = []
        self.timeout_after_apply = False
        self.fail_field = None
        self.spool_error = None
        self.reject_patch = None
        self.after_patch = None
        self.archived = False
        self.filament_id = 3
        self.client = SpoolmanClient(
            "https://inventory.example.invalid",
            transport=httpx.MockTransport(self.respond),
        )

    def respond(self, req):
        path = req.url.path
        self.requests.append((req.method, path))
        if path == "/api/v1/info":
            return httpx.Response(200, json={"version": self.version})
        if path == "/api/v1/field/spool" and req.method == "GET":
            return httpx.Response(200, json=list(self.fields.values()))
        if req.method == "POST" and path.startswith("/api/v1/field/spool/chroma_"):
            key = path.rsplit("/", 1)[1]
            if key == self.fail_field:
                return httpx.Response(500)
            self.fields[key] = dict(
                json.loads(req.content), key=key, entity_type="spool"
            )
            return httpx.Response(200, json=list(self.fields.values()))
        if path == "/api/v1/spool/17":
            if self.spool_error:
                return httpx.Response(self.spool_error)
            if req.method == "PATCH":
                if self.reject_patch:
                    return httpx.Response(self.reject_patch)
                body = json.loads(req.content)
                assert set(body) == {"extra"}
                self.last_patch = body["extra"]
                if self.before_patch:
                    self.before_patch()
                version = tuple(map(int, self.version.split(".")))
                if version < (0, 26, 0) and any(v is None for v in body["extra"].values()):
                    return httpx.Response(422)
                if version < (0, 22, 0):
                    self.extras = dict(body["extra"])
                else:
                    self.extras.update(body["extra"])
                    self.extras = {k: v for k, v in self.extras.items() if v is not None}
                if self.after_patch:
                    self.after_patch()
                if self.timeout_after_apply:
                    self.timeout_after_apply = False
                    raise httpx.ReadTimeout("response lost", request=req)
            else:
                assert req.method == "GET"
            return httpx.Response(
                200,
                json={
                    "id": 17,
                    "filament": {"id": self.filament_id},
                    "archived": self.archived,
                    "extra": self.extras,
                },
            )
        raise AssertionError(req)

    @property
    def patches(self):
        return self.requests.count(("PATCH", "/api/v1/spool/17"))


def approve(path, remote, **changes):
    record = Measurement.model_validate(
        {
            "scope": "spool",
            "scope_id": f"{remote.client.namespace}:spool:17",
            "source": "biqu-td1s",
            "external_spool_id": "17",
            "external_filament_id": "3",
            "hex": "#123456",
            "td_mm": 1.25,
            "stability": "stable",
            "sample_type": "raw_filament",
            "lab": [20.0, 1.0, 2.0],
            "lab_provenance": "measured",
            "sample_count": 3,
            "measured_at": datetime.now(UTC),
            **changes,
        }
    )
    with ColorStore(path) as store:
        MeasurementStore(store.connection).import_bundle(
            MeasurementBundle(schema_version=1, measurements=[record])
        )
    return record


def api(path, remote, public=False):
    return TestClient(
        create_app(path, inventory_client=remote.client, public=public),
        base_url="http://localhost",
    )


def route(record):
    return f"/api/inventory/measurements/{record.id}"


def prepare(client, record):
    response = client.post(route(record) + "/prepare")
    assert response.status_code == 200, response.text
    return response.json()


def save(client, record, token, consent=True):
    return client.post(
        route(record) + "/save", json={"token": token, "create_missing_fields": consent}
    )


def test_creation_consent_merge_and_repeat(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        preview = prepare(client, record)
        assert len(preview["missing_fields"]) == 8
        assert "nfc_id" not in str(preview)
        assert remote.requests == [
            ("GET", "/api/v1/spool/17"),
            ("GET", "/api/v1/field/spool"),
        ]
        assert save(client, record, preview["token"], False).status_code == 409
        assert not remote.fields and not remote.patches
        token = prepare(client, record)["token"]
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: save(client, record, token), range(2)))
        assert all(
            r.status_code == 200 and r.json()["status"] == "saved" for r in responses
        )
        assert remote.patches == 1
        assert remote.extras["nfc_id"] == '"00-AA"'
        assert remote.extras["unrelated"] == '  "verbatim" '
        assert json.loads(remote.extras["chroma_td_mm"]) == 1.25
        assert json.loads(json.loads(remote.extras["chroma_lab"])) == [20, 1, 2]
        assert json.loads(remote.extras["chroma_lab_provenance"]) == "measured"
        assert json.loads(remote.extras["chroma_measurement_id"]) == str(record.id)
        # Previously known optional values must not leak into the new reading.
        second = approve(path, remote, td_mm=None, lab=None, lab_provenance=None)
        preview = prepare(client, second)
        assert preview["current_values"]["chroma_hex"] == "#123456"
        assert save(client, second, preview["token"], False).status_code == 200
        assert (
            not {"chroma_td_mm", "chroma_lab", "chroma_lab_provenance"}
            & remote.extras.keys()
        )
        assert save(client, record, token).status_code == 409
        assert remote.patches == 2
        page = client.get("/api/inventory/measurements?limit=1").json()
        assert page["has_more"] and page["measurements"][0]["measurement_id"] == str(
            second.id
        )
    with api(path, Remote()) as client:
        assert client.get(route(record) + "/status").json()["status"] == "saved"


def test_changed_extras_require_new_review_and_timeout_is_reconciled(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        token = prepare(client, record)["token"]
        remote.extras["nfc_id"] = '"updated"'
        assert save(client, record, token).status_code == 409
        assert not remote.patches and not remote.fields
        remote.timeout_after_apply = True
        new_token = prepare(client, record)["token"]
        assert save(client, record, new_token).status_code == 502
        assert client.get(route(record) + "/status").json()["status"] == "uncertain"
        assert remote.patches == 1 and remote.extras["nfc_id"] == '"updated"'
        assert save(client, record, new_token).json()["status"] == "saved"
        assert remote.patches == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"scope_id": "spoolman:0123456789abcdef:spool:17"},
        {"scope_id": "simulated:spoolman:0123456789abcdef:spool:17"},
        {"source": "simulated-td1s"},
        {"raw_data": {"simulated": True}},
        {"external_spool_id": "18"},
        {"scope": "filament"},
        {"stability": "unstable"},
    ],
)
def test_ineligible_identity_never_contacts_remote(tmp_path, changes):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote, **changes)
    with api(path, remote) as client:
        assert client.post(route(record) + "/prepare").status_code == 409
        assert remote.requests == []


@pytest.mark.parametrize("error,expected", [(404, 404), (503, 502)])
def test_remote_failures_preserve_ledger(tmp_path, error, expected):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    remote.spool_error = error
    with api(path, remote) as client:
        assert client.post(route(record) + "/prepare").status_code == expected
        assert client.get(route(record) + "/status").json()["status"] == "failed"
    with ColorStore(path) as store:
        assert MeasurementStore(store.connection).export_bundle().measurements == [
            record
        ]


def test_field_conflict_and_partial_creation(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        wrong = {
            "key": "chroma_td_mm",
            "entity_type": "spool",
            "field_type": "float",
            "unit": "in",
        }
        remote.fields["chroma_td_mm"] = wrong
        conflict = client.post(route(record) + "/prepare")
        assert conflict.status_code == 409 and "chroma_td_mm" in conflict.text
        assert remote.fields == {"chroma_td_mm": wrong}
        remote.fields.clear()
        remote.fail_field = "chroma_td_mm"
        response = save(client, record, prepare(client, record)["token"])
        assert response.status_code == 502 and "chroma_hex" in response.text
        assert set(remote.fields) == {"chroma_hex", "chroma_measurement_id"}
        assert remote.patches == 0
        remote.fail_field = None
        updated = prepare(client, record)
        assert "chroma_hex" not in [f["key"] for f in updated["missing_fields"]]
        assert save(client, record, updated["token"]).status_code == 200


def test_conflicting_readback_and_archived_or_reassigned_spool(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        remote.archived = True
        assert client.post(route(record) + "/prepare").status_code == 409
        remote.archived = False
        remote.filament_id = 4
        assert client.post(route(record) + "/prepare").status_code == 409
        remote.filament_id = 3
        remote.after_patch = lambda: remote.extras.update(chroma_hex='"#DEADBE"')
        assert save(client, record, prepare(client, record)["token"]).status_code == 409
        assert client.get(route(record) + "/status").json()["status"] == "uncertain"
        assert client.post(route(record) + "/prepare").status_code == 409
        assert remote.patches == 1


@pytest.mark.parametrize(
    "rejection,api_status", [(422, 502), (403, 502), (412, 409), (404, 404)]
)
def test_explicit_patch_rejection_is_failed_and_can_be_retried(
    tmp_path, rejection, api_status
):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        remote.reject_patch = rejection
        response = save(client, record, prepare(client, record)["token"])
        assert response.status_code == api_status
        status = client.get(route(record) + "/status").json()
        assert status["status"] == "failed" and f"HTTP {rejection}" in status["message"]
        assert "chroma_measurement_id" not in remote.extras
        remote.reject_patch = None
        assert (
            save(client, record, prepare(client, record)["token"], False).json()[
                "status"
            ]
            == "saved"
        )


def test_readback_404_does_not_prove_patch_was_rejected(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        remote.after_patch = lambda: setattr(remote, "spool_error", 404)
        assert save(client, record, prepare(client, record)["token"]).status_code == 404
        assert client.get(route(record) + "/status").json()["status"] == "uncertain"
        remote.spool_error = None
        assert prepare(client, record)["already_saved"]
        assert remote.patches == 1


def test_public_routes_block_and_missing_id_is_local(tmp_path):
    remote = Remote()
    path = tmp_path / "db"
    base = f"/api/inventory/measurements/{uuid4()}"
    with api(path, remote, public=True) as client:
        assert client.get("/api/inventory/measurements").status_code == 403
        assert client.get(base + "/status").status_code == 403
        assert client.post(base + "/prepare").status_code == 403
        assert client.post(base + "/save", json={"token": "0" * 64}).status_code == 403
        assert not path.exists() and not remote.requests
    with api(path, remote) as client:
        assert client.post(base + "/prepare").status_code == 404
        assert not path.exists() and not remote.requests


def test_active_spool_paging_checks_completeness_and_archived_state():
    calls = []

    def pages(req):
        offset = int(req.url.params["offset"])
        calls.append(offset)
        assert req.method == "GET" and req.url.params["allow_archived"] == "false"
        rows = [
            {"id": i, "archived": i == 2}
            for i in range(offset + 1, min(offset + 101, 103))
        ]
        return httpx.Response(200, json=rows, headers={"x-total-count": "102"})

    client = SpoolmanClient(
        "https://inventory.example.invalid", transport=httpx.MockTransport(pages)
    )
    assert [r["id"] for page in client.active_spool_pages() for r in page] == [
        1,
        *range(3, 103),
    ]
    assert calls == [0, 100]
    client.close()
    incomplete = SpoolmanClient(
        "https://inventory.example.invalid",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=[], headers={"x-total-count": "40"})
        ),
    )
    with pytest.raises(InventoryUnavailable):
        list(incomplete.active_spool_pages())
    incomplete.close()


@pytest.mark.parametrize("version", ["0.22.0", "0.25.0", "0.26.0", "0.27.0"])
def test_modern_patch_preserves_concurrent_unrelated_changes(tmp_path, version):
    remote = Remote(version)
    path = tmp_path / "db"
    record = approve(path, remote)
    remote.before_patch = lambda: remote.extras.update(nfc_id='"new-tag"')
    with api(path, remote) as client:
        preview = prepare(client, record)
        saved = save(client, record, preview["token"])
        assert saved.status_code == 200, saved.text
        assert remote.extras["nfc_id"] == '"new-tag"'
        assert all(key.startswith("chroma_") for key in remote.last_patch)
        second = approve(path, remote, td_mm=None, lab=None, lab_provenance=None)
        preview = prepare(client, second)
        saved = save(client, second, preview["token"])
        if version in {"0.22.0", "0.25.0"}:
            assert saved.status_code == 409
            assert "Upgrade Spoolman" in saved.json()["detail"]
            assert remote.patches == 1
        else:
            assert saved.status_code == 200, saved.text
            assert "chroma_td_mm" not in remote.extras
            assert remote.last_patch["chroma_td_mm"] is None


def test_unknown_server_version_never_writes(tmp_path):
    remote = Remote("unknown")
    path = tmp_path / "db"
    record = approve(path, remote)
    with api(path, remote) as client:
        preview = prepare(client, record)
        assert save(client, record, preview["token"]).status_code == 502
        assert not remote.fields and not remote.patches
