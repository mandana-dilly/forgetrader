# F17 recon - cost_basis vs assigned put strike (read-only, 8 Dec 2026)

Base: main c40047a. Code read only; nothing was run against a journal or the broker.
Every quote below is copied from `nl -ba` output at that SHA. Paths are repo-relative;
`fs` = `forgetrader_state.py`. Facts only: no design, no fix, no FI prediction.

## Q1 Every place cost_basis is written

Engine (state machine, `forgetrader_state.py`):

| Path | file:line | Quoted line |
|---|---|---|
| CSP_OPEN to HOLDING (assigned): strike parsed from the put | forgetrader_state.py:198 | `        basis, why = _put_strike_basis(state["wheel"].get("contract_symbol"))` |
| same, written into the copy | forgetrader_state.py:203-204 | `    if key == (CSP_OPEN, "assigned"):` / `        new_state["wheel"]["cost_basis"] = basis` |
| the parse itself (strike / 1000, Decimal then float) | forgetrader_state.py:150, 153 | `        strike = Decimal(contract[-8:]) / Decimal(1000)` / `    return float(strike), None` |
| every transition INTO HOLDING (assigned, CC_PENDING cancel_or_expire, CC_OPEN cc_expired_worthless): carried over from the pre-transition wheel into a fresh wheel | forgetrader_state.py:210-212 | `    elif to_stage == HOLDING:` / `        fresh_wheel["ticker"] = new_state["wheel"].get("ticker")` / `        fresh_wheel["cost_basis"] = new_state["wheel"].get("cost_basis")` |
| CC_OPEN to HOLDING (cc_expired_worthless) is reached through | forgetrader_state.py:366 | `            return _into_holding(state, "cc_expired_worthless")` |
| every transition INTO FLAT (CC_OPEN called_away, CSP_OPEN expired_worthless, CSP_PENDING cancel_or_expire): cleared to None | forgetrader_state.py:208-209 | `    if to_stage == FLAT:` / `        new_state["wheel"] = fresh_wheel` |
| CC_OPEN to FLAT (called_away) is reached through | forgetrader_state.py:360 | `            return apply_trigger(state, "called_away")` |
| the fresh wheel's value | forgetrader_state.py:457 | `            "cost_basis": None,` |
| HOLDING to CC_PENDING and CC_PENDING to CC_OPEN: not written, kept by the deep copy (only client_order_id is reset when leaving a PENDING stage) | forgetrader_state.py:201, 206-207 | `    new_state = copy.deepcopy(state)` / `    if stage in (CSP_PENDING, CC_PENDING):` / `        new_state["wheel"]["client_order_id"] = fresh_wheel["client_order_id"]` |
| HALT on an invalid basis after a transition into HOLDING returns the input (basis not changed) | forgetrader_state.py:173-175 | `    halt = _holding_basis_halt(new_state)` / `    if halt:` / `        return state, halt` |

Submit path (`forgetrader/submit.py`): place_cc does not assign cost_basis. It sets only these
wheel keys after apply_trigger("submit_cc"), then writes the state ahead of the submit:

- forgetrader/submit.py:217-221 `        wheel["contract_symbol"] = sym` / `        wheel["client_order_id"] = coid` / `        wheel["opened_at"] = as_of_ts` / `        wheel["strike"] = None` / `        wheel["expiry"] = None`
- forgetrader/submit.py:235 `        fs.write_state(new, state_path)  # write-ahead`
- place_csp (FLAT to CSP_PENDING) likewise never sets cost_basis (forgetrader/submit.py:85-91), so it stays the fresh wheel's None.

Persisting to disk (`forgetrader/run.py`): run.py never assigns cost_basis itself; it writes
whatever state reconcile / place_* returned:

- forgetrader/run.py:519 `        fs.write_state(new_state)`
- forgetrader/run.py:210 `    fs.write_state(state)` (in _halt_exit)
- forgetrader/run.py:229 `        fs.write_state(state)` (in _instance_halted)

`--init`:

- forgetrader_state.py:828 `    state = fresh_flat_state(` then forgetrader_state.py:835 `    write_state(state)`; the wheel comes from fresh_flat_state, so cost_basis = None (forgetrader_state.py:457). init refuses if state.json exists (forgetrader_state.py:816-819).

CLI: the only state CLI flags are `--show` and `--init`:

- forgetrader_state.py:853 `    g.add_argument("--show", action="store_true", help="print current state.json")`
- forgetrader_state.py:854 `    g.add_argument("--init", action="store_true",`
- No `--set-state` exists (tests/test_state_cli.py:1 `"""Offline net for the forgetrader_state.py CLI (Brief 3: --set-state removed).`).
- `forgetrader/cc_scan.py --basis` takes a basis argument but writes nothing (forgetrader/cc_scan.py:236-237 `"Dry covered-call scan for one held ticker. "` / `"Read-only, writes nothing, places nothing."`).

Recovery paths (docs, executed by a human with jq; no Python code path):

- docs/drills/RECOVERY_DRILL_B.md:169 (step 5, HOLDING): `... jq --arg t "$T" --argjson b "$B" '.wheel.stage = "HOLDING" | .wheel.ticker = $t | .wheel.cost_basis = $b' state.json >| state.json.drill.tmp ...` where `B=$(jq '.wheel.cost_basis' "$D"/state.json)` (the backup copy), written only if `[ "$(printf '%.2f' "$B")" = "$(printf '%s' "$P" | awk '{printf "%.2f", substr($0, length($0) - 7) / 1000}')" ]` (copy basis equals the last journalled put's strike to the cent).
- docs/drills/RECOVERY_DRILL_B.md:283 (step 5e, CC_OPEN): `... jq --arg c "$C" --arg t "$T" --arg o "$O" --argjson b "$B" '.wheel.stage = "CC_OPEN" | .wheel.ticker = $t | .wheel.contract_symbol = $c | .wheel.opened_at = $o | .wheel.cost_basis = $b' ...`, gated by `[ "$BK" = "$K" ]` (copy basis vs last put strike, both `%.2f`).
- docs/HALT_RUNBOOK.md:286-288 (HALT:holding_basis_invalid): `- **Recovery:** Decision (Baxman, Architect if the basis is not the put strike): the correct` / `  cost_basis, then a state edit of `wheel.cost_basis` (and the stage, if the broker has` / `  already moved, per recovery step 5).`

No other writer: `grep -rn cost_basis` over non-test `.py`, `deploy/` and `scouts/` finds no
other assignment.

## Q2 Every place cost_basis is read

| Reader | file:line | Quoted line |
|---|---|---|
| validity check (None, bool, non-numeric, NaN/inf, <= 0) | forgetrader_state.py:159-163 | `    basis = state["wheel"].get("cost_basis")` ... `        return f"HALT:holding_basis_invalid cost_basis={basis!r}"` |
| called at HOLDING stable | forgetrader_state.py:316 | `            halt = _holding_basis_halt(state)` |
| called after every transition INTO HOLDING | forgetrader_state.py:173 | `    halt = _holding_basis_halt(new_state)` |
| carried into the HOLDING wheel | forgetrader_state.py:212 | `        fresh_wheel["cost_basis"] = new_state["wheel"].get("cost_basis")` |
| run.py HOLDING scan input | forgetrader/run.py:437 | `            basis = new_state["wheel"]["cost_basis"]` |
| passed to the CC scan | forgetrader/run.py:439-441 | `                scan = cc_scan.scan_calls(` / `                    ticker, basis, trading_client, stock_client,` / `                    option_client, policy, clock)` |
| printed in decisions detail | forgetrader/run.py:460, 471 | `                          f"cost_basis={basis} market_open={is_open}")` / `                detail = (f"cc_all_rejected {ticker} cost_basis={basis} "` |
| printed from the proposal row (not the wheel) | forgetrader/run.py:171 | `        f"cost_basis={row['cost_basis']} "` |
| cc_scan: forwarded to the gate per contract | forgetrader/cc_scan.py:196-197 | `        row = evaluate_call(` / `            c, snapshots.get(c.symbol), cost_basis, price, price_ts, run_ts,` |
| cc_scan: stored on the result / CLI render | forgetrader/cc_scan.py:69, 266 | `        self.cost_basis = cost_basis` / `    print(f"ticker={res.ticker} cost_basis={res.cost_basis} "` |
| CC strike floor (gate) | gates.py:215-221 | `    basis_ok = (not isinstance(cost_basis, bool)` ... `        floor_d = Decimal(repr(cost_basis)) * (1 + Decimal(repr(otm_above_basis_pct)) / 100)` ... `        strike_pass = Decimal(repr(strike)) >= floor_d` |
| CC yield denominator | gates.py:283 | `        annualized_yield_pct = (bid * 100) / (cost_basis * 100) * (365 / dte) * 100` |
| echoed on the gate row | gates.py:316 | `        "cost_basis": cost_basis if basis_ok else "",` |
| place_cc: validity | forgetrader/submit.py:159-161 | `    if fs._holding_basis_halt(state) is not None:` / `        return None, "basis_invalid"` / `    basis = wheel["cost_basis"]` |
| place_cc: proposal basis must equal wheel basis | forgetrader/submit.py:174-176 | `    pb = proposal.get("cost_basis")` / `    if isinstance(pb, bool) or not isinstance(pb, (int, float)) or pb != basis:` / `        return None, "basis_mismatch"` |
| place_cc: strike floor recheck | forgetrader/submit.py:181-183 | `    floor_d = Decimal(repr(basis)) * (1 + Decimal(repr(pct)) / 100)` / `    if Decimal(sym[-8:]) / Decimal(1000) < floor_d:` / `        return None, "strike_below_floor"` |
| report utilisation (HOLDING / CC_PENDING / CC_OPEN) | forgetrader/report.py:159-165 | `    if stage in SHARE_STAGES:` / `        basis = wheel.get("cost_basis")` ... `        shares = basis * fs.LOT` |
| HALT dump (whole state, incidental) | forgetrader_state.py:621 | `        f.write(json.dumps(state, indent=2, default=str))` |

Not read: reconcile never compares cost_basis with the broker or the journal; it only checks
validity (forgetrader_state.py:156-164). build_snapshot does not read it
(forgetrader_state.py:662-665 read ticker, contract_symbol, client_order_id, stage only).
forgetrader/journal_report.py has no `cost_basis` reference (grep: zero hits).

## Q3 How the journal records an assignment

There is no assignment-specific table or column. The assignment is one `decisions` row
written by reconcile_and_handle:

- forgetrader_state.py:640-643 `        record_decision(` / `            conn, run_id, stage_from, new_state["wheel"]["stage"], action,` / `            detail=json.dumps(broker_snapshot, default=str),` / `        )`
- The action string is built at forgetrader_state.py:215 `    return new_state, f"{stage}->{to_stage} ({trigger})"`, so the row is stage_from `CSP_OPEN`, stage_to `HOLDING`, action `CSP_OPEN` + `->HOLDING (assigned)`.
- Its detail is the 4-key snapshot only (forgetrader_state.py:724-729: `"shares"`, `"put_open"`, `"call_open"`, `"pending_order_status"`): no symbol, no strike.
- Schema: forgetrader_state.py:506-513 `CREATE TABLE IF NOT EXISTS decisions (` / `    run_id     TEXT NOT NULL,` / `    ts         TEXT NOT NULL,` / `    stage_from TEXT,` / `    stage_to   TEXT,` / `    action     TEXT NOT NULL,` / `    detail     TEXT`.

The put's OCC symbol (strike = last 8 digits / 1000) lives only in `orders.symbol`, written by
place_csp twice per submit (intent row status NULL, then result row):

- forgetrader_state.py:514-517 `CREATE TABLE IF NOT EXISTS orders (` / `    run_id      TEXT NOT NULL,` / `    ts          TEXT NOT NULL,` / `    symbol      TEXT NOT NULL,`
- forgetrader/submit.py:106 `        fs.record_order(conn, run_id, sym, "sell", CSP_QTY, limit_price,` (and :113)
- The `events` table carries no assignment row (record_event callers: forgetrader/run.py:393, 453, 521; forgetrader/submit.py:120, 250 only).
- journal_report links a transition to its contract by ts (forgetrader/journal_report.py:43-44 `contract is the symbol of the journal order whose resolving decision moved` / `the wheel into that OPEN stage, after the previous exit from it`).
- The drill doc's existing query takes the last sold put regardless of the decision: docs/drills/RECOVERY_DRILL_B.md:169 `SELECT symbol FROM orders WHERE side = 'sell' AND substr(symbol, -9, 1) = 'P' ORDER BY rowid DESC LIMIT 1;`

Query (written, NOT run: this clone has no journal.db). Strike of the last sold put at or
before the last CSP_OPEN to HOLDING decision:

```sql
SELECT o.symbol,
       CAST(substr(o.symbol, -8) AS INTEGER) / 1000.0 AS strike
FROM orders o
WHERE o.side = 'sell'
  AND substr(o.symbol, -9, 1) = 'P'
  AND julianday(o.ts) <= (SELECT julianday(d.ts)
                          FROM decisions d
                          WHERE d.stage_from = 'CSP_OPEN' AND d.stage_to = 'HOLDING'
                          ORDER BY d.rowid DESC
                          LIMIT 1)
ORDER BY o.rowid DESC
LIMIT 1;
```

Facts it relies on: ts values are ISO 8601 strings from `datetime.isoformat()` with a UTC
offset (forgetrader_state.py:400-401 `def _now_iso():` / `    return _now().isoformat()`;
place_csp's rows use `ts=as_of_ts` = run.py's `ts.isoformat()`, forgetrader/run.py:407,
normalised to UTC at forgetrader/run.py:323 `        ts = ts.astimezone(timezone.utc)`).
isoformat omits the fraction when microseconds are 0, so the query compares via julianday
rather than as text. No assignment decision returns zero rows (the subquery is NULL).

## Q4 avg_entry_price in existing broker reads

- build_snapshot does NOT carry it. Its return is exactly four keys, forgetrader_state.py:724-729 `    return {` / `        "shares": shares,` / `        "put_open": put_open,` / `        "call_open": call_open,` / `        "pending_order_status": pending,` / `    }`. Positions are read only for `p["qty"]` and `p["symbol"]` (forgetrader_state.py:675-676).
- read_broker_financials DOES carry it, per position, field name `avg_entry_price`: forgetrader_state.py:783 `                "avg_entry_price": _safe_float(p.avg_entry_price),`
- Type as handled: `_safe_float` returns a float, or None for None / unparseable / NaN / inf (forgetrader_state.py:404-418; :413 `        f = float(value)`, :416-417 `    if f != f or f in (float("inf"), float("-inf")):  # NaN / inf` / `        return None`).
- SDK type before conversion: str. .venv/lib/python3.12/site-packages/alpaca/trading/models.py:91 `    avg_entry_price: str` (alpaca-py 0.43.5).
- In run.py the dict is `financials` (forgetrader/run.py:330-331) and its positions list is copied into state.json: forgetrader/run.py:356 `        new_state["positions"] = financials["positions"]`. So state.json `positions[].avg_entry_price` holds the float of the last non-HALT run.
- Only other read: spine.py:47 prints it (`avg_entry={p.avg_entry_price}`), raw SDK value.

## Q5 run.py: earliest point with snapshot + journal, before any submit

The journal connection exists from forgetrader/run.py:242 `    conn = fs.journal_connect()`.
The snapshot exists after the try/except at forgetrader/run.py:334-342. The earliest point is
the gap between line 342 and line 344 (line 343), before reconcile. It is the same point for
every stage: nothing above it branches on stage except `tracked` (forgetrader/run.py:259-260).
The first submit calls are later: place_csp at forgetrader/run.py:405, place_cc at
forgetrader/run.py:486. Lines 338-348 (5 either side of 343):

```
   338	            path = fs.dump_halt(financials, state, reason)
   339	            fs.alert_stub(f"HALT {reason} | dump {path}")
   340	            fs.record_decision(conn, run_id, stage_from=stage, stage_to=stage,
   341	                               action=f"HALT:{reason}", detail="")
   342	            return _halt_exit(conn, run_id, state, f"HALT:{reason}", mode)
   343	
   344	        # 6. RECONCILE at any stage (dumps + alerts + journals on HALT itself).
   345	        new_state, action = fs.reconcile_and_handle(
   346	            state, snapshot, conn=conn, run_id=run_id,
   347	            as_of_date=run_date)
   348	        if action.startswith("HALT:"):
```

In scope at line 343: `state` (loaded, forgetrader/run.py:248), `stage` (:258), `conn`, `run_id`
(:241-242), `financials` (:330), `snapshot` (:335), `run_date` (:327), `mode` (:240), `ts` (:323).
The reconcile at :345 writes a decisions row (forgetrader_state.py:639-643) before any submit.

## Q6 HALT / reject token format

Format: the action string is `HALT:` + reason (forgetrader_state.py:233-234 docstring
`      * any (stage, broker_reality) that matches no legal transition` /
`                                          -> unchanged state + "HALT:<reason>"`).
The journalled run outcome and last_run.outcome are `MODE:HALT:...` with MODE `dryrun` or
`live` (forgetrader/run.py:54-55).

Examples:

1. forgetrader_state.py:163 `        return f"HALT:holding_basis_invalid cost_basis={basis!r}"` (as journalled: `dryrun:HALT:holding_basis_invalid cost_basis=None`, tests/test_recovery_drill.py:693).
2. forgetrader_state.py:200 `            return state, f"HALT:{stage} assigned {why}"` (e.g. `HALT:CSP_OPEN assigned contract_symbol 'NOK261218C00025000' right is not P`, tests/test_cc_gates.py:105).
3. forgetrader/run.py:337 `            reason = f"snapshot {e}"` then :342 `            return _halt_exit(conn, run_id, state, f"HALT:{reason}", mode)`.

Functions that write them:

- reconcile_and_handle, forgetrader_state.py:635-643: `    if action.startswith("HALT:"):` / `        reason = action[len("HALT:"):]` / `        path = dump_halt(broker_snapshot, state, reason)` / `        alert_stub(f"HALT {reason} | dump {path}")` then record_decision with the action.
- _halt_exit, forgetrader/run.py:205-213: `    state["last_run"] = {"ts": fs._now_iso(), "outcome": f"{mode}:{action}"}` / `    fs.write_state(state)` / `    fs.record_run(conn, run_id, f"{mode}:{action}")` / `    alerts.send(_summary(f"{mode}:{action}", state))` / `    return 4`.
- Run.py HALTs raised outside reconcile (clock, snapshot, watchlist_structure) write their own decisions row first, e.g. forgetrader/run.py:340-341 `            fs.record_decision(conn, run_id, stage_from=stage, stage_to=stage,` / `                               action=f"HALT:{reason}", detail="")`.

Reject tokens (not HALT):

- place_cc refusals are bare tokens, e.g. forgetrader/submit.py:176 `        return None, "basis_mismatch"`, journalled as forgetrader/run.py:497 `                    token = f"submit:refused:{_no_redirect(res['detail'])}"`.
- Gate rejects are bare tokens appended to `fails`, e.g. gates.py:223 `            fails.append("strike_below_basis_floor")`.

## Q7 Fixtures that build HOLDING / CC_* state with a cost_basis

"Journal" = the journal.db the fixture's run sees; "snapshot" = the position's
`avg_entry_price` the fixture's broker returns. Absent = the fixture's journal has no sold put.

| # | Fixture | cost_basis | Assigned put in that fixture's journal | Snapshot avg_entry_price | Mismatch |
|---|---|---|---|---|---|
| 1 | tests/test_run_stages.py:138-148 `_state` (`            s["wheel"]["cost_basis"] = 12.0`, :147); used for HOLDING / CC_PENDING / CC_OPEN seeds S2, H1-H11 (H9 / H9f CC_PENDING); also by tests/test_halt_coverage.py:48-49 (HC2-HC6), tests/test_clock.py:216 (K3) and :531 (Q5), tests/test_alerts.py:194 (part_r) | 12.0 | Absent: fresh temp journal, seed writes only state (test_run_stages.py:263 `            ow(seed_state, tmp_state)`); the module's put `PUT = "F261120P00012000"` (:97, strike 12.00) is not journalled for these seeds | 1.0 (:128 `    return {"symbol": sym, "qty": qty, "avg_entry_price": 1.0, "market_value": 1.0}`) | journal absent; avg 1.0 vs 12.0 |
| 2 | tests/test_halt_coverage.py:56 HC1 `_seed(fs.HOLDING, cost_basis=None)` | None (deliberate) | Absent | 1.0 (via trs._pos) | basis None, journal absent |
| 3 | tests/test_forced_paths.py:282-283 CC leg `            s["wheel"].update({"stage": fs.HOLDING, "ticker": "F", "cost_basis": 12.0})` | 12.0 | Absent: new_scenario writes state.json + broker.json only (:284-290) | "1.0" str via FakeBroker, :147 `avg_entry_price="1.0"`, float 1.0 after _safe_float | journal absent; avg 1.0 vs 12.0 |
| 4 | tests/test_b_cycle_prereg.py:107 `HOLDING_WHEEL = dict(FRESH_WHEEL, stage="HOLDING", ticker="BAC", cost_basis=BASIS)`; engine-driven from FLAT (:201-208) | 48.0 (:85) | Present: engine's place_csp journals `PUT_B = "BAC261120P00048000"` (:83), strike 48.00 | 1.0 (fp FakeBroker, test_forced_paths.py:147) | journal matches; avg 1.0 vs 48.0 |
| 5 | tests/test_recovery_drill.py:114 HOLDING seed `dict(FRESH_WHEEL, stage="HOLDING", ticker="BAC", cost_basis=BASIS)` | 48.0 (:105) | Absent: seed records only a runs row for HOLDING (:230-242 record orders only for CSP_OPEN and CC_OPEN) | 1.0 (state positions :225) and "1.0" (fp FakeBroker) | journal absent; avg 1.0 vs 48.0 |
| 6 | tests/test_recovery_drill.py:125 `CC_WHEEL` | 48.0 | Present: `LAST_PUT = "BAC261204P00048000"` (:122) journalled at :237-242, strike 48.00 | 1.0 | journal matches; avg 1.0 vs 48.0 |
| 7 | tests/test_recovery_drill.py:639 N4 `            c["wheel"]["cost_basis"] = 47.0  # the last put's strike is 48` | 47.0 (copy only; doc 5e refuses, nothing written) | Present, 48.00 | 1.0 | 47.0 vs 48.0 (deliberate) |
| 8 | tests/test_recovery_drill.py:663, 669 N5 `basis = {"wrong": 46.0, "null": None}[kind]` / `set_wheel(d, cost_basis=basis)`, run at CC_OPEN then at expiry | 46.0 / None | Present, 48.00 | 1.0 | 46.0 vs 48.0 (deliberate); None (deliberate) |
| 9 | tests/test_place_cc.py:94-98 `holding_state` (`                       "cost_basis": basis})`, default `BASIS = 25.0`, :51); invalid variants :306-308 (0.0, "25", True) | 25.0 | Absent: Env journal fresh (:105); place_cc called directly, no run | none (no snapshot; place_cc direct) | journal absent |
| 10 | tests/test_state_machine.py:52-53 `_state_at` (`        s["wheel"]["cost_basis"] = 4.0`); :670-671 `SEEDED` cost_basis 4.0 with `PUT_C = "NOK261120P00004000"` (:569) | 4.0 | No journal (pure reconcile / apply_trigger); the CSP_OPEN seed put `NOK261120P00004000` (:55) and PUT_C are strike 4.00 | none (pure 4-key snapshots) | none vs the fixture's own put |
| 11 | tests/test_cc_gates.py:64-69 `_wheel_state(stage, contract, basis)`; HOLDING / CC_* with 25.0 (:156) and None (:150); S3 invalid list :117-123 | 25.0 / None / invalid | No journal (pure); `BASIS_PUT = "NOK261218P00025000"` (:60), strike 25.00 | none (pure) | none for 25.0; None / invalid deliberate |
| 12 | tests/test_report.py:176 `    d = make_acct(wheel={"stage": fs.HOLDING, "ticker": "NOK", "cost_basis": 7.0})` | 7.0 | Absent: make_acct journals runs rows only (:98-102); module `CONTRACT = "NOK261211P00007000"` (:49, strike 7.00) not journalled here | none (state positions [] from fresh_flat_state; report reads no snapshot) | journal absent |
| 13 | tests/test_report.py:195 `wheel={"stage": stage, "ticker": "BAC", "cost_basis": 47.5}` for CC_PENDING, HOLDING, CC_OPEN | 47.5 | Absent (runs rows only) | none | journal absent |
| 14 | tests/test_report.py:230-238 s_f18_no_cost_basis: HOLDING / CC_PENDING / CC_OPEN with invalid or popped cost_basis | invalid (deliberate) | Absent | none | deliberate |
| 15 | tests/test_journal_report.py:767-800 ax_seam: CSP_OPEN to HOLDING via reconcile_and_handle, then :792 `    st["wheel"].update(stage=fs.CC_PENDING, contract_symbol=CALL, client_order_id="cy")` | 7.0 (set by assignment from PUT) | Present: `PUT = "NOK261211P00007000"` (:76) journalled at :769, strike 7.00 | none (hand snapshots, no positions) | none |

Mismatch list (fixtures whose cost_basis is not equal to an assigned put strike in their own
journal, or whose broker avg_entry_price differs from cost_basis):

- Journal absent (no sold put in the fixture's journal): #1 (and every consumer of trs._state at HOLDING / CC_*: test_run_stages S2, H1-H11, H9, H9f; test_halt_coverage HC2-HC6; test_clock K3, Q5; test_alerts part_r), #2, #3, #5, #9, #12, #13, #14.
- Journal value differs: #7 (47.0 vs 48.00) and #8 (46.0 vs 48.00), both deliberate negative cases; #8 N5n and #2 / #11 / #14 hold None or invalid values on purpose.
- avg_entry_price differs from cost_basis wherever a fake broker is used: #1, #2, #3, #4, #5, #6, #7, #8 (every fake position is 1.0 / "1.0"; tests/test_snapshot.py:26 likewise).
- No fixture's journal holds a put whose strike differs from a non-deliberate cost_basis (#4, #6, #15 match exactly).

Excluded (no cost_basis on the HOLDING / CC_* state they build): tests/test_snapshot.py:20-22
`wheel()` (keys stage, ticker, contract_symbol, client_order_id only);
tests/test_reconcile_handle.py:51-57 `_state_at` (HOLDING only via assignment of
`NOK261120P00004000`, strike 4.00, which then sets 4.0). Basis-only callers that build no
wheel state: tests/test_cc_gates.py Parts G / C / L (`basis=25.0` into evaluate_call /
scan_calls / the CLI), tests/test_itm_cc.py (basis 7.00), tests/test_live_submit.py:247-262
(_submit_gate only).

## Q8 Types and comparison tolerance

Types:

- Put strike parsed from OCC: Decimal, stored as float. forgetrader_state.py:150 `        strike = Decimal(contract[-8:]) / Decimal(1000)` / :153 `    return float(strike), None`. report.py uses the same float (forgetrader/report.py:148 `        strike, why = fs._put_strike_basis(contract)`).
- Contract strike from the SDK: float. models.py:684 `    strike_price: float`; read raw at gates.py:214 `    strike = contract.strike_price`.
- cost_basis in state: JSON number, float when set by assignment (forgetrader_state.py:153; tests/test_cc_gates.py:78 `type(ns["wheel"]["cost_basis"]) is float`). The validators accept int or float, reject bool: forgetrader_state.py:160 `    if (isinstance(basis, bool) or not isinstance(basis, (int, float))`, gates.py:215-216, forgetrader/submit.py:175, forgetrader/report.py:161.
- cc_scan CLI `--basis`: str, parsed as Decimal, passed on as float (forgetrader/cc_scan.py:249 `        basis = Decimal(args.basis)`, :254 `    basis_f = float(basis)`).
- avg_entry_price: SDK str (models.py:91 `    avg_entry_price: str`), float or None after forgetrader_state.py:783 `_safe_float(p.avg_entry_price)`.
- Journal `orders.limit_price` REAL, `orders.symbol` TEXT (forgetrader_state.py:517, 520).

Tolerance: none in code. There is no `math.isclose`, epsilon or `abs(a - b) <` comparison in
non-test code (grep over forgetrader/, gates.py, forgetrader_state.py, screener.py,
wheel_dryrun.py: the only `abs(` is forgetrader/journal_report.py:494
`    if abs(shares) != 100 * abs(contracts):`, an exact test). Existing comparisons are exact:

- float equality: forgetrader/submit.py:175 `... or pb != basis:` (proposal basis vs wheel basis).
- Decimal via repr: gates.py:219, 221 `        floor_d = Decimal(repr(cost_basis)) * (1 + Decimal(repr(otm_above_basis_pct)) / 100)` / `        strike_pass = Decimal(repr(strike)) >= floor_d`; docstring gates.py:186-187 `The strike floor is compared in Decimal` / `so an exact boundary strike (25 * 1.10 = 27.50) is not lost to float`.
- Decimal of the OCC digits: forgetrader/submit.py:182 `    if Decimal(sym[-8:]) / Decimal(1000) < floor_d:`.
- Decimal via str, exact: forgetrader/journal_report.py:179 `        return Decimal(str(x))`, :413 `        return jd is None or bd is None or jd != bd`, :505 `    return price == Decimal(ev["symbol"][-8:]).scaleb(-3)` (share trade price vs put strike).
- 2-dp precision check (not a tolerance): forgetrader/submit.py:189 `        if not (lp > 0 and lp == lp.quantize(Decimal("0.01"))):`.
- The only cent-level comparison is in a doc, not code: docs/drills/RECOVERY_DRILL_B.md:169 and :283 compare `printf '%.2f'` / awk `%.2f` strings; :293 `cost_basis` to the cent (a whole-number basis may print as `48` or `48.0`).

## Doc vs code (reported, not fixed)

- docs/HANDOVER.md (5 Nov) NEXT item 8 lists a `--set-state fix`; the code has no `--set-state` (forgetrader_state.py:852-855; tests/test_state_cli.py:1). The handover is stale.
