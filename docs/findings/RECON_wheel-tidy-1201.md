# RECON wheel-tidy-1201 (T0, no edits)

Base f97ee09cf8c22b7c6f9023bf93eea20832c17b77 (matches the brief). All refs are
to that SHA. No journal.db, state.json or .env was opened; schema facts come
from forgetrader_state.py's DDL only.

## T0.1 ASSIGN_QTY_MISMATCH today (F1 / F11)

Doc disagreement: the brief cites "the 1 Dec handover" saying the OPASN share
sign is still not checked. The repo's docs/HANDOVER.md is dated 5 Nov 2026
(docs/HANDOVER.md:1) and says nothing about OPASN. The code checks the sign
(below). Reported, not fixed.

ASSIGN_QTY_MISMATCH exists (fbd0ad7). forgetrader/journal_report.py:456-467:

    def assign_qty_ok(ev, t):
        contracts, shares = _dec(ev["qty"]), _dec(t["qty"])
        if _underlying(ev["symbol"]) is None or contracts is None or shares is None:
            return False
        if (shares > 0) != (ev["symbol"][-9] == "P"):
            return False
        if abs(shares) != 100 * abs(contracts):
            return False
        return True

applied at forgetrader/journal_report.py:497-499 only when an OPTRD is paired
(`s and a["type"] == OPASN and not assign_qty_ok(a, s)`). Pairing
(journal_report.py:477-486): same date, OPTRD symbol == OCC root, first unpaired.

- (a) sign vs right: YES (journal_report.py:463; put needs shares > 0, any
  non-P right needs shares <= 0; zero shares then fails (b)).
- (b) abs(share_qty) == 100 x contracts: YES (journal_report.py:465;
  contracts = abs(OPASN qty)).
- (c) share_price == strike from the OCC symbol: NO (share_price is only
  displayed, journal_report.py:496).
- (d) OPASN with no paired OPTRD flagged: NO. The flag needs `s` truthy
  (journal_report.py:497); an OPASN without an OPTRD reads flags=OK when its
  transition matches (only TRANSITION_ONLY / ACTIVITY_ONLY / MISMATCH:type can
  fire).
- Right char: _underlying (journal_report.py:449-453) returns None unless
  contract[-9] is C or P and the last 8 chars are digits; such an OPASN can
  never pair with an OPTRD, so today it gets no share-leg flag at all.

## T0.2 ORDER rows: journal status, pending / terminal, ts

- journal_status source (journal_report.py:12-20, 205-244): table `orders`,
  column `status` (the row with non-NULL status, journal_report.py:222-223),
  overridden by table `decisions` column `detail` (JSON, key
  `pending_order_status`) of the first resolving decision
  (stage_from in CSP_PENDING / CC_PENDING and stage_to != stage_from)
  between the order's first row and the next order's first row
  (journal_report.py:227-243). Else "intent_only" (journal_report.py:411).
- Engine status sets: forgetrader_state.py:72-91 `ORDER_STATUS_CLASS`
  (FILLED / LIVE / DEAD / HALT) and forgetrader_state.py:94-98
  `classify_order_status`. Pending (engine holds, "noop:*_PENDING awaiting
  fill", forgetrader_state.py:281-282, 339-340) = class LIVE: new, accepted,
  pending_new, accepted_for_bidding, pending_cancel, done_for_day, stopped,
  calculated. Terminal for the engine = FILLED (filled) and DEAD (canceled,
  expired). Class HALT mixes terminal (rejected, replaced) with non-terminal
  (partially_filled, pending_replace, suspended, held, pending_review); the
  engine HALTs on all of them, so there is no engine "terminal" set as such.
- journal_report.py:116 already defines its own
  `TERMINAL = {filled, canceled, expired, rejected, replaced}` (a separate
  definition, not imported from the engine); used by status_contradicts
  (journal_report.py:373-376).
- ts: TEXT column (forgetrader_state.py:514-524), written as
  datetime.isoformat() of a tz-aware instant (_now_iso,
  forgetrader_state.py:396-401, record_order forgetrader_state.py:573-585);
  parsed by journal_report._ts (journal_report.py:173-177,
  datetime.fromisoformat, tz-naive refused). The order's journal ts is the
  first (intent) row's ts (journal_report.py:218-221).

## T0.3 runs table

forgetrader_state.py:501-505:

    CREATE TABLE IF NOT EXISTS runs (
        run_id  TEXT NOT NULL,
        ts      TEXT NOT NULL,
        outcome TEXT NOT NULL
    );

Written only by record_run (forgetrader_state.py:552-557): ts = caller ts or
_now_iso() (tz-aware isoformat, the pinned run instant inside a run). run.py
calls record_run at forgetrader/run.py:211, 230, 253, 290, 520 (outcome
`{mode}:{action}`, HALTs included). journal_report.py does not read `runs`
today (_read_journal, journal_report.py:184-202, selects orders and
decisions only).

## T0.4 deploy/

- deploy/notify.py: does not exist. T3 builds it.
- deploy/crash_alert.py env parse: `parse_env_text(text)`
  (crash_alert.py:78-131) and the file wrapper `load_env(path)`
  (crash_alert.py:134-136), returning {TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID},
  EnvError naming the key on missing / empty. Send: `send(token, chat_id, text)`
  (crash_alert.py:139-147), POST to sendMessage, timeout 15 s, raises on
  failure, never prints.
- Import side effects: none beyond stdlib imports, constants and re.compile
  (crash_alert.py:32-57); main() runs only under `__name__ == "__main__"`
  (crash_alert.py:169-170). tests/test_crash_alert.py already imports it by
  spec_from_file_location.

## T0.5 REPORT summary line

Format, journal_report.py:607-609:

    REPORT {label} orders={N} matched={M} activities={A} activities_matched={P} discrepancies={K}

K = lines with any flag (journal_report.py:606); exit 3 if K else 0
(journal_report.py:610). Tests asserting it:

- tests/test_journal_report.py (exact `==`): 296, 325, 344, 386, 407, 438,
  444, 505-506, 529-530, 574-575, 607-608, 649-650, 656-657; plus
  `"REPORT" not in out` at 419, 631, 726, 762.
- tests/test_b_cycle_prereg.py (exact `==`): CLEAN 401-402 (used at 454,
  492), 511-512, 528-529, 548-549, 568-569, 584-585; `endswith("discrepancies=1")`
  at 590.

## Consequence for T2 (BLOCKED)

T2 appends ` lag=N` to the REPORT line. Every exact assert in
tests/test_b_cycle_prereg.py (above) would then fail, and the `endswith` at
590 too. That file is not in the brief's allowed list (and is the B-cycle
pre-registration), so T2 is BLOCKED and not implemented. T2e today: journal
pending (a LIVE status) against broker pending is not a contradiction
(status_contradicts, journal_report.py:373-376: only a terminal journal
status that differs is), so the line is flags=OK and exit 0 when the other
fields match. Same holds today for journal pending vs broker filled (the
T2a/T2b case): flags=OK, it is never reported.

Also for T1: tests/fi/fi_report_fixes.sh addresses journal_report.py lines 463
and 465 by number and checks the original text; T1 keeps those two lines
where they are.
