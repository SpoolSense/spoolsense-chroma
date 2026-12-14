"""Run browser checks against fresh local state and simulated hardware."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def serve(port):
    import uvicorn

    from spoolsense_chroma import nix_api
    from spoolsense_chroma.app import create_app
    from spoolsense_chroma.nix_transport import NixCaptureError

    def no_capture(*args, **kwargs):
        raise NixCaptureError("Browser checks cannot access physical hardware")

    nix_api.nix_usb_status = lambda: {"devices": [], "available": True}
    nix_api.capture_mini3 = no_capture
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


def profiles(folder):
    from spoolsense_chroma import writer

    fixtures = [
        ("machine", writer.MACHINE, {"nozzle_diameter": ["0.4"], "printer_model": "P3C"}),
        ("process", writer.PROCESS, {"layer_height": "0.2"}),
        ("filament", writer.FILAMENT, {"filament_id": "TEST", "filament_extruder_variant": ["standard", "flow"]}),
    ]
    for kind, name, content in fixtures:
        dest = folder / kind / (name + ".json")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(content))


def run_case(test, artifacts):
    with tempfile.TemporaryDirectory(prefix="chroma-browser-") as temporary:
        state = Path(temporary)
        profiles(state / "profiles")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        env = {key: value for key, value in os.environ.items() if not key.startswith("CHROMA_")}
        env.update(
            CHROMA_DB=str(state / "colors.sqlite3"),
            CHROMA_SCANNER_SIMULATED="1",
            CHROMA_BAMBU_PROFILES=str(state / "profiles"),
            CHROMA_BROWSER_URL=f"http://127.0.0.1:{port}",
            CHROMA_TEST_PYTHON=sys.executable,
            CHROMA_BROWSER_ARTIFACTS=str(artifacts),
            CHROMA_BROWSER_CASE=test.stem,
        )
        if os.environ.get("CHROMA_BROWSER_EXECUTABLE"):
            env["CHROMA_BROWSER_EXECUTABLE"] = os.environ["CHROMA_BROWSER_EXECUTABLE"]
        with (artifacts / f"{test.stem}-server.log").open("w") as server_log:
            server = subprocess.Popen(
                [sys.executable, str(__file__), "--serve", str(port)],
                cwd=ROOT, env=env, stdout=server_log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 30
                while True:
                    if server.poll() is not None:
                        raise RuntimeError("The test server exited before readiness")
                    try:
                        with urllib.request.urlopen(env["CHROMA_BROWSER_URL"], timeout=1):
                            break
                    except (OSError, urllib.error.URLError):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("The test server did not become ready") from None
                        time.sleep(0.1)
                with (artifacts / f"{test.stem}.log").open("w") as output:
                    result = subprocess.run(
                        ["node", "--require", str(HERE / "artifacts.cjs"), str(test)],
                        cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT,
                        timeout=150, check=False,
                    )
                return result.returncode == 0
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tests", nargs="*", help="Test filenames without .cjs; default: all")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "browser-artifacts")
    parser.add_argument("--serve", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        serve(args.serve)
        return 0
    available = {path.stem: path for path in HERE.glob("*.cjs") if path.name != "artifacts.cjs"}
    unknown = set(args.tests) - available.keys()
    if unknown:
        parser.error("Unknown browser checks: " + ", ".join(sorted(unknown)))
    args.artifacts = args.artifacts.resolve()
    args.artifacts.mkdir(parents=True, exist_ok=True)
    failed = []
    for name in args.tests or sorted(available):
        try:
            passed = run_case(available[name], args.artifacts)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            passed = False
            (args.artifacts / f"{name}-runner.log").write_text(str(exc) + "\n")
        print(f"{name}: {'PASS' if passed else 'FAIL'}", flush=True)
        if not passed:
            failed.append(name)
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
