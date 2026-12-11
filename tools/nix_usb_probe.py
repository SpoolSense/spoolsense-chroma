"""Run one experimental USB capture with separately provisioned session data."""

import argparse
import json
import os
from pathlib import Path

from spoolsense_chroma.nix_transport import NixCaptureError, capture_mini3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--session-file",
        required=True,
        type=Path,
        help="Local binary session initialization, not an SDK license",
    )
    parser.add_argument(
        "--device-id", help="Device ID reported by spoolsense-chroma nix devices"
    )
    args = parser.parse_args()
    if os.environ.get("CHROMA_PUBLIC") == "1":
        parser.error("Nix capture is disabled in public mode")
    try:
        with args.session_file.open("rb") as stream:
            initialization = stream.read(22)
    except OSError:
        parser.error("Could not read the local Nix session initialization file")
    try:
        result = capture_mini3(initialization, device_id=args.device_id)
    except NixCaptureError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
