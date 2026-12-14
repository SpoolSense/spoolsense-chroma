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

The service is stopped before changing code or dependencies. The updater then
backs up the entire managed data directory, including SQLite sidecars and private
settings, under `/var/backups/spoolsense-chroma/<timestamp>-<suffix>/`. It verifies
the saved contents against the source before continuing. Backup directories are
private (0700), and the archive and manifest are private files (0600). The
manifest records the preceding application revision. The backup location is
printed on success and retained if the update fails. A backup failure stops the
update before code or dependencies change and attempts to restore the previous
running/stopped service state.

Existing installations may still keep managed Python and the uv cache inside
the data directory. Those files are included, so leave enough free space for a
complete copy. Backups are not automatically deleted. An already-current
installation does not create another backup.

If installation or
startup fails, the updater first confirms the service has stopped, then attempts to restore the previous revision and its
locked dependencies, then restarts it if it was previously running. An instance
that was stopped before an update stays stopped. If recovery also fails, the
updater reports that explicitly and gives the log location. Data migrations are
not undone by restoring code. Data recovery is a separate, manual action.

The updater runs from a temporary snapshot so it can safely update its own
installed script. The checked-out application ends on the downloaded commit;
future updates still follow the channel saved by the installer.

## Restoring data

Stop Chroma with `sudo systemctl stop spoolsense-chroma.service` and confirm it
is stopped before restoring. Move the existing `/var/lib/spoolsense-chroma`
directory aside to a private recovery location. Keep it so readings saved after
the backup are not silently lost. The original path must no longer exist.
Restore the application revision recorded in `manifest.json`. Before starting
it with older data, run a locked dependency sync for that revision using every
extra enabled in `/etc/spoolsense-chroma/installer.conf`. For example, run
`uv sync --locked --python 3.12 --managed-python --no-dev --extra scanner`
as the service account from the application directory, using its installed uv.
Include `--extra rfid` and `--extra nix` when those options are enabled.

Each backup contains `data.tar`; all entries are inside its `data/` directory.
Extract it into a new, empty private directory using `sudo tar -xpf`, then move
that extracted `data` directory to the now-absent path
`/var/lib/spoolsense-chroma`, not inside an existing directory. Do not extract
over a live or nonempty database directory: old WAL files can invalidate a restore.
Set ownership to `spoolsense-chroma:spoolsense-chroma` and the directory mode to
0700. Preserve the archive's file modes, including executable runtime files on
older installations. Start Chroma, inspect the service logs, and check the saved
measurements before removing the copy of the newer state.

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
