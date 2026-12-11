# macOS installation

Chroma runs directly on the Mac and opens in your browser. TD1S and Nix Mini 3
connect to that Mac over USB. Docker, Homebrew, Git, Xcode and a separate web
server are not required.

The installer downloads a pinned, checksum-verified uv release, a managed
Python 3.12, Chroma and its locked dependencies. It includes TD1S, Nix and MQTT
support. Run it from Terminal as your normal user, without `sudo`. Internet
access to GitHub and Python package downloads is needed during installation
and updates. Intel and Apple Silicon downloads are selected automatically.

## Install

Once the installer is merged into `dev`, run:

```sh
chroma_installer=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/dev/scripts/install-macos.sh -o "$chroma_installer" &&
  /bin/bash "$chroma_installer"
```

For the installer branch before merge:

```sh
chroma_installer=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/work/macos-installer/scripts/install-macos.sh -o "$chroma_installer" &&
  /bin/bash "$chroma_installer" --ref work/macos-installer
```

Setup creates a **SpoolSense Chroma.command** launcher on the Desktop and opens
<http://127.0.0.1:8000>. The service listens only on this Mac. It starts on demand,
not automatically at login. Closing the browser does not stop it.

If port 8000 is already occupied, add `--port 8001` to the final `/bin/bash` line.
For a downloaded script, use `/bin/bash install-macos.sh --port 8001`.
`--no-start` installs without starting Chroma. `--no-open` starts without opening
the browser.

## Start, stop and update

Double-click the desktop launcher to start Chroma and open the page. These
commands also work in Terminal:

```sh
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" start
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" stop
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" status
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" update
```

Updates use the ref selected at installation (`dev` by default). Dependencies
are installed into a new release directory before the running instance is
stopped. The preceding release is retained. If the replacement service fails
to start, the manager restores the preceding release and restarts it if it was
running. Re-run the installer without `--ref` to switch from a feature branch
to `dev` after merge.

## Files and measurements

The installation lives in `~/Library/Application Support/SpoolSense Chroma`:

| Folder | Contents |
| --- | --- |
| `data` | Measurements, catalogue and connection settings |
| `releases` | Program snapshots and isolated Python environments |
| `python`, `tools`, `cache` | Managed Python, uv and download cache |
| `logs` | `install.log` and `server.log` |

Existing manual checkouts retain their own data. The installer creates a
separate instance; it does not overwrite or migrate a checkout's measurements.
Install Bambu Studio on the Mac for Chroma's default Bambu profile lookup.

## Test USB devices

Close other applications using the scanner. Open **Hardware**, detect the
device, then use its test/capture action. A successful installation or device
listing does not prove a physical scan works. Verify an actual reading on
the connected Mac. [Nix testing](nix-mini3.md) · [TD1S testing](scanner.md)

## Uninstall

```sh
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" uninstall
```

This stops this installation's service and removes its program, runtime and
desktop launcher. The `data` and `logs` folders and the installation marker remain. Delete those separately
in Finder only if their contents are no longer needed.
