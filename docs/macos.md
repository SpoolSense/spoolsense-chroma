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

Run in Terminal:

```sh
chroma_installer=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/main/scripts/install-macos.sh -o "$chroma_installer" &&
  /bin/bash "$chroma_installer"
```

Setup creates a **SpoolSense Chroma.command** launcher on the Desktop and opens
<http://127.0.0.1:8000>. The service listens only on this Mac. It starts on demand,
not automatically at login. Closing the browser does not stop it.

If port 8000 is already occupied, add `--port 8001` to the final `/bin/bash` line.
For a downloaded script, use `/bin/bash install-macos.sh --port 8001`.
`--no-start` installs without starting Chroma. `--no-open` starts without opening
the browser.

## Launch Chroma

Double-click **SpoolSense Chroma.command** on the Desktop. Chroma starts and
opens in your browser. No Terminal command is needed to launch it.

## Check status

To check whether Chroma is running, open Terminal and run this command.
It reports **Running** or **Stopped** without changing anything:

```sh
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" status
```

## Update Chroma

To install the latest version, open Terminal and run this command:

```sh
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" update
```

Updates follow the branch selected at installation: `main` for new stable installs.
Existing installations keep their previously selected branch. Dependencies
are installed into a new release directory before the running instance is
stopped. The preceding release is retained. If the replacement service fails
to start, the manager restores the preceding release and restarts it if it was
running. To move an existing `dev` or feature-branch installation to stable, run
the installation block above again. It uses `main` and keeps the managed data
folder. If you used a custom root, port or launcher, pass those same options.

For development testing, add `--ref dev` to the installer command. Subsequent
updates will follow `dev` until you reinstall with `--ref main`. Development
builds are optional and are not the default for new users.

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

Real TD1S and Nix Mini 3 USB captures have been exercised on macOS.
Close other applications using the scanner, then open **Settings → Hardware**.

- **TD1S:** detect and select the device, then click **Save hardware selection**.
  Open a physical palette slot and choose **Measure filament** to capture a reading.
- **Nix Mini 3:** choose **Nix Mini 3 · printed-sample color** under
  **Measurement device**, then click **Detect Nix** and select the connected
  device. Disconnect the Nix phone app, place the Nix flat against a sample,
  then click **Test Nix** to display a reading. Click **Save hardware selection**
  to use the Nix for filament measurements.

## Uninstall

```sh
"$HOME/Library/Application Support/SpoolSense Chroma/chroma" uninstall
```

This stops this installation's service and removes its program, runtime and
desktop launcher. The `data` and `logs` folders and the installation marker remain. Delete those separately
in Finder only if their contents are no longer needed.
