# Updating the native Linux installation

For a Raspberry Pi or Debian installation made with `scripts/install.sh`, run
this as your normal login user. It asks for sudo when needed:

```sh
spoolsense-chroma-update
```

The root-owned command lives in `/usr/local/bin`, outside the service-owned
application checkout. It refreshes itself from the official repository at the
same downloaded commit. The updater checks the latest `dev` revision and asks before replacing the
application. On a printer Pi, run updates while the printer is idle. Add
`--yes` to skip the confirmation when running from a maintenance script.

It preserves:

- Measurements, catalogues and connection settings in `/var/lib/spoolsense-chroma`.
- Systemd configuration, including port, allowed hosts and resource limits.
- Scanner and MQTT extras selected in the installer. An existing serial-only
  Nix installation is also retained.
- Untracked files and local settings in the checkout.

Tracked local changes or a diverged checkout stop the update for manual review.
Ignored local files are protected as well. The updater never resets or cleans
the checkout. A shared lock prevents overlapping updates. If the installed revision is
already current, it does not restart the service.

The service is stopped before changing code or dependencies. If installation or
startup fails, the updater first confirms the service has stopped, then attempts to restore the previous revision and its
locked dependencies, then restarts it if it was previously running. An instance
that was stopped before an update stays stopped. If recovery also fails, the
updater reports that explicitly and gives the log location. Data migrations are
not undone by restoring code; keep a data backup before updating.

The updater runs from a temporary snapshot so it can safely update its own
installed script. The checked-out application ends on the downloaded commit;
future updates still follow the channel saved by the installer.

## Older installations

If the update command is not installed yet, download the updater
from `dev` and run it against the existing installation:

```sh
chroma_updater=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/dev/scripts/update.sh -o "$chroma_updater" &&
  bash "$chroma_updater"
```

A successful run installs the root-owned command for subsequent updates.
This requires the installer-managed service account, uv executable and
`/etc/spoolsense-chroma/installer.conf`. Manually installed checkouts without
those files still need their existing manual update procedure.

## Checks

```sh
systemctl status spoolsense-chroma.service
sudo journalctl -u spoolsense-chroma.service -n 50
```

Automated tests exercise real Git updates with simulated service commands,
including dependency failures, startup failures, readiness failures and local
file conflicts. Physical Raspberry Pi/systemd acceptance remains a hardware
check.

### Moving an older Linux runtime out of the data folder

For the upgrade that moves the runtime, use the download-and-run command
above if the installed updater predates this change. This applies even if
the installed updater makes automatic backups. The older command refreshes
itself after syncing dependencies, so that update would still use the old
runtime location.

The installer and updater now put managed Python and its download cache under
`/opt/spoolsense-chroma/.local`. If an existing virtual environment uses a
Python interpreter under `/var/lib/spoolsense-chroma`, the next dependency
sync rebuilds it in the new location. A failed sync restores the old virtual
environment. A successful sync retains it in the reported `previous-venv`
folder for recovery.

Old `.cache/uv` and `.local/share/uv/python` folders in the data directory are
kept during migration. After a successful restart, check the active interpreter
with `readlink -f /opt/spoolsense-chroma/.venv/bin/python`; it should point under
`/opt/spoolsense-chroma/.local`. Those old runtime folders can then be removed
if no other service uses them. Keep databases, settings and measurement files.
