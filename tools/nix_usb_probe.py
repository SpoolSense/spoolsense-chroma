"""Run one experimental USB capture using bundled initialization data."""

import argparse
import json
import os
from pathlib import Path

from spoolsense_chroma.nix_transport import (
    NixCaptureError,
    capture_mini3,
    load_initialization,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--session-file",
        type=Path,
        help="Optional initialization file override",
    )
    parser.add_argument(
        "--device-id", help="Device ID reported by spoolsense-chroma nix devices"
    )
    args = parser.parse_args()
    if os.environ.get("CHROMA_PUBLIC") == "1":
        parser.error("Nix capture is disabled in public mode")
    try:
        initialization = load_initialization(override=args.session_file)
        result = capture_mini3(initialization, device_id=args.device_id)
    except NixCaptureError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
