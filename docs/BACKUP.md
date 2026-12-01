# Backup (wheel-ops-1202 T3)

`deploy/backup.py` snapshots one instance's `state.json` and `journal.db`.
`deploy/forgetrader-backup.service` runs it for A (`~/forgetrader`), then B
(`~/forgetrader-b`); `deploy/forgetrader-backup.timer` fires it
`Mon..Sat 09:15 Australia/Sydney`. That is after every US weekday's last run
(13:15 ET) and digest (16:35 ET) in both DST regimes, and clear of every run
and digest minute. Nothing is installed or enabled by the brief: Baxman
installs the two units.

## What is copied

Per instance, into `~/forgetrader-backups/<instance>/<UTC stamp>/`
(`<instance>` is `forgetrader` or `forgetrader-b`, stamp `YYYYMMDDTHHMMSSZ`):

- `state.json`: the exact bytes, after proving they parse as JSON.
- `journal.db`: a consistent copy through the sqlite3 backup API, read from
  the live journal opened read-only (never a file copy, so a run writing at
  the same moment cannot tear it).
- `MANIFEST`: `SHA256  BYTES  NAME` for both files.

Dirs are 700, files 600. A snapshot is built in a `.tmp-*` dir beside it and
renamed only when complete. The newest 14 snapshots per instance are kept;
older stamp-named dirs are deleted. Anything else under
`~/forgetrader-backups/<instance>/` (other names, symlinks, a `.tmp-*` left
by a crash) is never touched; clear a stale `.tmp-*` by hand.

Refused (exit 2, nothing written, one line, never file contents):
`state.json` missing, empty or not JSON; `journal.db` missing. A refusal or
failure fails the service, which fires the crash alert. The two
`ExecStart=` lines run in order: if A fails, B is not backed up that day.

NOT copied: `.env` (never read), `policy*.toml`, `watchlist.json`, code (all
in git or held by Baxman), `scans/`, logs.

## What it does NOT protect against

- Disk loss, filesystem corruption, a lost or rebuilt VPS: the snapshots are
  on the same disk as the live files. This is an undo for a destroyed or
  corrupt `state.json` / `journal.db`, not off-site backup.
- Anyone who can write as forge: they can delete the snapshots too.
- A bad state that persisted for more than 14 backup days.
- Anything after the last snapshot: up to a day of runs. The journal rows
  and state written since then are gone; broker truth is the recovery source.
- A state that is valid JSON but wrong: the backup proves it parses, not
  that it matches the broker.

## Check a snapshot

    /usr/bin/python3 -I ~/forgetrader/deploy/backup.py --verify ~/forgetrader-backups/forgetrader/STAMP

Exit 0 only if both files match `MANIFEST` (bytes and sha256), `state.json`
parses, and the journal copy opens read-only and passes
`PRAGMA integrity_check`.

## Restore (as forge)

This is step 3 ("prefer restore from backup") of the state recovery
runbook in docs/INSTRUCTIONS.md ("State recovery runbook"); do steps 1 and 2
first (stop the timers, find what destroyed the file). For B read
`forgetrader-b` for `forgetrader` throughout.

1. Pick the newest snapshot and verify it:
   `ls ~/forgetrader-backups/forgetrader/`, then the `--verify` command
   above. A failing snapshot is not restored; try the next older one.
2. Read broker truth (runbook step 4) and compare it with the snapshot's
   wheel stage (`jq .wheel ~/forgetrader-backups/forgetrader/STAMP/state.json`).
   If they differ, the snapshot is stale: use runbook steps 5 and 6
   (hand-written state) instead, or restore and expect the dry-run to HALT.
3. Move the damaged files aside as evidence (never delete them):
   `mkdir -m 700 /tmp/forgetrader-evidence-$(date -u +%Y%m%dT%H%M%SZ)` and
   `mv` the damaged `state.json` (and `journal.db`, only if it is the one
   being restored) into it.
4. Copy the snapshot files into place in the same directory, then rename:
   `cp ~/forgetrader-backups/forgetrader/STAMP/state.json ~/forgetrader/state.json.restore`,
   `chmod 600 ~/forgetrader/state.json.restore`,
   `mv ~/forgetrader/state.json.restore ~/forgetrader/state.json`.
   Same for `journal.db` only if the journal itself was lost or corrupt
   (restoring it discards every row written since the stamp).
5. Confirm with the HALT runbook's dry-run check:
   [docs/HALT_RUNBOOK.md, "Confirmation rule"](HALT_RUNBOOK.md) (and
   "HALT:state_missing", "Confirmed by"). Then restart the timer as that
   rule says.
