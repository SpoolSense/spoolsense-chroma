# Windows installation

Chroma runs directly on Windows and opens in your browser. TD1S and Nix Mini 3
connect over USB. Docker, WSL, Git and a separate Python installation are not
required. Use Windows 11 x64 and its included Windows PowerShell.

The installer downloads a pinned, checksum-verified uv release, a private
Python 3.12 runtime, Chroma and its locked dependencies. It includes TD1S, Nix
and MQTT support. Internet access is needed for installation and updates.

## Install

Open **Windows PowerShell** as your normal user and paste this block:

```powershell
$installer = Join-Path $env:TEMP 'chroma-install-windows.ps1'
Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/main/scripts/install-windows.ps1' -OutFile $installer
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
```

Administrator rights are not needed. The installer does not change system
Python, PATH, firewall rules or the machine's PowerShell execution policy.
It creates a **SpoolSense Chroma** desktop shortcut and opens
<http://127.0.0.1:8000>. The server listens only on this computer.

If port 8000 is occupied, add `-Port 8001` to the final command. The installer
will not stop another application to take its port. `-NoStart` installs without
starting Chroma; `-NoOpen` starts it without opening the browser.

## Launch Chroma

Double-click **SpoolSense Chroma** on the desktop. Chroma starts and opens in
your browser. No PowerShell command is needed to launch it.

Closing the browser leaves Chroma running. After signing out or restarting
Windows, use the shortcut again. Chroma does not start automatically at login.

## Check status

To check whether Chroma is running, open PowerShell and run:

```powershell
& "$env:LOCALAPPDATA\SpoolSense Chroma\chroma.cmd" status
```

It reports **Running** or **Stopped** without changing anything.

## Bambu Studio export

Chroma detects the standard Bambu Studio installation under Program Files.
The current Bambu export requires its P3C stock profiles from version 2.9.2.62.
If Bambu export is unavailable, select it in the slicer menu to see setup help.
For a custom installation, set the user environment variable
`CHROMA_BAMBU_PROFILES` to its `resources\profiles\BBL` folder, then restart
Chroma. Keep the entire folder, including inherited profiles.

## Update Chroma

To install the latest version, open PowerShell and run:

```powershell
& "$env:LOCALAPPDATA\SpoolSense Chroma\chroma.cmd" update
```

Updates follow the branch selected at installation: `main` for new stable
installs. Existing installations keep their previously selected branch.
Updates preserve the port, shortcut location, measurements and settings. A
stopped instance stays stopped; a running instance restarts after installation.
If activation fails, the previous program configuration is restored and its
server restarts if it was running. Program rollback does not roll back data.

To move an existing `dev` or feature-branch installation to stable, run the
installation block above again. It uses `main` and keeps the managed data
folder. Reuse any custom `-Root`, `-Port` or `-Launcher` options.

For development testing, add `-Ref dev` to the installer command. Subsequent
updates follow `dev` until you reinstall with `-Ref main`. Development builds
are optional and are not the default for new users.

## Files and measurements

The installation lives in `%LOCALAPPDATA%\SpoolSense Chroma`:

| Folder | Contents |
| --- | --- |
| `data` | Measurements, catalogue and connection settings |
| `releases` | Program snapshots and isolated Python environments |
| `python`, `tools`, `cache` | Managed Python, uv and download cache |
| `logs` | `install.log` and `server.log` |

Existing manual checkouts retain their own data. The installer creates a
separate instance; it does not migrate a checkout's measurements.

## Test USB devices

Real TD1S and Nix Mini 3 USB captures have been exercised on Windows 11.
Close other applications using the scanner, then open **Settings → Hardware**.

- **TD1S:** detect and select the device, then click **Save hardware selection**.
  Open a physical palette slot and choose **Measure filament** to capture a reading.
- **Nix Mini 3:** choose **Nix Mini 3 · printed-sample color** under
  **Measurement device**, then click **Detect Nix** and select the connected
  device. Disconnect the Nix phone app, place the Nix flat against a sample,
  then click **Test Nix** to display a reading. Click **Save hardware selection**
  to use the Nix for filament measurements.

If the scanner is missing, check the USB data cable and **Ports (COM & LPT)**
in Windows Device Manager. Chroma selects the device automatically from its
USB identifiers; no COM number needs to be entered. Disconnect the Nix phone
app before scanning. For a driver problem, use Windows Update or the device
manufacturer's instructions.

## Uninstall

Run in PowerShell:

```powershell
& "$env:LOCALAPPDATA\SpoolSense Chroma\chroma.cmd" uninstall
```

This stops Chroma and removes its desktop shortcut and active configuration.
Data, runtime files and the CMD entry point remain because Windows may still
be using them. After the command finishes, delete the installation folder in
File Explorer only if its saved data is no longer needed.
