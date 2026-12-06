"""Private, read-only inventory lookup with local optical measurement precedence."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from .inventory import InventoryError, SpoolmanClient
from .measurements import MeasurementStore
from .storage import ColorStore


class InventoryAccess:
    def __init__(
        self, db_path: Path, *, public=False, client: SpoolmanClient | None = None
    ):
        self.db_path = db_path
        self.public = public
        self.client = None
        self.configuration_error = None
        if not public:
            try:
                self.client = (
                    client if client is not None else SpoolmanClient.from_env()
                )
            except InventoryError as exc:
                self.configuration_error = str(exc)

    def close(self):
        if self.client is not None:
            self.client.close()

    def enabled(self):
        if self.public:
            raise HTTPException(403, "Inventory access is disabled on public sites")
        if self.configuration_error:
            raise HTTPException(503, self.configuration_error)
        if self.client is None:
            raise HTTPException(503, "Spoolman is not configured")
        return self.client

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

    def get_spool(self, spool_id):
        spool = self.call(self.enabled().get_spool, spool_id)
        return self.decorate([spool])[0]

    def router(self):
        router = APIRouter(prefix="/api/inventory")

        @router.get("/status")
        def status():
            if self.public:
                raise HTTPException(403, "Inventory access is disabled on public sites")
            try:
                result = self.call(self.enabled().status)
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
                "message": "Connected to Spoolman. Inventory access is read-only."
                if result["available"]
                else "Configure CHROMA_SPOOLMAN_URL on the Chroma host, then restart. Optional proxy authentication uses CHROMA_SPOOLMAN_TOKEN.",
            }

        @router.get("/spools")
        def search(
            q: str = Query(default="", max_length=120),
            brand: str = Query(default="", max_length=120),
            material: str = Query(default="", max_length=80),
            limit: int = Query(default=25, ge=1, le=100),
            offset: int = Query(default=0, ge=0, le=100000),
        ):
            result = self.call(
                self.enabled().search,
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

        return router
