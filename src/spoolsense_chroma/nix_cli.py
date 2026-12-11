"""Local Nix USB discovery."""

import json
import os

from .nix_usb import NixDiscoveryUnavailable, nix_usb_status


def add_nix_commands(commands):
    nix = commands.add_parser("nix", help="Discover Nix USB serial candidates")
    actions = nix.add_subparsers(dest="nix_action", required=True)
    devices = actions.add_parser(
        "devices", help="List Nix USB serial candidates without opening ports"
    )

    devices.add_argument(
        "--show-paths", action="store_true", help="Include local serial device paths"
    )


def run_nix_command(args, parser):
    if os.environ.get("CHROMA_PUBLIC") == "1":
        parser.error("Nix USB discovery is disabled in public mode")
    try:
        status = nix_usb_status(show_paths=args.show_paths)
    except NixDiscoveryUnavailable as exc:
        parser.error(str(exc))
    print(json.dumps(status, indent=2))
