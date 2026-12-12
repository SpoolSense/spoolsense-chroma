# Windows installation

Run Chroma directly on Windows to use a TD1S or Nix Mini 3 over USB. Docker and
WSL are not required. The installer targets Windows 11 x64 and uses the included
Windows PowerShell 5.1; it does not require a separate Python or Git installation.

Windows VM and physical USB acceptance testing is still pending. The automated
Windows checks exercise installation and simulated scanner behavior.

## Install

Open **Windows PowerShell** as your normal user and paste this block:

```powershell
$installer = Join-Path $env:TEMP 'chroma-install-windows.ps1'
Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/dev/scripts/install-windows.ps1' -OutFile $installer
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
```

The installer downloads a checksum-verified copy of uv, a private Python 3.12
runtime, and Chroma with TD1S, Nix and MQTT support. It does not change system
Python, PATH, firewall rules or the machine's PowerShell execution policy.
Administrator rights are not needed. Installation requires Internet access.

When it finishes, Chroma opens at <http://127.0.0.1:8000>. For future sessions,
double-click **SpoolSense Chroma** on the desktop. Closing the browser leaves
Chroma running. After signing out or restarting Windows, use the shortcut again.
It does not install a Windows service or start at login.

Program files, logs and settings live under
`%LOCALAPPDATA%\SpoolSense Chroma`. Measurements and connection settings are kept
in its `data` folder, separately from application releases. Access is limited to
this computer by the localhost bind.

If port 8000 is occupied, rerun the installer with `-Port 8001`. The installer
will not stop another application to take its port.

## Status and updates

In PowerShell, check whether Chroma is running:

```powershell
& "$env:LOCALAPPDATA\SpoolSense Chroma\chroma.cmd" status
```

Install the latest version from the same branch used at installation:

```powershell
& "$env:LOCALAPPDATA\SpoolSense Chroma\chroma.cmd" update
```

Updates keep the port, shortcut location, measurements and settings. A stopped
instance stays stopped. A running instance restarts after the new dependencies
are installed. If activation fails, the previous configuration is restored and
its server is restarted if it was running. Previous application releases remain
on disk; database changes are not rolled back.

To stop Chroma, run the same command with `stop`. The `uninstall` command stops
Chroma and removes its desktop shortcut and management launchers. Data and
runtime folders remain so that Windows does not have to delete an executable
that is still running. After the command exits, the installation folder can be
removed manually if its saved data is no longer needed.

## USB scanners

Connect the scanner to the Windows computer, then open **Hardware** in Chroma.
Windows should list USB serial devices under **Ports (COM & LPT)** in Device
Manager. Chroma detects devices from their USB identifiers; no COM number needs
to be typed into the installer.

If a device is missing, check its cable and Device Manager first. Close other
programs using that scanner before capturing. For a driver problem, use Windows
Update or the device manufacturer's driver instructions. Chroma does not replace
USB drivers. [Windows USB serial driver documentation](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/usb-driver-installation-based-on-compatible-ids)

A TD1S reads raw filament. A Nix measures a printed surface; it does not measure
transmission distance. See the [TD1S guide](scanner.md) and
[Nix guide](nix-mini3.md).

## Test on a Windows VM

Use a disposable Windows 11 x64 VM with a normal desktop session. The installer
can be tested before attaching a scanner. From a checked-out source folder:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-windows.ps1 -Source .
```

For Proxmox, attach the scanner to the Proxmox host and pass that USB device to
the Windows VM. A scanner plugged into a Mac is not automatically available to
a VM running on a different machine. Verify that Windows sees its COM port
before testing Chroma. [Proxmox USB passthrough](https://pve.proxmox.com/pve-docs/chapter-qm.html#qm_usb_passthrough)

Acceptance checks:

1. Install as a standard user without Python, Git or Docker already installed.
2. Open the desktop shortcut twice. Confirm one server and one working page.
3. Load and convert a model. Save a setting, update, and confirm it is retained.
4. Stop Chroma, update while stopped, then launch it again.
5. Connect each scanner separately. Discover it, capture, save a measurement,
   unplug/reconnect, and verify recovery without changing the saved spool.
6. Compare a Nix reading with the same surface in the vendor app, then check
   repeat TD1S readings. Close the vendor app before capturing in Chroma.
7. Restart Windows and launch again. Verify the measurements are still present.

For an installer failure, check `logs\install.log`; for a startup failure, check
`logs\server.log`. The repository also includes
`tests\windows-installer-smoke.ps1` for a disposable VM or CI runner. It uses a
separate temporary installation, retains no measurements, and never scans USB.
