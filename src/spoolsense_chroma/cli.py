"""Local development entry point."""

import argparse
import json
import os
from pathlib import Path

import uvicorn

from .sync import CATALOGUES


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SpoolSense Chroma model and filament workbench"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    commands = parser.add_subparsers(dest="command")
    from .filament_cli import add_filament_commands, run_filament_command
    from .measurement_cli import add_measurement_commands, run_measurement_command
    from .nix_cli import add_nix_commands, run_nix_command
    from .scanner_cli import add_scanner_commands, run_scanner_command
    from .solve_cli import add_solve_command, run_solve_command

    add_filament_commands(commands)
    add_measurement_commands(commands)
    add_nix_commands(commands)
    add_scanner_commands(commands)
    add_solve_command(commands)
    sync = commands.add_parser(
        "sync", help="Cache filament database swatches (daily by default)"
    )
    sync.add_argument("--db", type=Path, default=None)
    sync.add_argument(
        "--force", action="store_true", help="Refresh before the daily cache expires"
    )
    search = commands.add_parser("search", help="Search cached filament colors")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--brand", default="")
    search.add_argument("--type", dest="filament_type", default="")
    search.add_argument("--db", type=Path, default=None)
    search.add_argument("--limit", type=int, default=50)
    search.add_argument("--offset", type=int, default=0)
    for command in (sync, search):
        command.add_argument(
            "--source",
            choices=CATALOGUES,
            default="filamentcolors",
            help="Filament database (default: filamentcolors)",
        )
    args = parser.parse_args()
    if args.command == "filaments":
        run_filament_command(args, parser)
        return
    if args.command == "measurements":
        run_measurement_command(args, parser)
        return
    if args.command == "nix":
        run_nix_command(args, parser)
        return
    if args.command == "scanner":
        run_scanner_command(args, parser)
        return
    if args.command == "solve":
        run_solve_command(args, parser)
        return
    if args.command:
        from .storage import ColorStore
        from .sync import catalogue_path, sync_catalogue

        db = args.db or Path(os.environ.get("CHROMA_DB", "data/colors.sqlite3"))
        if args.command == "sync":
            status = sync_catalogue(db, force=args.force, source=args.source)
            print(json.dumps(status, indent=2))
            if status.get("error"):
                raise SystemExit(1)
        else:
            if not 1 <= args.limit <= 100 or args.offset < 0:
                parser.error(
                    "Search limit must be 1–100 and offset must be nonnegative"
                )
            entries, total = [], 0
            db = catalogue_path(db, args.source)
            if db.exists():
                with ColorStore(db) as store:
                    entries, total = store.search(
                        q=args.query,
                        brand=args.brand,
                        filament_type=args.filament_type,
                        limit=args.limit,
                        offset=args.offset,
                    )
            print(
                json.dumps(
                    {
                        "total": total,
                        "entries": [
                            {
                                "id": entry.id,
                                "name": entry.color.name,
                                "manufacturer": entry.color.manufacturer,
                                "type": entry.color.filament_type,
                                "material": entry.parent_type
                                or entry.color.filament_type,
                                "lab": entry.color.lab,
                                "lab_provenance": "measured"
                                if entry.color.lab is not None
                                else None,
                                "hex": entry.color.hex_color,
                                "td_mm": entry.transmission_distance,
                                "origin": entry.origin,
                            }
                            for entry in entries
                        ],
                    },
                    indent=2,
                )
            )
        return
    uvicorn.run("spoolsense_chroma.app:app", host=args.host, port=args.port)
