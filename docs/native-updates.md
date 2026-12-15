# Updating the native Linux installation

For a Raspberry Pi or Debian installation made with `scripts/install.sh`, run
this as your normal login user. It asks for sudo when needed:

```sh
spoolsense-chroma-update
```

For the first update from a version without automatic backups, use the
[one-time bootstrap](#one-time-updater-bootstrap) below.

The root-owned command lives in `/usr/local/bin`, outside the service-owned
application checkout. It refreshes itself from the official repository at the
same downloaded commit. The updater checks the saved channel (`main` for new
installs, or `dev` when explicitly selected) and asks before replacing the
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

If installation or startup fails, the updater first confirms the service has
stopped. It then attempts to restore the previous revision and its locked
dependencies and restart the service if it was previously running. An instance
that was stopped before an update stays stopped. If recovery also fails, the
updater reports that explicitly and gives the log location. Data migrations are
not undone by restoring code. Data recovery is a separate, manual action.

The updater runs from a temporary snapshot so it can safely update its own
installed script. The checked-out application ends on the downloaded commit;
future updates still follow the channel saved by the installer.

## Stable and development channels

New installations follow `main`, which changes at release. To opt into development
builds on a fresh installation, use `./scripts/install.sh --channel dev`.
The selected channel is stored in `/etc/spoolsense-chroma/installer.conf`.
Rerunning the installer or updater preserves it.

The installer does not switch an existing Linux checkout between channels.
Earlier development history and the stable branch may have diverged. Changing
`channel=dev` to `channel=main` does not migrate that history; the updater will
stop if it cannot advance safely. Keep an existing development install on its
saved channel until a migration has been arranged, and back up its data before
changing its checkout. Mac and Windows installers use separate program snapshots
and can switch channels as described in their installation guides.

## Restoring data

Stop Chroma with `sudo systemctl stop spoolsense-chroma.service` and confirm it
is stopped before restoring. Move the existing `/var/lib/spoolsense-chroma`
directory aside to a private recovery location. Keep it so readings saved after
the backup are not silently lost. The original path must no longer exist.

Each backup contains `data.tar`; all entries are inside its `data/` directory.
Extract it into a new, empty private directory using `sudo tar -xpf`, then move
that extracted `data` directory to the now-absent path
`/var/lib/spoolsense-chroma`. A live or nonempty database directory can contain
old WAL files that invalidate a restore.
Set ownership to `spoolsense-chroma:spoolsense-chroma` and the directory mode to
0700. Preserve the archive's file modes, including executable runtime files on
older installations.

Restore the application revision recorded in `manifest.json`. From the
application directory, run a locked dependency sync as the service account
using the installed uv and the extras enabled in
`/etc/spoolsense-chroma/installer.conf`. For an installation using the runtime
under `/opt/spoolsense-chroma/.local` with the scanner extra, run:

```sh
sudo -u spoolsense-chroma -H env \
  UV_CACHE_DIR=/opt/spoolsense-chroma/.local/cache/uv \
  UV_PYTHON_INSTALL_DIR=/opt/spoolsense-chroma/.local/share/uv/python \
  .local/bin/uv sync --locked --python 3.12 --managed-python --no-dev --extra scanner
```

Omit the two environment variables if the installation still uses the runtime
in its data directory. Include `--extra scanner`, `--extra rfid` and
`--extra nix` as enabled. Start Chroma, inspect the service logs, and check the
saved measurements before removing the copy of the newer state.

## One-time updater bootstrap

Download and run the current updater from stable `main` if the update command is
missing or predates automatic backups. An older installed updater refreshes
itself after updating Chroma. Running the downloaded updater makes a backup
before that first update.

```sh
chroma_updater=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/main/scripts/update.sh -o "$chroma_updater" &&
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
