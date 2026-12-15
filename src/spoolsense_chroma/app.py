"""HTTP application for model previews and experimental recipe planning."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError, field_validator, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .advisor import AdvisorInput, advise
from .colors import Lab
from .limits import MAX_FILAMENTS, MAX_MODEL_BYTES
from .planner import FilamentInput, SolveInput, _solve
from .print_calibration import (
    PrintCalibrationBuildInput,
    PrintCalibrationProfile,
    evaluate_profile,
    profile_from_key,
)
from .reader import read_3mf
from .reference import REFERENCE_FILENAME, annotate_reference, reference_3mf
from .response_profile import PrintedResponseProfile
from .storage import ColorStore, FilamentColor
from .sync import (
    CATALOGUES,
    DEFAULT_SOURCE,
    catalogue_path,
    get_sync_status,
    sync_catalogue,
)

MAX_UPLOAD = MAX_MODEL_BYTES
MAX_SETTINGS = 256 * 1024
STATIC = Path(__file__).parent / "static"


def preview_model(data: bytes, plate: int | None = None) -> dict:
    from .plates import plate_options
    plates = plate_options(data)
    if len(plates) > 1 and plate is None:
        return {"needs_plate_selection": True, "plates": plates}
    scene = annotate_reference(data, read_3mf(data) if plate is None else read_3mf(data, plate=plate))
    scene["selected_plate"] = plate
    scene["plates"] = plates
    return scene


def _concurrency_setting(name: str, default: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer between 1 and {maximum}") from exc
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


class ConvertInput(SolveInput):
    plate: int | None = Field(default=None, ge=1, le=4096)
    slicer: Literal["bambu", "orca"] = "bambu"

    @model_validator(mode="after")
    def calibration_slicer(self):
        if self.print_context is not None and self.slicer != self.print_context.slicer:
            raise ValueError("Export slicer differs from the active print context")
        return self


class RecipePreviewInput(SolveInput):
    targets: list[str] = Field(min_length=1, max_length=1)


class SwatchInput(ConvertInput):
    targets: list[str] = Field(min_length=1, max_length=36)

    @field_validator("targets")
    @classmethod
    def distinct_targets(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Choose distinct target colors")
        return values


class CouponInput(SwatchInput):
    targets: list[str] = Field(min_length=1, max_length=1)


class ColorSamplesInput(SwatchInput):
    targets: list[str] = Field(min_length=1, max_length=256)


def _calibration_report(profile: PrintCalibrationProfile) -> dict:
    return {
        "profile": profile.model_dump(mode="json"),
        "evaluation": evaluate_profile(profile),
    }


def create_app(
    db_path: str | Path | None = None,
    *,
    public: bool | None = None,
    scanner_service=None,
    inventory_client=None,
) -> FastAPI:
    """Public mode keeps catalogue edits in the browser rather than shared storage."""
    public = os.environ.get("CHROMA_PUBLIC", "0") == "1" if public is None else public
    db_path = Path(db_path or os.environ.get("CHROMA_DB", "data/colors.sqlite3"))
    sync_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="catalogue")
    sync_lock = Lock()
    sync_futures = {}
    from .hardware_settings import hardware_settings_router
    from .inventory_api import InventoryAccess
    from .nix_api import nix_router
    from .printer_api import PrinterAccess
    from .rfid_api import RfidAccess
    from .saved_measurements_api import saved_measurements_router
    from .scanner import ScannerService
    from .scanner_api import scanner_router

    scanner = None if public else (scanner_service or ScannerService())
    inventory = InventoryAccess(db_path, public=public, client=inventory_client)
    printers = PrinterAccess(db_path, public=public, inventory=inventory)
    rfid = RfidAccess(db_path, public=public, inventory=inventory)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if scanner is not None:
                await run_in_threadpool(scanner.close)
            await run_in_threadpool(rfid.close)
            await run_in_threadpool(inventory.close)
            await run_in_threadpool(sync_pool.shutdown, wait=True)

    app = FastAPI(
        title="SpoolSense Chroma", docs_url=None, redoc_url=None, lifespan=lifespan
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        # Invalid inputs can contain values that cannot be serialized as JSON.
        detail = [
            {key: error[key] for key in ("type", "loc", "msg")}
            for error in exc.errors()
        ]
        return JSONResponse(content={"detail": detail}, status_code=422)

    app.include_router(inventory.router())
    app.include_router(hardware_settings_router(db_path, public=public))
    app.include_router(printers.router())
    app.include_router(rfid.router())
    app.include_router(saved_measurements_router(db_path, public=public))
    app.include_router(nix_router(public=public, db_path=db_path))
    app.include_router(
        scanner_router(db_path, public=public, service=scanner, inventory=inventory, printers=printers)
    )
    job_count = _concurrency_setting("CHROMA_COMPUTE_JOBS", 2, 8)
    upload_count = _concurrency_setting("CHROMA_UPLOAD_CONCURRENCY", 4, 16)
    jobs = BoundedSemaphore(job_count)
    uploads = BoundedSemaphore(upload_count)

    async def compute(function, *args):
        if not jobs.acquire(blocking=False):
            raise HTTPException(503, "Server is busy. Please try again shortly.")
        try:
            return await run_in_threadpool(function, *args)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        finally:
            jobs.release()

    @app.middleware("http")
    async def headers_and_limits(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            # Browser clients may only submit to their own site.
            origin = request.headers.get("origin")
            if (
                origin
                and origin != f"{request.url.scheme}://{request.headers.get('host')}"
            ):
                return Response(
                    "Cross-origin requests are not allowed", status_code=403
                )
            limit = (
                MAX_UPLOAD + MAX_SETTINGS
                if request.url.path == "/api/convert"
                else MAX_UPLOAD
                if request.url.path == "/api/preview"
                else MAX_SETTINGS
            )
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > limit:
                    return Response("Upload exceeds the size limit", status_code=413)
                data.extend(chunk)
            request._body = bytes(data)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.get("/api/config")
    def config():
        from .writer import conversion_profile_available

        conversion_targets = {
            "bambu": {
                "name": "Bambu Studio",
                "profile": "Bambu P3C · 0.4 mm · 0.20 mm Standard · PLA/PLA+",
                "portable": False,
                "available": conversion_profile_available(target="bambu"),
                "setup_help": (
                    "Install Bambu Studio with the P3C stock profiles on the computer running Chroma. "
                    "For a custom installation, set CHROMA_BAMBU_PROFILES to its "
                    "resources/profiles/BBL folder and restart Chroma."
                ),
            },
            "orca": {
                "name": "OrcaSlicer",
                "profile": "Portable published 3MF · OrcaSlicer 2.5.3 · PLA/PLA+",
                "portable": True,
                "available": conversion_profile_available(target="orca"),
            },
        }
        return {
            "public": public,
            "scanner_available": not public,
            "saved_measurements_available": not public,
            "nix_available": not public,
            "inventory_available": not public,
            "max_upload_bytes": MAX_UPLOAD,
            "max_filaments": MAX_FILAMENTS,
            "persistent_catalogue": not public,
            "catalogues": CATALOGUES,
            "default_catalogue": DEFAULT_SOURCE,
            "compute_jobs": job_count,
            "upload_concurrency": upload_count,
            "conversion_available": conversion_targets["bambu"]["available"],
            "conversion_target": conversion_targets["bambu"]["profile"],
            "conversion_targets": conversion_targets,
            "default_conversion_target": "orca",
        }

    @app.get("/api/demo")
    async def demo():
        return await compute(lambda: preview_model(reference_3mf()))

    @app.get("/api/demo.3mf")
    def download_demo():
        return Response(
            reference_3mf(),
            media_type="model/3mf",
            headers={"Content-Disposition": f'attachment; filename="{REFERENCE_FILENAME}"'},
        )

    @app.post("/api/preview")
    async def preview(request: Request, plate: Annotated[int | None, Query(ge=1, le=4096)] = None):
        data = await request.body()
        if not data:
            raise HTTPException(400, "Choose a 3MF file to preview")
        return await compute(preview_model, data, plate)

    @app.post("/api/solve")
    async def solve(body: SolveInput):
        return await compute(_solve, body)

    @app.post("/api/recipe-preview")
    async def recipe_preview(body: RecipePreviewInput):
        return await compute(_solve, body)

    @app.post("/api/advisor")
    async def palette_advisor(body: AdvisorInput):
        return await compute(lambda: advise(body, db_path, public=public))

    @app.post("/api/response-profile/inspect")
    async def inspect_response_profile(profile: PrintedResponseProfile):
        return profile.model_dump(mode="json")

    @app.post("/api/calibration/inspect")
    async def inspect_calibration(profile: PrintCalibrationProfile):
        return await compute(_calibration_report, profile)

    @app.post("/api/calibration/build")
    async def build_calibration(body: PrintCalibrationBuildInput):
        def build():
            try:
                profile = profile_from_key(
                    body.key,
                    name=body.name,
                    context=body.context,
                    instrument=body.instrument,
                    observations=body.observations,
                )
            except ValidationError as exc:
                raise RequestValidationError(exc.errors()) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return _calibration_report(profile)

        return await compute(build)

    @app.post("/api/coupon")
    async def coupon(body: CouponInput):
        from .coupons import coupon_download

        def build():
            result = _solve(body)
            return coupon_download(
                [f.model_dump() for f in body.filaments], result["recipes"], body.targets,
                target=body.slicer, mix_model=result["mix_model"], prediction=result["prediction"],
                response_profile=result.get("response_profile"),
                print_context=body.print_context.model_dump(mode="json") if body.print_context else None,
            )

        data, filename = await compute(build)
        return Response(data, media_type="model/3mf", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        })

    @app.post("/api/color-samples")
    async def color_samples(body: ColorSamplesInput):
        from .swatches import color_sample_download

        def build():
            result = _solve(body)
            return color_sample_download(
                [f.model_dump() for f in body.filaments], result["recipes"], body.targets,
                target=body.slicer, warnings=result["warnings"],
                mix_model=result["mix_model"], prediction=result["prediction"],
                response_profile=result.get("response_profile"),
                calibration=body.calibration.model_dump(mode="json") if body.calibration else None,
                print_context=body.print_context.model_dump(mode="json") if body.print_context else None,
            )

        data, filename = await compute(build)
        return Response(
            data, media_type="model/3mf" if filename.endswith(".3mf") else "application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/swatches")
    async def swatches(body: SwatchInput):
        from .swatches import swatch_bundle

        def build():
            result = _solve(body)
            return swatch_bundle(
                [f.model_dump() for f in body.filaments],
                result["recipes"],
                body.targets,
                target=body.slicer,
                warnings=result["warnings"],
                mix_model=result["mix_model"],
                prediction=result["prediction"],
                response_profile=result.get("response_profile"),
                calibration=(
                    body.calibration.model_dump(mode="json") if body.calibration else None
                ),
                print_context=(
                    body.print_context.model_dump(mode="json") if body.print_context else None
                ),
            )

        return Response(
            await compute(build), media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="chroma-test-swatches.zip"'},
        )

    @app.post("/api/convert")
    async def convert(
        file: Annotated[UploadFile, File()], settings: Annotated[str, Form()]
    ):
        try:
            if len(settings) > MAX_SETTINGS:
                raise HTTPException(413, "Conversion settings exceed the size limit")
            try:
                body = ConvertInput.model_validate_json(settings)
            except ValidationError as exc:
                raise HTTPException(422, "Invalid conversion settings") from exc
            data = await file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(
                    413, f"Model exceeds the {MAX_UPLOAD // (1024 * 1024)} MiB upload limit"
                )

            def build():
                from .writer import convert_3mf

                scene = preview_model(data, body.plate)
                if scene.get("needs_plate_selection"):
                    raise ValueError("Choose a plate before converting this model")
                targets = [target["hex"] for target in scene["targets"]]
                if body.targets != targets:
                    raise ValueError(
                        "Model colors changed. Preview the file again before converting."
                    )
                result = _solve(body)
                return convert_3mf(
                    data,
                    [f.model_dump() for f in body.filaments],
                    result["recipes"],
                    targets,
                    scene=scene,
                    **({"plate": body.plate} if body.plate is not None else {}),
                    target=body.slicer,
                    prediction=result["prediction"],
                    mix_model=result["mix_model"],
                    **{
                        key: result[key]
                        for key in ("response_profile", "print_context")
                        if key in result
                    },
                )

            converted = await compute(build)
            name = (file.filename or "model.3mf").replace("\\", "/").rsplit("/", 1)[-1]
            stem = name[:-4] if name.lower().endswith(".3mf") else name
            filename = f"{stem or 'model'}{f'-plate-{body.plate}' if body.plate else ''}-ss_chroma.3mf"
            encoded = quote(filename, safe="")
            disposition = (
                f'attachment; filename="{filename}"'
                if encoded == filename
                else f"attachment; filename*=UTF-8''{encoded}"
            )
            return Response(
                converted,
                media_type="model/3mf",
                headers={"Content-Disposition": disposition},
            )
        finally:
            await file.close()

    def validate_source(source: str) -> None:
        if source not in CATALOGUES:
            raise HTTPException(422, "Unknown filament database")

    @app.get("/api/catalogue")
    def catalogue_status(source: str = "filamentcolors"):
        validate_source(source)
        with sync_lock:
            sync_future = sync_futures.get(source)
            pending = sync_future is not None and not sync_future.done()
        status = get_sync_status(db_path, source=source)
        status["source"] = source
        status["syncing"] = status["state"] == "syncing" or pending
        status["stale"] = status["state"] in {"empty", "stale", "error"}
        status["can_sync"] = not public
        if sync_future is not None and not pending and sync_future.exception():
            status["error"] = (
                "Unable to refresh the catalogue. Check the database path and permissions."
            )
            status["stale"] = True
        if public and status.get("error"):
            status["error"] = (
                "The last catalogue refresh failed. Cached colors remain available."
            )
        return status

    @app.post("/api/catalogue/sync", status_code=202)
    def start_catalogue_sync(source: str = "filamentcolors"):
        if public:
            raise HTTPException(
                403, "Catalogue refreshes are managed by the site operator."
            )
        validate_source(source)
        with sync_lock:
            sync_future = sync_futures.get(source)
            if sync_future is None or sync_future.done():
                sync_futures[source] = sync_pool.submit(
                    sync_catalogue, db_path, source=source
                )
        return catalogue_status(source)

    @app.get("/api/filaments")
    def filaments(
        source: str = "filamentcolors",
        q: str = Query(default="", max_length=120),
        brand: str = Query(default="", max_length=120),
        filament_type: str = Query(default="", alias="type", max_length=80),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=100000),
    ):
        entries, total = [], 0
        validate_source(source)
        path = catalogue_path(db_path, source)
        if path.exists():
            with ColorStore(path) as store:
                entries, total = store.search(
                    q=q,
                    brand=brand,
                    filament_type=filament_type,
                    include_manual=not public,
                    limit=limit,
                    offset=offset,
                )
        return {
            "total": total,
            "source": source,
            "limit": limit,
            "offset": offset,
            "entries": [
                {
                    "id": e.id,
                    "name": e.color.name,
                    "manufacturer": e.color.manufacturer,
                    "material": e.parent_type or e.color.filament_type,
                    "type": e.color.filament_type,
                    "hex": e.color.hex_color,
                    "lab": e.color.lab,
                    "lab_provenance": "measured" if e.color.lab is not None else None,
                    "td_mm": e.transmission_distance,
                    "origin": e.origin,
                }
                for e in entries
            ],
        }

    @app.post("/api/filaments", status_code=201)
    def save_filament(body: FilamentInput, source: str = "filamentcolors"):
        if body.simulated:
            raise HTTPException(422, "Simulated readings cannot be saved to the local catalogue.")
        if public:
            raise HTTPException(
                403,
                "Shared catalogue writes are disabled. Edit your browser palette instead.",
            )
        validate_source(source)
        path = catalogue_path(db_path, source)
        path.parent.mkdir(parents=True, exist_ok=True)
        with ColorStore(path) as store:
            identifier = store.save_manual(
                FilamentColor(
                    body.manufacturer,
                    body.name,
                    body.material,
                    Lab(*body.lab) if body.lab_provenance == "measured" else None,
                    body.hex,
                ),
                transmission_distance=body.td_mm,
            )
        return {"id": f"manual:{identifier}"}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")

    @app.middleware("http")
    async def bound_uploads(request: Request, call_next):
        if request.method != "POST":
            return await call_next(request)
        if not uploads.acquire(blocking=False):
            return Response(
                "Server is busy. Please try again shortly.", status_code=503
            )
        try:
            return await call_next(request)
        finally:
            uploads.release()

    host_setting = os.environ.get("CHROMA_ALLOWED_HOSTS", "")
    hosts = [host.strip() for host in host_setting.split(",") if host.strip()]
    if hosts or not public:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=hosts or ["localhost", "127.0.0.1", "[::1]"],
            www_redirect=False,
        )
    return app


app = create_app()
