"""Private printer connections and explicit read-only inventory sync."""

from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .inventory import InventorySpoolArchived
from .inventory_api import InventoryAccess, SpoolmanNamespaceMismatch
from .printer_inventory import (
    PrinterSnapshot,
    home_assistant_snapshot,
    printer_summary,
)
from .printer_middleware import middleware_snapshot, observation_is_fresh
from .printer_settings import (
    MAX_SETTINGS_BYTES,
    PrinterConnection,
    PrinterSettings,
    PrinterSettingsError,
    PrinterSettingsInput,
    PrinterSettingsStore,
)


class InlineAssignmentChanged(HTTPException):
    def __init__(self, detail: str):
        super().__init__(409, detail)


def _removed_mapping() -> InlineAssignmentChanged:
    return InlineAssignmentChanged(
        "The mapped printer connection was removed or replaced. Update the inline device mapping."
    )


class PrinterAccess:
    def __init__(
        self,
        db_path: Path,
        *,
        public: bool = False,
        inventory: InventoryAccess,
        transport: httpx.BaseTransport | None = None,
    ):
        self.public = public
        self.inventory = inventory
        self.transport = transport
        self.lock = RLock()
        self.store = PrinterSettingsStore(db_path)
        self.settings = PrinterSettings()
        self.configuration_error = ""
        if not public:
            try:
                self.settings = self.store.load()
            except PrinterSettingsError as exc:
                self.configuration_error = str(exc)

    def private(self) -> None:
        if self.public:
            raise HTTPException(403, "Printer connections are disabled on public sites")

    def settings_snapshot(self) -> dict:
        self.private()
        with self.lock:
            return {
                "connections": [
                    entry.safe_summary() for entry in self.settings.connections
                ],
                "message": self.configuration_error,
            }

    def save_settings(self, body: PrinterSettingsInput) -> dict:
        self.private()
        with self.lock:
            try:
                settings = self.settings.draft(body)
            except PrinterSettingsError as exc:
                raise HTTPException(400, str(exc)) from None
            except ValidationError:
                raise HTTPException(
                    400,
                    "Check for duplicate printer connections or tray sensor mappings.",
                ) from None
            try:
                self.store.save(settings)
            except PrinterSettingsError as exc:
                raise HTTPException(503, str(exc)) from None
            self.settings = settings
            self.configuration_error = ""
            return {**self.settings_snapshot(), "message": "Printer settings saved."}

    def printers(self) -> dict:
        self.private()
        with self.lock:
            printers = []
            for connection in self.settings.connections:
                printer = printer_summary(connection)
                if connection.provider == "middleware":
                    printer.update(
                        status="configured",
                        message="Sync filaments to read middleware assignments.",
                    )
                elif not connection.token:
                    printer.update(
                        status="unavailable",
                        message="Save a Home Assistant access token before syncing.",
                    )
                else:
                    printer.update(
                        status="configured",
                        message="Sync filaments to read the configured trays.",
                    )
                printers.append(printer)
            return {"printers": printers, "message": self.configuration_error}

    def snapshot(self, connection_id: str) -> PrinterSnapshot:
        """Fetch a new snapshot for a configured connection."""
        return self._snapshot(self._connection(connection_id), include_palette=True)

    def _connection(self, connection_id: str) -> PrinterConnection:
        self.private()
        with self.lock:
            if self.configuration_error:
                raise HTTPException(503, self.configuration_error)
            connection = next(
                (
                    item
                    for item in self.settings.connections
                    if item.id == connection_id
                ),
                None,
            )
        if connection is None:
            raise HTTPException(404, "Printer connection was not found")
        return connection

    def _snapshot(
        self, connection: PrinterConnection, *, include_palette: bool
    ) -> PrinterSnapshot:
        if connection.provider == "middleware":
            result = middleware_snapshot(
                connection,
                self.inventory,
                include_palette=include_palette,
                transport=self.transport,
            )
        else:
            result = home_assistant_snapshot(connection, transport=self.transport)
        with self.lock:
            if connection not in self.settings.connections:
                if not include_palette and all(
                    item.id != connection.id for item in self.settings.connections
                ):
                    raise _removed_mapping()
                raise HTTPException(
                    409, "Printer connection changed during sync. Sync again."
                )
        return result

    def verified_spool(self, connection_id: str, slot_id: str) -> dict:
        """Resolve a fresh, explicitly verified slot for a capture workflow."""
        try:
            connection = self._connection(connection_id)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise _removed_mapping() from None
            raise
        snapshot = self._snapshot(connection, include_palette=False)
        if snapshot.status in ("blocked", "unavailable"):
            raise HTTPException(409, snapshot.message)
        if connection.provider == "middleware" and not observation_is_fresh(
            snapshot.observed_at, datetime.now(UTC)
        ):
            raise HTTPException(409, "Printer snapshot is stale. Sync again.")
        slot = next((item for item in snapshot.slots if item.id == slot_id), None)
        if slot is None:
            if snapshot.status == "ready":
                raise InlineAssignmentChanged(
                    "The mapped printer slot was not reported"
                )
            raise HTTPException(409, "The mapped printer slot was not reported")
        if slot.state in ("empty", "staged", "last_known"):
            raise InlineAssignmentChanged(
                "The mapped printer slot has no verified loaded Spoolman spool"
            )
        if (
            slot.state != "loaded"
            or not slot.verified_loaded
            or slot.spool_id is None
            or slot.spool_scope_id is None
        ):
            raise HTTPException(
                409, "The mapped printer slot has no verified loaded Spoolman spool"
            )
        namespace, _, spool_id = slot.spool_scope_id.rpartition(":spool:")
        if not namespace or spool_id != str(slot.spool_id):
            raise HTTPException(
                409, "The mapped printer slot has no verified Spoolman scope"
            )
        try:
            spool = self.inventory.get_spool(
                slot.spool_id, expected_namespace=namespace
            )
        except HTTPException as exc:
            if (
                exc.status_code == 404
                or isinstance(exc, SpoolmanNamespaceMismatch)
                or isinstance(exc.__cause__, InventorySpoolArchived)
            ):
                raise InlineAssignmentChanged(exc.detail) from None
            raise
        with self.lock:
            if connection not in self.settings.connections:
                if all(item.id != connection.id for item in self.settings.connections):
                    raise _removed_mapping()
                raise HTTPException(
                    409, "Printer connection changed while resolving the assigned spool"
                )
            now = datetime.now(UTC)
            if not observation_is_fresh(snapshot.observed_at, now):
                raise HTTPException(
                    409, "Printer snapshot expired while resolving the assigned spool"
                )
            if not observation_is_fresh(slot.observed_at, now):
                raise HTTPException(
                    409,
                    "Printer slot observation expired while resolving the assigned spool",
                )
        return {
            **spool,
            "printer_name": snapshot.printer.get("name"),
            "slot_name": slot.name,
            "printer_scope_id": snapshot.printer.get("printer_scope_id"),
        }

    def router(self) -> APIRouter:
        router = APIRouter(prefix="/api/printers")

        @router.get("/settings")
        def settings(response: Response):
            response.headers["Cache-Control"] = "no-store"
            return self.settings_snapshot()

        @router.post("/settings")
        async def save_settings(request: Request, response: Response):
            self.private()
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_SETTINGS_BYTES:
                    raise HTTPException(413, "Printer settings are too large")
                raw.extend(chunk)
            try:
                body = PrinterSettingsInput.model_validate_json(raw)
            except ValidationError:
                # Avoid returning request input, including credentials, in error details.
                raise HTTPException(
                    400,
                    "Invalid printer settings. Check the service URL, token and tray sensor IDs.",
                ) from None
            response.headers["Cache-Control"] = "no-store"
            return await run_in_threadpool(self.save_settings, body)

        @router.get("")
        def printers(response: Response):
            response.headers["Cache-Control"] = "no-store"
            return self.printers()

        @router.get("/{connection_id}/snapshot")
        def snapshot(connection_id: str, response: Response):
            response.headers["Cache-Control"] = "no-store"
            return self.snapshot(connection_id)

        return router
