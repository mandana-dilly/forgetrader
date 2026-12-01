# RECON wheel-ops-1202 (T0, no edits)

Base 902d5071a2640791b9e287795ed25746d2ca896a (matches the brief). All refs are
to that SHA. No journal.db, state.json or .env was opened.

## T0.1 How deploy/ ships unit files; how install_b.py renders them

- deploy/ is flat: the systemd user units are committed as plain copies next
  to the scripts: deploy/forgetrader-run.service, deploy/forgetrader-run.timer,
  deploy/forgetrader-digest.service, deploy/forgetrader-digest.timer,
  deploy/forgetrader-crash-alert@.service, deploy/forgetrader-failtest.service.
  No subdirectory, no template engine, no installer for A. The copies mirror
  the installed units in ~/.config/systemd/user (docs/INSTRUCTIONS.md:48, D20:
  "committed as copies under deploy/ so they cannot drift unseen").
- Services follow one shape: Type=oneshot, UMask=0077,
  OnFailure=forgetrader-crash-alert@%n.service (forgetrader-run.service:3-9,
  forgetrader-digest.service:3-9); timers Persistent=false and
  WantedBy=timers.target (forgetrader-run.timer:4-10).
- install_b.py does NOT read deploy/. It reads A's INSTALLED units from
  DEFAULT_UNIT_DIR /home/forge/.config/systemd/user (deploy/b/install_b.py:5-7,
  50, 194-200), renders four B units with counted regex substitutions
  (SPEC install_b.py:66-78; render install_b.py:169-191: A repo path to -b,
  unit names, minutes 10:30/13:00/16:30 to 10:45/13:15/16:35, leftover checks,
  exact OnCalendar set, OnFailure and TimeoutStartSec lines). Dry-run by
  default; --apply writes only the B units via temp file plus os.replace,
  mode 644 (install_b.py:221-230), then daemon-reload, systemd-analyze
  calendar, enable --now (install_b.py:256-271).
- Consequence for T3: the backup units go flat in deploy/ as
  deploy/forgetrader-backup.service and deploy/forgetrader-backup.timer.
  install_b.py's A_UNIT_RE (install_b.py:63) matches only run|digest, so it
  neither renders nor refuses on them. One service backs up both instances,
  so there is nothing to render for B.
- Timer minutes in use (all America/New_York, Mon..Fri): run 10:30, 13:00 (A),
  10:45, 13:15 (B); digest 16:30 (A), 16:35 (B). In Sydney these fall between
  about 01:30 and 08:35. Mon..Sat 09:15 Australia/Sydney is clear of all of
  them in both DST regimes.

## T0.2 ORDER-line flags and the discrepancy count

- Flags are built in match() (forgetrader/journal_report.py:391-446):
  JOURNAL_ONLY (420-421, 434-439), BROKER_ONLY (422-423, 440-445),
  MISMATCH:field (425-429), MISMATCH:status (430-431) from
  status_contradicts (373-376): journal status unknown or None, or terminal
  (journal_report.TERMINAL, 116) and different from the broker status. A LIVE
  journal status against any broker status is never flagged today.
- Rendered as flags=A,B or flags=OK (render_row 566-576).
- discrepancies = number of ORDER plus ACTIVITY lines with any flag
  (journal_report.py:632); exit 3 if non-zero else 0 (636). REPORT line at
  633-635.
- journal_report.py reads orders and decisions only (_read_journal 184-202);
  it does not read runs today. runs DDL forgetrader_state.py:501-505; ts is a
  tz-aware isoformat (record_run 552-557, _now 396-397: the pinned run
  instant, so every row of one run shares one ts since B8).
- The engine's LIVE class: forgetrader_state.ORDER_STATUS_CLASS
  (forgetrader_state.py:72-91): new, accepted, pending_new,
  accepted_for_bidding, pending_cancel, done_for_day, stopped, calculated.

## T0.3 Tests asserting an ORDER line with journal LIVE and broker terminal

Found by running every suite on a temp copy with match() instrumented to log
each matched row whose journal status is LIVE and broker status in TERMINAL
(not by reading alone). Two rows in the whole suite set:

- tests/test_journal_report.py:282-306 c_clean, coid c3 (journal accepted,
  broker filled). Asserted at 305-306: `"flags=OK" in line_for(out, "c3")`.
  No runs rows in that journal, so after T1 it is flags=LAG; REPORT line at
  300 unchanged (LAG is not a discrepancy).
- tests/test_journal_report.py:854-861 r_read_only, second run at 860
  (journal accepted, broker filled). Asserts nothing about flags or REPORT.
- tests/test_b_cycle_prereg.py: none. Every ORDER line there is
  journal_status=filled broker_status=filled (order_line 383-388) or
  BROKER_ONLY (547). So T1 changes zero prereg lines.
