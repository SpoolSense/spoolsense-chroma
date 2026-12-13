"""Scanner diagnostics that never save a measurement or change inventory."""

import json
import secrets
import time

from .scanner import (
    ScannerBusy,
    ScannerNotFound,
    ScannerService,
    ScannerUnavailable,
    SimulatedDriver,
)


def add_scanner_commands(commands):
    scanner = commands.add_parser(
        "scanner", help="Discover a TD1S or capture diagnostic readings"
    )
    actions = scanner.add_subparsers(dest="scanner_action", required=True)
    discover = actions.add_parser(
        "discover", help="List compatible USB devices without opening them"
    )
    capture = actions.add_parser(
        "capture", help="Capture fresh readings as JSON; never saves to inventory"
    )
    capture.add_argument("--device", help="Opaque device ID from scanner discover")
    capture.add_argument("--samples", type=int, default=3)
    capture.add_argument("--timeout", type=float, default=60)
    for action in (discover, capture):
        action.add_argument(
            "--simulate",
            action="store_true",
            help="Use synthetic readings without USB hardware",
        )


def run_scanner_command(args, parser):
    try:
        driver = SimulatedDriver() if args.simulate else None
        with ScannerService(driver=driver) as scanner:
            devices = scanner.discover()
            if args.scanner_action == "discover":
                print(json.dumps({"devices": devices}, indent=2))
                return
            device_id = args.device
            if not device_id:
                if len(devices) != 1:
                    raise ValueError(
                        "Connect one TD1S, or select a discovered device with --device"
                    )
                device_id = devices[0]["id"]
            owner = secrets.token_urlsafe(32)
            result = scanner.start_capture(
                device_id,
                owner=owner,
                sample_count=args.samples,
                timeout_s=args.timeout,
            )
            while result["state"] == "running":
                time.sleep(0.1)
                result = scanner.capture_status(result["id"], owner=owner)
            print(json.dumps(result, indent=2))
            if result["state"] != "complete":
                raise SystemExit(1)
    except (ScannerUnavailable, ScannerNotFound, ScannerBusy, ValueError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
