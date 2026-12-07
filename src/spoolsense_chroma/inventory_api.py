"""Private inventory lookup and explicitly approved spool measurement saves."""

from pathlib import Path
from threading import RLock
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .inventory import InventoryError, SpoolmanClient, inventory_field_mapping
from .inventory_settings import (
    ConnectionSettings,
    InventorySettingsStore,
    SettingsInput,
)
from .measurement_sync import MeasurementSync, SaveInput
from .measurements import MeasurementStore
from .storage import ColorStore


class SpoolmanNamespaceMismatch(HTTPException):
    def __init__(self):
        super().__init__(409, "The spool belongs to a different Spoolman connection.")


class InventoryAccess:
    def __init__(
        self,
        db_path: Path,
        *,
        public=False,
        client: SpoolmanClient | None = None,
        client_factory=None,
    ):
        self.db_path = db_path
        self.public = public
        self.client = None
        self.configuration_error = None
        self.lock = RLock()
        self.store = InventorySettingsStore(db_path)
        self.measurement_sync = MeasurementSync(db_path)
        self.settings = ConnectionSettings()
        self.source = "default"
        self.client_factory = client_factory or SpoolmanClient
        if not public:
            try:
                self.settings, self.source = self.store.load()
                self.client = (
                    client if client is not None else self.make_client(self.settings)
                )
            except InventoryError as exc:
                self.configuration_error = str(exc)

    def make_client(self, settings):
        return self.client_factory(
            settings.url, token=settings.token, fields=inventory_field_mapping()
        )

    def close(self):
        with self.lock:
            if self.client is not None:
                self.client.close()

    def private(self):
        if self.public:
            raise HTTPException(403, "Inventory access is disabled on public sites")

    def enabled(self):
        self.private()
        if self.configuration_error:
            raise HTTPException(503, self.configuration_error)
        if self.client is None:
            raise HTTPException(503, "Spoolman is not configured")
        return self.client

    def invoke(self, name, *args, **kwargs):
        with self.lock:
            return self.call(getattr(self.enabled(), name), *args, **kwargs)

    def settings_snapshot(self):
        self.private()
        with self.lock:
            return {
                "url": self.settings.url if not self.configuration_error else "",
                "auth_configured": bool(self.settings.token)
                if not self.configuration_error
                else False,
                "source": self.source,
                "message": self.configuration_error or "",
            }

    def update_settings(self, body, *, save):
        self.private()
        with self.lock:
            settings = self.call(self.settings.draft, body)
            candidate = self.call(self.make_client, settings)
            try:
                if not save:
                    try:
                        result = self.call(candidate.status)
                    except HTTPException as exc:
                        return {
                            "configured": candidate.configured,
                            "available": False,
                            "auth_configured": candidate.auth_configured,
                            "message": exc.detail,
                        }
                    return {
                        **result,
                        "message": "Connected to Spoolman. These settings have not been saved."
                        if result["available"]
                        else "Enter the URL of your Spoolman server.",
                    }
                self.call(self.store.save, settings)
                previous = self.client
                self.client = candidate
                candidate = None
                self.settings = settings
                self.source = "saved"
                self.configuration_error = None
                if previous is not None:
                    previous.close()
                return {
                    **self.settings_snapshot(),
                    "message": "Spoolman settings saved. Changes are active now."
                    if settings.url
                    else "Spoolman disconnected. Settings saved.",
                }
            finally:
                if candidate is not None:
                    candidate.close()

    @staticmethod
    def call(method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except InventoryError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, "Invalid inventory request") from exc

    def _decorate(self, spool, ledger=None):
        record = (
            ledger.resolve(
                spool_id=spool["spool_scope_id"], filament_id=spool["filament_scope_id"]
            )
            if ledger
            else None
        )
        if record:
            values = record.palette_values()
            source = (
                "Local spool measurement"
                if record.scope == "spool"
                else "Local shared filament measurement"
            )
        else:
            color = spool["measured_hex"] or spool["catalog_hex"]
            values = (
                {
                    "hex": color,
                    "lab": None,
                    "lab_provenance": None,
                    "td_mm": spool["td_mm"],
                }
                if color
                else None
            )
            source = (
                "Spoolman optical field"
                if spool["measured_hex"]
                else "Spoolman catalogue color"
            )
            if color is None:
                source = "No usable color"
        return {
            **spool,
            "palette_values": values,
            "color_source": source,
            "local_measurement_id": str(record.id) if record else None,
        }

    def decorate(self, spools):
        if not self.db_path.exists():
            return [self._decorate(spool) for spool in spools]
        with ColorStore(self.db_path) as store:
            ledger = MeasurementStore(store.connection)
            return [self._decorate(spool, ledger) for spool in spools]

    def get_spool(self, spool_id, *, expected_namespace=None):
        with self.lock:
            client = self.enabled()
            if (
                expected_namespace is not None
                and self.call(lambda: client.namespace) != expected_namespace
            ):
                raise SpoolmanNamespaceMismatch()
            spool = self.call(client.get_spool, spool_id)
            return self.decorate([spool])[0]

    def router(self):
        router = APIRouter(prefix="/api/inventory")

        @router.get("/settings")
        def settings():
            return self.settings_snapshot()

        async def settings_body(request):
            self.private()
            try:
                return SettingsInput.model_validate(await request.json())
            except (ValueError, ValidationError, RecursionError):
                # Never echo credentials or validation inputs to the response.
                raise HTTPException(
                    400,
                    "Invalid connection settings. Supply a URL and an optional token.",
                ) from None

        @router.post("/settings/test")
        async def test_settings(request: Request):
            body = await settings_body(request)
            return await run_in_threadpool(self.update_settings, body, save=False)

        @router.post("/settings")
        async def save_settings(request: Request):
            body = await settings_body(request)
            return await run_in_threadpool(self.update_settings, body, save=True)

        @router.get("/status")
        def status():
            if self.public:
                raise HTTPException(403, "Inventory access is disabled on public sites")
            with self.lock:
                try:
                    result = self.invoke("status")
                except HTTPException as exc:
                    return {
                        "configured": self.client.configured if self.client else True,
                        "available": False,
                        "auth_configured": self.client.auth_configured
                        if self.client
                        else False,
                        "message": exc.detail,
                    }
                return {
                    **result,
                    "message": "Connected to Spoolman."
                    if result["available"]
                    else "Open Spoolman settings, enter your server URL and save.",
                }

        @router.get("/spools")
        def search(
            q: str = Query(default="", max_length=120),
            brand: str = Query(default="", max_length=120),
            material: str = Query(default="", max_length=80),
            limit: int = Query(default=25, ge=1, le=100),
            offset: int = Query(default=0, ge=0, le=100000),
        ):
            result = self.invoke(
                "search",
                q=q,
                brand=brand,
                material=material,
                limit=limit,
                offset=offset,
            )
            return {**result, "spools": self.decorate(result["spools"])}

        @router.get("/spools/{spool_id}")
        def detail(spool_id: int):
            if spool_id < 1:
                raise HTTPException(422, "Spool ID must be positive")
            return self.get_spool(spool_id)

        @router.get("/measurements")
        def recent_measurements(
            limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)
        ):
            self.private()
            return self.call(self.measurement_sync.recent, limit, offset)

        @router.get("/measurements/{measurement_id}/status")
        def measurement_status(measurement_id: UUID):
            self.private()
            return self.call(self.measurement_sync.status, measurement_id)

        @router.post("/measurements/{measurement_id}/prepare")
        def prepare_measurement(measurement_id: UUID):
            with self.lock:
                return self.call(
                    self.measurement_sync.run, self.enabled(), measurement_id
                )

        @router.post("/measurements/{measurement_id}/save")
        def save_measurement(measurement_id: UUID, body: SaveInput):
            with self.lock:
                return self.call(
                    self.measurement_sync.run, self.enabled(), measurement_id, body
                )

        return router
