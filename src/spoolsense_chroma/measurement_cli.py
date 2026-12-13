"""Local import, export and selection of approved optical measurements."""

import json
import os
import sqlite3
from pathlib import Path

from .measurements import MeasurementBundle, MeasurementStore
from .storage import ColorStore


def add_measurement_commands(commands):
    measurements = commands.add_parser(
        "measurements", help="Import, export or select local filament measurements"
    )
    actions = measurements.add_subparsers(dest="measurement_action", required=True)
    importer = actions.add_parser(
        "import", help="Import an approved measurement bundle"
    )
    importer.add_argument("file", type=Path)
    exporter = actions.add_parser("export", help="Export a versioned JSON bundle")
    exporter.add_argument(
        "--output", type=Path, help="Write a new file instead of stdout"
    )
    resolver = actions.add_parser("resolve", help="Select a raw-filament measurement")
    resolver.add_argument("--spool", help="Namespaced spool identity")
    resolver.add_argument("--batch", help="Namespaced batch identity")
    resolver.add_argument("--filament", help="Namespaced shared filament identity")
    for action in (importer, exporter, resolver):
        action.add_argument(
            "--db", type=Path, help="Base Chroma database, not a catalogue sibling"
        )


def run_measurement_command(args, parser):
    path = args.db or Path(os.environ.get("CHROMA_DB", "data/colors.sqlite3"))
    try:
        if args.measurement_action == "import":
            bundle = MeasurementBundle.model_validate_json(args.file.read_bytes())
            path.parent.mkdir(parents=True, exist_ok=True)
            with ColorStore(path) as store:
                inserted = MeasurementStore(store.connection).import_bundle(bundle)
            print(
                json.dumps(
                    {
                        "inserted": inserted,
                        "unchanged": len(bundle.measurements) - inserted,
                    }
                )
            )
            return

        if args.measurement_action == "resolve" and not any(
            (args.spool, args.batch, args.filament)
        ):
            raise ValueError("Supply --spool, --batch or --filament")
        bundle = MeasurementBundle(schema_version=1, measurements=[])
        selected = None
        if path.exists():
            with ColorStore(path) as store:
                measurements = MeasurementStore(store.connection)
                if args.measurement_action == "export":
                    bundle = measurements.export_bundle()
                else:
                    selected = measurements.resolve(
                        spool_id=args.spool,
                        batch_id=args.batch,
                        filament_id=args.filament,
                    )
        if args.measurement_action == "export":
            text = bundle.model_dump_json(indent=2) + "\n"
            if args.output:
                with args.output.open("x", encoding="utf-8") as destination:
                    destination.write(text)
            else:
                print(text, end="")
        else:
            print(
                json.dumps(
                    {
                        "measurement": selected.model_dump(mode="json")
                        if selected
                        else None,
                        "palette_values": selected.palette_values()
                        if selected
                        else None,
                    },
                    indent=2,
                )
            )
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
