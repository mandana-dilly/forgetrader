# drill-cc-1208: recon and predictions (registered before the first run)

Base main f6726f261b005247e834aec2d2343a66e772a6c5. Brief: docs/drills/RECOVERY_DRILL_B.md gains
step 5e (CC_OPEN) so the funding-5 drill can run while B holds 100 shares and a short call.
This file is committed BEFORE the first run of tests/test_recovery_drill.py with the new
scenarios and before the first run of tests/fi/fi_drill_cc_1208.sh. It is never edited after
those runs; a mismatch is reported as a finding, not corrected here.

## Recon (file:line at f6726f2, read with nl -ba)

1. The engine's CC_OPEN wheel.
   - Into HOLDING the wheel is reset to the fresh wheel keeping only ticker and cost_basis,
     stage HOLDING (forgetrader_state.py:210-214; fresh wheel keys forgetrader_state.py:454-464).
   - place_cc: HOLDING to CC_PENDING via apply_trigger submit_cc (submit.py:211-214, legal pair
     forgetrader_state.py:63); sets contract_symbol (submit.py:217), client_order_id
     (submit.py:218), opened_at = as_of_ts (submit.py:219), strike None and expiry None
     (submit.py:220-221); ticker and cost_basis untouched (submit.py:10-11, 202). Write-ahead
     state then the intent orders row with ts = as_of_ts, then the result row with the same ts
     (submit.py:235-245).
   - The fill: CC_PENDING to CC_OPEN (forgetrader_state.py:64, 335-338) clears client_order_id
     (forgetrader_state.py:206-207). No other key changes.
   - So at CC_OPEN: stage CC_OPEN, ticker, cost_basis, contract_symbol, opened_at set;
     intent, strike, expiry, client_order_id null.
2. What the CC_OPEN snapshot check compares.
   - build_snapshot reads ticker and contract_symbol from the wheel (forgetrader_state.py:662-663);
     every position qty must be an int (677-678); the ticker's position is the shares count
     (679-680); the contract's position must be qty -1 (681-685); any other position raises
     unexpected position (686-687); right C sets call_open (691-698); any open order at a non
     pending stage raises (703-713).
   - reconcile at CC_OPEN: call_open and shares == 100 is noop:CC_OPEN stable; call_open with any
     other shares HALTs (forgetrader_state.py:353-357). Call gone: shares 0 is called_away to
     FLAT (359-360); shares 100 passes _expiry_guard (right C, as_of_date not before expiry)
     then _into_holding (361-366); anything else HALTs (367-370).
   - So: shares (exactly 100), call symbol (equality with contract_symbol), call qty (exactly -1).
3. cost_basis at CC_OPEN: nothing compares it with broker or journal. build_snapshot never reads
   it; the CC_OPEN branch of reconcile never reads it; run.py has no CC_OPEN branch (scan only
   on noop:FLAT stable, run.py:363, and noop:HOLDING stable, run.py:435). It is read next only
   when the call expires with 100 shares: _into_holding keeps it (forgetrader_state.py:210-214)
   and _holding_basis_halt checks it is a number above 0 (forgetrader_state.py:156-164, 173-175),
   never its value against anything. Called away resets the wheel and drops it
   (forgetrader_state.py:208-209).

## N5 prediction (a wrong cost_basis written past 5e's check)

- N5, cost_basis 46.0 (true basis 48.0): dry-run exit 0, runs row `dryrun:noop:CC_OPEN stable`,
  RUN OK line last, no scan, persisted wheel keeps 46.0 (wheel differs from the copy, so step 6's
  WHEEL_MATCHES_COPY is the only later guard). Then the call expires (broker 100 BAC only,
  clock 2026-12-18 16:00 ET): exit 0, runs row `dryrun:CC_OPEN->HOLDING (cc_expired_worthless)`,
  wheel HOLDING BAC cost_basis 46.0, every other key null. The wrong basis would anchor the next
  covered call's strike floor.
- N5n, cost_basis null: at CC_OPEN the same noop, exit 0. At the call's expiry exit 4, runs row
  `dryrun:HALT:holding_basis_invalid cost_basis=None`, wheel unchanged (CC_OPEN, null basis).

## FI predictions (tests/fi/fi_drill_cc_1208.sh, target docs/drills/RECOVERY_DRILL_B.md:283,
the 5e bash block, one line)

Each mutation deletes one check from the 5e block. Only tests/test_recovery_drill.py reads the
doc, so every other suite stays PASS.

| ID | Mutation | Failing test names | recovery_drill failed count |
|----|----------|--------------------|-----------------------------|
| M1 | delete ` [ "$BK" = "$K" ] &&` (cost_basis vs last put strike) | recovery_drill:N4 | 2 |
| M2 | delete ` [ "$S" = 100 ] &&` (exactly 100 shares) | recovery_drill:N6 | 2 |
| M3 | delete ` [ "$N" \< "$E" ] &&` (before the call's expiry) | recovery_drill:N7 | 2 |

The two failing assertions in each: "5e not refused" (rc 0, the wheel printed) and "5e wrote
state.json". The third refusal assertion (the print line, every other value correct) still
passes, which is what names the refusing check.
