"""Host-only RFID reader settings and resolution against active inventory."""

from pathlib import Path
from threading import RLock
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .inventory_api import InventoryAccess
from .rfid import (
    HttpTagReader,
    MqttTagReader,
    Observation,
    RfidUnavailable,
    candidate_agrees_with_uid,
    find_uid_spool,
    spool_uid_links,
)
from .rfid_settings import (
    RfidSettings,
    RfidSettingsError,
    RfidSettingsInput,
    RfidSettingsStore,
)

RESOLUTION_CACHE_SECONDS = 5.0


class RfidAccess:
    def __init__(
        self,
        db_path: Path,
        inventory: InventoryAccess,
        *,
        public=False,
        reader_factory=None,
    ):
        self.inventory = inventory
        self.public = public
        self.store = RfidSettingsStore(db_path)
        self.settings = RfidSettings()
        self.settings_error = ""
        self.reader_factory = reader_factory or self.make_reader
        self.reader = None
        self.lock = RLock()
        self.resolution_cache = None
        if not public:
            try:
                self.settings = self.store.load()
            except RfidSettingsError as exc:
                self.settings_error = str(exc)

    @staticmethod
    def make_reader(settings):
        return (
            MqttTagReader(settings)
            if settings.transport == "mqtt"
            else HttpTagReader(settings)
        )

    def private(self) -> None:
        if self.public:
            raise HTTPException(403, "RFID reader access is disabled on public sites")

    def close(self) -> None:
        with self.lock:
            reader, self.reader = self.reader, None
        if reader is not None:
            reader.close()

    def settings_snapshot(self) -> dict:
        self.private()
        with self.inventory.lock, self.lock:
            return {
                **self.settings.safe_summary(self._configured_namespace()),
                "message": self.settings_error,
            }

    def _configured_namespace(self):
        try:
            return self.inventory.call(lambda: self.inventory.enabled().namespace)
        except HTTPException:
            return None

    def update_settings(self, body: RfidSettingsInput) -> dict:
        self.private()
        with self.inventory.lock, self.lock:
            namespace = self._configured_namespace()
            if body.trust_spoolman_ids and namespace != body.spoolman_namespace:
                raise HTTPException(
                    409,
                    "The Spoolman connection changed. Reopen reader settings and confirm again.",
                )
            try:
                candidate = self.settings.draft(body, namespace=namespace)
            except RfidSettingsError as exc:
                raise HTTPException(400, str(exc)) from None
            try:
                self.store.save(candidate)
            except RfidSettingsError as exc:
                raise HTTPException(503, str(exc)) from None
            previous = None
            if candidate != self.settings:
                previous, self.reader = self.reader, None
            self.settings = candidate
            self.settings_error = ""
            result = {
                **candidate.safe_summary(namespace),
                "message": "RFID settings saved.",
            }
        if previous is not None:
            previous.close()
        return result

    def _describe(self, client, raw):
        spool = self.inventory.call(client.describe_active_spool, raw)
        return self.inventory.decorate([spool])[0]

    def _resolve_tag(self, client, tag, *, trust_spoolman_ids):
        if trust_spoolman_ids and tag.spoolman_id is not None:
            try:
                raw = self.inventory.call(client.raw_spool, tag.spoolman_id)
                if raw.get("archived", False) is False and candidate_agrees_with_uid(
                    raw, tag.uid
                ):
                    spool = self._describe(client, raw)
                    return spool, "scanner_id", "Resolved by the scanner's Spoolman ID."
            except HTTPException as exc:
                if exc.status_code not in (404, 409):
                    raise

        spool_id, resolution = self.inventory.call(
            lambda: find_uid_spool(
                client.active_spool_snapshot(identity=spool_uid_links), tag.uid
            )
        )
        if spool_id is None:
            message = (
                "Several active Spoolman spools claim this tag. Select a spool manually."
                if resolution == "ambiguous"
                else "Unknown spool. Select a spool manually."
            )
            return None, resolution, message
        raw = self.inventory.call(client.raw_spool, spool_id)
        native, legacy = spool_uid_links(raw)
        if tag.uid in native:
            resolution = "native_uid"
        elif native or resolution != "legacy_uid" or legacy != tag.uid:
            return (
                None,
                "unknown",
                "The Spoolman tag link changed. Review the spool identity.",
            )
        spool = self._describe(client, raw)
        return spool, resolution, "Resolved by the RFID tag UID."

    def _resolve(
        self, observation: Observation, *, refresh: bool, bound_namespace: str | None
    ):
        with self.inventory.lock:
            client = self.inventory.client
            try:
                client = self.inventory.enabled()
                namespace = self.inventory.call(lambda: client.namespace)
            except HTTPException as exc:
                return (client, None), (None, "unavailable", exc.detail)
            binding = client, namespace
            key = client, observation.reading_id, bound_namespace
            cached = self.resolution_cache
            if not refresh and cached and cached[0] == key and monotonic() < cached[1]:
                return binding, cached[2]
            try:
                result = self._resolve_tag(
                    client,
                    observation.tag,
                    trust_spoolman_ids=namespace == bound_namespace,
                )
            except HTTPException as exc:
                result = None, "unavailable", exc.detail
            self.resolution_cache = key, monotonic() + RESOLUTION_CACHE_SECONDS, result
            return binding, result

    @staticmethod
    def _identity(
        transport, observation, spool=None, resolution=None, resolution_message=""
    ) -> dict:
        tag = observation.tag
        return {
            "transport": transport,
            "state": observation.state,
            "message": observation.message,
            "present": bool(tag),
            "uid": tag.uid if tag else None,
            "tag_data_valid": tag.tag_data_valid if tag else False,
            "observed_at": observation.observed_at,
            "reading_id": observation.reading_id,
            "spool": spool,
            "resolution": resolution,
            "resolution_message": resolution_message,
        }

    def identity(self, *, resolve=True, refresh=False) -> dict:
        self.private()
        with self.lock:
            transport = self.settings.transport
            if self.settings_error:
                return self._identity(
                    transport, Observation("unavailable", self.settings_error)
                )
            if transport is None:
                return self._identity(
                    None,
                    Observation(
                        "unconfigured", "Set up an RFID reader to identify spools."
                    ),
                )
            if self.reader is None:
                try:
                    self.reader = self.reader_factory(self.settings)
                except RfidUnavailable as exc:
                    return self._identity(
                        transport, Observation("unavailable", str(exc))
                    )
            reader = self.reader
            bound_namespace = self.settings.spoolman_namespace
        observation = reader.read(refresh=refresh)
        spool, resolution, message = None, None, ""
        binding = None
        if resolve and observation.tag is not None:
            binding, (spool, resolution, message) = self._resolve(
                observation, refresh=refresh, bound_namespace=bound_namespace
            )
            # A tag can be removed or the reader can disconnect during the lookup.
            if refresh and isinstance(reader, MqttTagReader):
                current = reader.recheck_presence(observation)
            else:
                current = reader.snapshot()
                if current.state == "stale" and transport == "http":
                    current = reader.read()
            if current.reading_id != observation.reading_id:
                spool, resolution, message = (
                    None,
                    None,
                    "The tag changed. Review the current reading.",
                )
            observation = current
        with self.inventory.lock, self.lock:
            if reader is not self.reader:
                return self._identity(
                    self.settings.transport,
                    Observation("waiting", "The scanner connection changed."),
                )
            if binding is not None and binding != (
                self.inventory.client,
                self._configured_namespace(),
            ):
                return self._identity(
                    transport,
                    Observation(
                        "waiting",
                        "The Spoolman connection changed. Review the spool identity.",
                    ),
                )
            return self._identity(transport, observation, spool, resolution, message)

    def router(self):
        router = APIRouter(prefix="/api/rfid")

        @router.get("/settings")
        def settings():
            return self.settings_snapshot()

        @router.post("/settings")
        async def save_settings(request: Request):
            self.private()
            try:
                body = RfidSettingsInput.model_validate(await request.json())
            except (ValueError, RecursionError):
                raise HTTPException(
                    400,
                    "Invalid RFID reader settings. Check the device ID, hosts and broker credentials.",
                ) from None
            return await run_in_threadpool(self.update_settings, body)

        @router.get("/identity")
        def identity(resolve: bool = True, refresh: bool = False):
            return self.identity(resolve=resolve, refresh=refresh)

        return router
