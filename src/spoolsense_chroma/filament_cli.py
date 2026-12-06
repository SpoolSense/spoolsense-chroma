"""Save manual filament entries in a local color catalogue."""

import json
import os
import sqlite3
from pathlib import Path

from pydantic import Field, model_validator

from .colors import Lab, lab_to_hex
from .planner import FilamentInput
from .storage import ColorStore, FilamentColor
from .sync import CATALOGUES, catalogue_path

_MAX_RECORD_BYTES = 16 * 1024


class _ManualFilamentInput(FilamentInput):
    hex: str = Field(default="", validate_default=False)

    @model_validator(mode="after")
    def color_provenance(self):
        if not self.hex:
            if self.lab is None or self.lab_provenance == "derived":
                raise ValueError("Supply a hex color or measured Lab")
            self.hex = lab_to_hex(Lab(*self.lab))
        return super().color_provenance()


def add_filament_commands(commands):
    filaments = commands.add_parser("filaments", help="Manage manual filament colors")
    actions = filaments.add_subparsers(dest="filament_action", required=True)
    add = actions.add_parser("add", help="Save a manual filament from a JSON file")
    add.add_argument("file", type=Path)
    add.add_argument("--db", type=Path, help="Base Chroma database")
    add.add_argument(
        "--source",
        choices=CATALOGUES,
        default="filamentcolors",
        help="Filament database (default: filamentcolors)",
    )
    add.add_argument(
        "--override", metavar="SOURCE:ID", help="Catalogue entry ID from search"
    )


def run_filament_command(args, parser):
    db = args.db or Path(os.environ.get("CHROMA_DB", "data/colors.sqlite3"))
    path = catalogue_path(db, args.source)
    source_id = None
    if args.override is not None:
        prefix, _, source_id = args.override.partition(":")
        if prefix != "source" or not source_id.strip():
            parser.error("Supply a source:ID from search with --override")
        if not path.exists():
            parser.error(
                f"No local catalogue for {args.source}; run sync for that source first"
            )

    try:
        with args.file.open("rb") as record:
            data = record.read(_MAX_RECORD_BYTES + 1)
        if len(data) > _MAX_RECORD_BYTES:
            raise ValueError("Filament JSON exceeds 16 KiB")
        body = _ManualFilamentInput.model_validate_json(data)
        color = FilamentColor(
            body.manufacturer,
            body.name,
            body.material,
            Lab(*body.lab) if body.lab_provenance == "measured" else None,
            body.hex,
        )
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot read filament from {args.file}: {exc}")

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with ColorStore(path) as store:
            identifier = store.save_manual(
                color, source_id=source_id, transmission_distance=body.td_mm
            )
    except (OSError, sqlite3.Error) as exc:
        if (
            isinstance(exc, sqlite3.IntegrityError)
            and exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
        ):
            parser.error(
                f"Catalogue entry {args.override} was not found in {args.source}"
            )
        parser.error(f"Cannot save filament to {path}: {exc}")
    print(json.dumps({"id": args.override or f"manual:{identifier}"}))
