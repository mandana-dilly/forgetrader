# Recovery drill, account B (funding criterion 5)

Brief wheel-prep-1125 T4 (milestone 14). Funding criterion 5: "One recovery drill: delete
state, run the runbook, `--dry-run` returns `noop:<STAGE>`" (docs/INSTRUCTIONS.md:275). Every
file:line is at base 4b04c86169e59efe29e1bb4a6bcca8a856c34617 (written at c20f652, re-verified). Simulated end to end, both
stages and the rollback, by `tests/test_recovery_drill.py` (fake broker, tempdir).

## Rules for this drill

- Run as **forge**, in `~/forgetrader-b` (`/home/forge/forgetrader-b`). Every block touches
  only B. Steps 4-6 read Alpaca through B's own `.env`: `credentials._ENV_PATH` is the `.env`
  beside the code that runs (credentials.py:7), so every python command starts with
  `cd ~/forgetrader-b`. Never run them from `~/forgetrader` (A's keys).
- **When:** AFTER the 1 Dec cycle has resolved (docs/prereg/B_CYCLE_2026-12-01.md) and B's
  wheel is FLAT, HOLDING, CSP_OPEN or CC_OPEN. Never inside B's 10:45 or 13:15 ET timer windows
  (deploy/b/install_b.py:70-73), and not 16:30-16:40 ET (B digest at 16:35,
  deploy/b/install_b.py:74-77, reads state.json). A weekday after 14:00 ET or any weekend
  time is clear.
  A CSP_OPEN drill (brief drill-csp-1202) only on a day BEFORE the contract's expiry date
  (`YYMMDD` in `contract_symbol`), never on or after expiry day until the next timer run has
  reconciled the put away (CSP_OPEN to HOLDING or FLAT): from expiry day on, the put's
  disappearance is a real transition (forgetrader_state.py:300-308), not a drill. Step 5d
  refuses on or after the expiry date.
  A CC_OPEN drill (brief drill-cc-1208) the same way: only on a day BEFORE the short call's
  expiry date (`YYMMDD` in `contract_symbol`), never on or after expiry day until the next
  timer run has reconciled the call away (CC_OPEN to HOLDING or FLAT): from expiry day on, the
  call's disappearance is a real transition (forgetrader_state.py:358-366), not a drill. Step
  5e refuses on or after the expiry date. CC_PENDING (an open call order, no fill yet) is not a
  drill stage: wait for the fill.
- One block per paste. Bracketed paste is on: read the block at the prompt, then Enter.
  Output goes to chat only, never back into the shell (docs/INSTRUCTIONS.md:92). Overwrites
  use `>|` (noclobber). Each block checks before it writes and chains the write with `&&`.
- **Do not paste step 5b's output back into a shell**: `--init` prints
  `wrote fresh FLAT state at /home/forge/forgetrader-b/state.json` (forgetrader_state.py:843).
  It printed the 2 Nov redirect shape until brief report-fixes (docs/INSTRUCTIONS.md:304;
  findings F7); the output-to-chat rule still holds.
- Any output that differs from "Expect" is a deviation: stop and run the **Rollback** block.

## Step 0: preconditions (read-only)

```bash
cd ~/forgetrader-b && TZ=America/New_York date && jq -r '.wheel.stage' state.json && jq '{wheel, last_run}' state.json && systemctl --user --no-pager list-timers forgetrader-b-run.timer
```

Expect: ET time outside the windows above; stage `FLAT`, `HOLDING`, `CSP_OPEN` or `CC_OPEN`
(CSP_OPEN only before the put's expiry date, CC_OPEN only before the call's expiry date, see
When; any other stage, CC_PENDING included: do not run the drill today);
`last_run.outcome` a `live:` noop or transition (no `HALT`); the
timer listed with its next run.

## Step 1: stop B's timer

```bash
systemctl --user stop forgetrader-b-run.timer; systemctl --user is-active forgetrader-b-run.timer forgetrader-b-run.service; systemctl --user --no-pager list-timers forgetrader-b-run.timer
```

Expect: `inactive` twice (timer stopped, no run in progress); list-timers shows no
`forgetrader-b-run.timer` row (without `--all` it lists active timers only: systemd
behaviour, UNVERIFIED on this host). INSTRUCTIONS step 1 names
`forgetrader-dryrun.timer` (docs/INSTRUCTIONS.md:207); B's unit is `forgetrader-b-run.timer`
(deploy/b/install_b.py:10, docs/HALT_RUNBOOK.md:42-44) (findings F8).

## Step 2: timestamped copies of state.json and journal.db

```bash
cd ~/forgetrader-b && D=~/drill-b-$(date -u +%Y%m%dT%H%M%SZ) && mkdir "$D" && cp -p state.json journal.db "$D"/ && jq -r '.wheel.stage' "$D"/state.json >| "$D"/STAGE && sha256sum state.json journal.db && (cd "$D" && sha256sum state.json journal.db) && cat "$D"/STAGE && echo "drill dir $D"
```

Expect: two pairs of identical sha256 lines (live file vs copy), the stage (`FLAT`,
`HOLDING`, `CSP_OPEN` or `CC_OPEN`), the drill dir path. Nothing writes journal.db while the timer is stopped, so the
copy is consistent. Every later block finds the copy with `ls -1d ~/drill-b-* | tail -1`.

## Step 3: delete state.json

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && cmp state.json "$D"/state.json && rm state.json; ls -l state.json; echo "ls exit=$?"
```

Expect: `ls: cannot access 'state.json': No such file or directory` and `ls exit=2`. (`cmp`
prints nothing when the copy matches; on a mismatch nothing is deleted.)

## Step 4: the dry-run must HALT:state_missing (exit 4)

```bash
cd ~/forgetrader-b && .venv/bin/python -m forgetrader.run --dry-run; echo exit=$?
```

Expect, exactly (forgetrader_state.py:36-37 puts state.json beside the module):

```text
ALERT: HALT state_missing | /home/forge/forgetrader-b/state.json absent; run --init deliberately
HALT state_missing: /home/forge/forgetrader-b/state.json absent; run --init deliberately
exit=4
```

- Line 1 is stdout from `fs.alert_stub` (run.py:251-252, forgetrader_state.py:605-607);
  line 2 is stderr (run.py:254-255); exit 4 (run.py:257).
- State is loaded first (run.py:247-249), so nothing else runs: no instance check, no
  credentials, no broker read, no state written (run.py:244-246). One Telegram message
  `[forgetrader-b] dryrun:HALT:state_missing stage=None ticker=None` (run.py:256, 149-161;
  alerts.py:58-59, 66).

```bash
cd ~/forgetrader-b && ls -l state.json; echo "ls exit=$?"; sqlite3 -readonly journal.db "SELECT ts, outcome FROM runs ORDER BY rowid DESC LIMIT 1;"
```

Expect: `ls exit=2` (no state created) and one row `TS|dryrun:HALT:state_missing`, TS in
host UTC, not the broker clock (pre-clock outcome, run.py:88, 250, 253).

## Step 5: rebuild by the runbook (docs/INSTRUCTIONS.md:205-213)

Runbook step 2 (find the destroyer) is known here: the drill deleted it. Step 3 (prefer a
backup) is deliberately skipped: the drill proves the hand rebuild. The copy in `$D` is the
rollback, and the reference the rebuild is checked against.

### 5a: broker truth first (runbook step 4, docs/INSTRUCTIONS.md:210, verbatim)

```bash
cd ~/forgetrader-b && .venv/bin/python -c "import forgetrader_state as fs, json; f=fs.read_broker_financials(); print(json.dumps({k:f[k] for k in ('positions','open_orders')}, indent=2, default=str))"; cat "$(ls -1d ~/drill-b-* | tail -1)"/STAGE
```

Expect (keys from forgetrader_state.py:779-798): `"open_orders": []` in both cases, and
- FLAT: `"positions": []`
- HOLDING: `"positions"` one entry with `"symbol": "BAC"`, `"qty": 100`.
- CSP_OPEN: `"positions"` one entry, the short put: `"symbol": "TICKERyymmddP........"`,
  `"qty": -1`.
- CC_OPEN: `"positions"` exactly two entries, in any order: the shares, `"symbol": "TICKER"`,
  `"qty": 100`, and the short call on the same ticker, `"symbol": "TICKERyymmddC........"`,
  `"qty": -1`. An open call order in `"open_orders"` is CC_PENDING, not CC_OPEN: Rollback.

`qty` prints as a JSON number (`-1`, `100`), never quoted: the SDK's position qty is a
string, and read_broker_financials converts it with `_safe_int` = `int(float(qty))`
(forgetrader_state.py:421-425, 782, at base 3ec35ed1c0100fd1e985cad30cd91ccd8a41c506); the
engine's snapshot check refuses any qty that is not an int (forgetrader_state.py:677-678). A
quoted `"-1"` means the code running in `~/forgetrader-b` is not the reviewed code: stop,
Rollback.

Map it with runbook step 5 (docs/INSTRUCTIONS.md:211): nothing -> FLAT; 100 shares, no call ->
HOLDING; short put, no shares -> CSP_OPEN; 100 shares + short call -> CC_OPEN. The mapped stage must equal the STAGE file printed last. Anything else: Rollback.

### 5b: --init (both stages)

```bash
cd ~/forgetrader-b && .venv/bin/python forgetrader_state.py --init; echo exit=$?
```

Expect, exactly (forgetrader_state.py:815-844):

```text
broker facts read OK (equity/cash/options_bp/positions populated)
wrote fresh FLAT state at /home/forge/forgetrader-b/state.json
exit=0
```

`REFUSE: ... exists` with exit 3 means state.json is back (forgetrader_state.py:816-819):
stop. `WARN: broker read failed` (forgetrader_state.py:824-826) means a FLAT state with null
money was written: Rollback. `--init` journals one runs row `init` and one decision `init`
(forgetrader_state.py:837-841). The state is FLAT with the broker's money and positions
(forgetrader_state.py:828-835); for FLAT, the rebuild is done: go to step 6.

### 5c: HOLDING only, set the wheel (runbook step 6, jq to a temp file in the same dir)

The HOLDING wheel keeps only stage, ticker and cost_basis (forgetrader_state.py:210-214, the
allowlist every transition into HOLDING applies). cost_basis is the assigned put's strike
(forgetrader_state.py:197-204): the block takes it from the copy and refuses unless it equals
the strike of the last put B sold, from B's own journal.

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && [ "$(cat "$D"/STAGE)" = HOLDING ] && [ "$(jq -r '.wheel.stage' state.json)" = FLAT ] && B=$(jq '.wheel.cost_basis' "$D"/state.json) && T=$(jq -r '.wheel.ticker' "$D"/state.json) && P=$(sqlite3 -readonly journal.db "SELECT symbol FROM orders WHERE side = 'sell' AND substr(symbol, -9, 1) = 'P' ORDER BY rowid DESC LIMIT 1;") && echo "copy ticker=$T cost_basis=$B last put=$P" && [ "$T" = BAC ] && [ "$(printf '%.2f' "$B")" = "$(printf '%s' "$P" | awk '{printf "%.2f", substr($0, length($0) - 7) / 1000}')" ] && jq --arg t "$T" --argjson b "$B" '.wheel.stage = "HOLDING" | .wheel.ticker = $t | .wheel.cost_basis = $b' state.json >| state.json.drill.tmp && chmod --reference=state.json state.json.drill.tmp && mv state.json.drill.tmp state.json && jq '.wheel' state.json
```

Expect: the `copy ticker=BAC cost_basis=N last put=BAC...P...` line, then the wheel:
`"stage": "HOLDING"`, `"ticker": "BAC"`, `"cost_basis": N`, every other key (`intent`,
`contract_symbol`, `strike`, `expiry`, `opened_at`, `client_order_id`) `null`
(forgetrader_state.py:454-464). No wheel printed = a check failed and nothing was written:
Rollback. A whole-number basis may print as `48` or `48.0`; both pass the basis check
(forgetrader_state.py:156-164).

### 5d: CSP_OPEN only, set the wheel from broker and journal (brief drill-csp-1202)

File:line in 5d is at base 3ec35ed1c0100fd1e985cad30cd91ccd8a41c506 (no .py file changed since
485c63fdd056e78672ba9d02eb6084d4cdcc6473; brief drill-qty-1203 re-checked them). At CSP_OPEN step 2
prints `CSP_OPEN` as the stage, and step 5a shows `"open_orders": []` and `"positions"` one
entry: the short put, `"qty": -1` (a JSON number, see 5a), no shares. Map it: a short put and no shares is CSP_OPEN
(the only noop at CSP_OPEN, forgetrader_state.py:295-299). 5b runs unchanged (FLAT state with
the put in `positions`); this block then sets the wheel.

What the dry-run reads at CSP_OPEN: `stage`; `ticker` (the shares count, and any other
position is a HALT, forgetrader_state.py:662, 679-687); `contract_symbol` (the short put
must match it at qty -1, else `HALT:snapshot unexpected position`, forgetrader_state.py:663,
681-701; its expiry and strike are read again when the put goes, forgetrader_state.py:197-204,
304-305). `client_order_id` is read only at the PENDING stages (run.py:259-260,
forgetrader_state.py:666-670). The engine's own CSP_OPEN wheel is the one place_csp wrote
(submit.py:85-91) with `client_order_id` cleared at the fill (forgetrader_state.py:206-207),
so the values the block sets and where each comes from:

- `contract_symbol`: the broker's one position, a short put (qty -1, OCC symbol, right P),
  read through B's `.env` as 5a does.
- `ticker`: that symbol minus its 15-character OCC tail (YYMMDD, P, 8 strike digits; the
  same split as submit.py:28, 53).
- `opened_at`: the `ts` of B's journal `orders` rows for that symbol; place_csp writes both
  rows with `ts` = the `opened_at` it sets (submit.py:89, 106-115). Read-only query.
- `stage` = `CSP_OPEN`; `cost_basis`, `intent`, `strike`, `expiry`, `client_order_id` stay
  `null` from 5b (submit.py:90-91, forgetrader_state.py:206-207, 454-464).

The put check compares `float(p[0]['qty']) == -1`, the engine's own conversion
(`_safe_int` is `int(float(qty))`, forgetrader_state.py:421-425, 782), so it holds whether
qty reaches the expression as the int read_broker_financials returns or as the SDK's string.

The block prints every value first, then refuses unless the broker's put equals the last put
B sold in its journal, ticker and put equal the copy's, and today (ET) is before the put's
expiry date. Only then the jq write to a temp file in the same dir, `chmod --reference`, `mv`.

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && [ "$(cat "$D"/STAGE)" = CSP_OPEN ] && [ "$(jq -r '.wheel.stage' state.json)" = FLAT ] && C=$(.venv/bin/python -c "import re, forgetrader_state as fs; f=fs.read_broker_financials(); p=f['positions']; print(p[0]['symbol'] if len(p) == 1 and float(p[0]['qty']) == -1 and not f['open_orders'] and re.fullmatch('[A-Z]{1,6}[0-9]{6}P[0-9]{8}', p[0]['symbol']) else '')") && T=${C%???????????????} && P=$(sqlite3 -readonly journal.db "SELECT symbol FROM orders WHERE side = 'sell' AND substr(symbol, -9, 1) = 'P' ORDER BY rowid DESC LIMIT 1;") && O=$(sqlite3 -readonly journal.db "SELECT ts FROM orders WHERE symbol = '$C' AND side = 'sell' ORDER BY rowid DESC LIMIT 1;") && echo "broker put=$C ticker=$T last put=$P opened_at=$O today_et=$(TZ=America/New_York date +%y%m%d)" && [ -n "$C" ] && [ -n "$T" ] && [ -n "$O" ] && [ "$C" = "$P" ] && [ "$C" = "$(jq -r '.wheel.contract_symbol' "$D"/state.json)" ] && [ "$T" = "$(jq -r '.wheel.ticker' "$D"/state.json)" ] && [ "$(TZ=America/New_York date +%y%m%d)" \< "${C: -15:6}" ] && jq --arg c "$C" --arg t "$T" --arg o "$O" '.wheel.stage = "CSP_OPEN" | .wheel.ticker = $t | .wheel.contract_symbol = $c | .wheel.opened_at = $o' state.json >| state.json.drill.tmp && chmod --reference=state.json state.json.drill.tmp && mv state.json.drill.tmp state.json && jq '.wheel' state.json
```

Expect: the `broker put=TICKERyymmddP........ ticker=TICKER last put=` (the same symbol)
`opened_at=TS today_et=yymmdd` line, then the wheel: `"stage": "CSP_OPEN"`, `"ticker"`,
`"contract_symbol"` and `"opened_at"` as printed, every other key (`cost_basis`, `intent`,
`strike`, `expiry`, `client_order_id`) `null`. No wheel printed = a check failed and nothing
was written: Rollback. Then step 6. At CSP_OPEN the dry-run does not scan (run.py:363, 435),
so its last stdout line is the RUN OK line alone, and the pass is:

- CSP_OPEN: `RUN OK  stage=CSP_OPEN  action=noop:CSP_OPEN stable  state: /home/forge/forgetrader-b/state.json`
  (run.py:522-523), exit 0; step 6's second block prints `dryrun:noop:CSP_OPEN stable` then
  `WHEEL_MATCHES_COPY`.

A wrong or missing `contract_symbol` does not give that noop: the short put is then an
unexpected position, `HALT:snapshot unexpected position SYMBOL qty -1`, exit 4
(forgetrader_state.py:686-687, run.py:334-342): Rollback.

### 5e: CC_OPEN only, set the wheel from broker, journal and copy (brief drill-cc-1208)

File:line in 5e is at base f6726f261b005247e834aec2d2343a66e772a6c5 (no .py file changed since
3ec35ed1c0100fd1e985cad30cd91ccd8a41c506). At CC_OPEN step 2 prints `CC_OPEN` as the stage,
and step 5a shows `"open_orders": []` and `"positions"` exactly two entries: 100 shares of the
ticker and the short call on it, `"qty": -1`. Map it: 100 shares and a short call is CC_OPEN
(the only noop at CC_OPEN, forgetrader_state.py:353-356). 5b runs unchanged (FLAT state with
both positions in `positions`); this block then sets the wheel.

The engine's own CC_OPEN wheel: the HOLDING allowlist leaves `stage`, `ticker`, `cost_basis`
and every other key `null` (forgetrader_state.py:210-214); place_cc keeps ticker and cost_basis
and sets `contract_symbol`, `client_order_id`, `opened_at` (its as_of_ts) and `strike` /
`expiry` `null` (submit.py:216-221); the fill clears `client_order_id`
(forgetrader_state.py:64, 206-207). Nothing else writes the wheel at CC_PENDING or CC_OPEN.

What the dry-run reads at CC_OPEN: `stage`; `ticker` (the shares count, any other position is
a HALT, forgetrader_state.py:662, 679-687); `contract_symbol` (the short call must match it at
qty -1, else `HALT:snapshot unexpected position`, forgetrader_state.py:663, 681-701; its expiry
and right are read again when the call goes with 100 shares left, forgetrader_state.py:361-366).
reconcile at CC_OPEN compares only shares (exactly 100) and the call's presence
(forgetrader_state.py:353-370); run.py scans only at FLAT and HOLDING stable (run.py:363, 435).
**Nothing compares `cost_basis` with the broker or the journal at CC_OPEN**: the engine carries
it untouched. It is read next when the call expires with the shares kept: the transition into
HOLDING keeps it (forgetrader_state.py:210-214) and checks only that it is a number above 0
(forgetrader_state.py:156-176, 366), then it anchors the next call's strike floor (run.py:435-440,
submit.py:159-183). So this block is the only check on it, and step 6's `WHEEL_MATCHES_COPY`
the second. Called away (no shares, no call) resets the wheel to FLAT and drops it
(forgetrader_state.py:208-209, 359-360).

The values the block sets and where each comes from:

- `contract_symbol`: the broker's one short call (qty -1, OCC symbol, right C), read through B's
  `.env` as 5a does; the program prints `NONE` unless that call is the only option position,
  every position is that call or shares of its ticker, and there are no open orders.
- shares (checked, not written): the broker's qty for the call's ticker, which must be exactly
  `100` (printed `NONE` when there are no shares).
- `ticker`: the call symbol minus its 15-character OCC tail (as 5d).
- `opened_at`: the `ts` of B's journal `orders` rows for that symbol, side sell; place_cc writes
  both rows with `ts` = the `opened_at` it sets (submit.py:219, 236-245). Read-only query.
- `cost_basis`: from the copy, and only if it equals the strike of the last put B sold, from B's
  own journal (as 5c; the assigned put's strike, forgetrader_state.py:197-204).
- `stage` = `CC_OPEN`; `intent`, `strike`, `expiry`, `client_order_id` stay `null` from 5b
  (submit.py:220-221, forgetrader_state.py:206-207, 454-464).

The block prints every value first, then refuses unless the call and ticker equal the copy's,
the shares are exactly 100, the call's opened_at is in the journal, the copy's cost_basis equals
the last put's strike, and today (ET) is before the call's expiry date. Only then the jq write
to a temp file in the same dir, `chmod --reference`, `mv`.

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && [ "$(cat "$D"/STAGE)" = CC_OPEN ] && [ "$(jq -r '.wheel.stage' state.json)" = FLAT ] && X=$(.venv/bin/python -c "import re, forgetrader_state as fs; f=fs.read_broker_financials(); p=f['positions']; c=[x['symbol'] for x in p if re.fullmatch('[A-Z]{1,6}[0-9]{6}C[0-9]{8}', x['symbol']) and float(x['qty']) == -1]; t=c[0][:-15] if len(c) == 1 else None; s=[x['qty'] for x in p if x['symbol'] == t]; ok=bool(t) and not f['open_orders'] and all(x['symbol'] in (c[0], t) for x in p); print((c[0] if ok else 'NONE') + ' ' + ('%g' % float(s[0]) if ok and len(s) == 1 else 'NONE'))") && C=${X% *} && S=${X#* } && T=${C%???????????????} && E=${C: -15:6} && N=$(TZ=America/New_York date +%y%m%d) && B=$(jq '.wheel.cost_basis' "$D"/state.json) && BK=$(printf '%s' "$B" | awk '{printf "%.2f", $0}') && P=$(sqlite3 -readonly journal.db "SELECT symbol FROM orders WHERE side = 'sell' AND substr(symbol, -9, 1) = 'P' ORDER BY rowid DESC LIMIT 1;") && K=$(printf '%s' "$P" | awk '{printf "%.2f", substr($0, length($0) - 7) / 1000}') && O=$(sqlite3 -readonly journal.db "SELECT ts FROM orders WHERE symbol = '$C' AND side = 'sell' ORDER BY rowid DESC LIMIT 1;") && echo "broker call=$C shares=$S ticker=$T last put=$P strike=$K copy cost_basis=$B opened_at=$O today_et=$N expiry=$E" && [ "$C" = "$(jq -r '.wheel.contract_symbol' "$D"/state.json)" ] && [ "$T" = "$(jq -r '.wheel.ticker' "$D"/state.json)" ] && [ "$S" = 100 ] && [ -n "$O" ] && [ "$BK" = "$K" ] && [ "$N" \< "$E" ] && jq --arg c "$C" --arg t "$T" --arg o "$O" --argjson b "$B" '.wheel.stage = "CC_OPEN" | .wheel.ticker = $t | .wheel.contract_symbol = $c | .wheel.opened_at = $o | .wheel.cost_basis = $b' state.json >| state.json.drill.tmp && chmod --reference=state.json state.json.drill.tmp && mv state.json.drill.tmp state.json && jq '.wheel' state.json
```

Expect: the `broker call=TICKERyymmddC........ shares=100 ticker=TICKER last put=TICKERyymmddP........
strike=N.NN copy cost_basis=N opened_at=TS today_et=yymmdd expiry=yymmdd` line (one line), then
the wheel: `"stage": "CC_OPEN"`, `"ticker"`, `"contract_symbol"`, `"opened_at"` and
`"cost_basis"` as printed, every other key (`intent`, `strike`, `expiry`, `client_order_id`)
`null`. No wheel printed = a check failed and nothing was written: Rollback. The printed line
shows which value failed: `call=NONE` (no single short call, another position, or an open
order), `shares=` not `100`, an empty `opened_at`, `strike` not equal to the copy's
`cost_basis` to the cent (a whole-number basis may print as `48` or `48.0`), or `today_et` not
before `expiry`. Then step 6. At CC_OPEN the dry-run does not scan (run.py:363, 435), so its
last stdout line is the RUN OK line alone, and the pass is:

- CC_OPEN: `RUN OK  stage=CC_OPEN  action=noop:CC_OPEN stable  state: /home/forge/forgetrader-b/state.json`
  (run.py:522-523), exit 0; step 6's second block prints `dryrun:noop:CC_OPEN stable` then
  `WHEEL_MATCHES_COPY`.

A wrong or missing `contract_symbol` does not give that noop: the short call is then an
unexpected position, `HALT:snapshot unexpected position SYMBOL qty -1`, exit 4
(forgetrader_state.py:686-687, run.py:334-342): Rollback. A wrong `cost_basis` DOES give the
noop (see above): only this block's check and `WHEEL_MATCHES_COPY` catch it.

## Step 6: the dry-run must return noop:STAGE (exit 0)

```bash
cd ~/forgetrader-b && .venv/bin/python -m forgetrader.run --dry-run; echo exit=$?
```

Expect: exit 0 and, as the last stdout lines (run.py:399-400, 478-479, 522-523):

- FLAT: `SCAN propose_csp` or `SCAN all_rejected`, a detail line, then
  `RUN OK  stage=FLAT  action=noop:FLAT stable  state: /home/forge/forgetrader-b/state.json`
- HOLDING: `SCAN propose_cc`, `SCAN cc_rejected:REASON` or `SCAN cc_all_rejected`, a detail
  line, then
  `RUN OK  stage=HOLDING  action=noop:HOLDING stable  state: /home/forge/forgetrader-b/state.json`
- CSP_OPEN: no scan; the RUN OK line alone (see 5d)
  `RUN OK  stage=CSP_OPEN  action=noop:CSP_OPEN stable  state: /home/forge/forgetrader-b/state.json`
- CC_OPEN: no scan; the RUN OK line alone (see 5e)
  `RUN OK  stage=CC_OPEN  action=noop:CC_OPEN stable  state: /home/forge/forgetrader-b/state.json`

A dry-run never submits (run.py:192-193, 403, 482). Any `HALT` = the rebuilt state is wrong
(runbook step 7, docs/INSTRUCTIONS.md:213): Rollback, never force past it.

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && jq -r '.last_run.outcome' state.json && diff <(jq -S '.wheel' "$D"/state.json) <(jq -S '.wheel' state.json) && echo WHEEL_MATCHES_COPY
```

Expect: `dryrun:noop:FLAT stable`, `dryrun:noop:HOLDING stable`,
`dryrun:noop:CSP_OPEN stable` or `dryrun:noop:CC_OPEN stable` (run.py:360, 517), then
`WHEEL_MATCHES_COPY` (the rebuild reproduced the wheel the engine had written). This is the
funding-5 pass line.

## Step 7: restore the timer

```bash
systemctl --user start forgetrader-b-run.timer && systemctl --user is-active forgetrader-b-run.timer && systemctl --user --no-pager list-timers forgetrader-b-run.timer
```

Expect: `active` and the next run at B's next weekday 10:45 or 13:15 ET
(deploy/b/install_b.py:70-73).

## Rollback (any deviation, at any step)

Leave the timer stopped. Put the copy back through a temp file in the same dir, prove it is
byte-identical, then confirm with a dry-run:

```bash
cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && cp -p "$D"/state.json state.json.rollback.tmp && mv state.json.rollback.tmp state.json && cmp state.json "$D"/state.json && echo RESTORED && .venv/bin/python -m forgetrader.run --dry-run; echo exit=$?
```

Expect: `RESTORED`, then exit 0 with `RUN OK  stage=STAGE  action=noop:STAGE stable ...` for
the stage in `$D/STAGE`. Then Step 7. If this dry-run HALTs too, the broker moved during the
drill: keep the timer stopped and use docs/HALT_RUNBOOK.md for that class.

journal.db is NOT restored: it is append-only and never recreated (docs/INSTRUCTIONS.md:195);
the drill's rows (`dryrun:HALT:state_missing`, `init`, the dry-runs) stay as the drill's
evidence, and the copy in `$D` stays as a backup. The D19 morning review will list the
drill's `dryrun:HALT:state_missing` row; it was deliberately injected (funding criterion 2,
docs/INSTRUCTIONS.md:272).

## What the simulation proves (tests/test_recovery_drill.py)

For FLAT and HOLDING, in a tempdir named `forgetrader-b` with the FakeBroker: copies equal;
`--init` refuses over an existing state (exit 3, file untouched); after deletion the dry-run
exits 4 with the exact stderr line above, one `dryrun:HALT:state_missing` row, no state file,
no broker call, alert text `dryrun:HALT:state_missing stage=None ticker=None`; the real
`--init` exits 0 with the exact two stdout lines above, the broker's money and positions, and
`init` journal rows; the step 5c edit; the dry-run exits 0 with `dryrun:noop:STAGE stable`,
the RUN OK line, the stage's scan, one clock read and no submit; the rebuilt wheel equals the
copy. Rollback case: a rebuild left at FLAT while the broker holds 100 BAC HALTs with
`dryrun:HALT:snapshot unexpected position BAC qty 100` (exit 4); restoring the copy gives
`dryrun:noop:HOLDING stable`. Not simulated: systemctl, jq, sqlite3 and the shell checks
(they run only on Baxman's terminal).

CSP_OPEN (brief drill-csp-1202): seeded with the short put `BAC261218P00047000` (no shares,
clock 2 Dec) and place_csp's two `orders` rows; the same steps 2-5b, then step 5d's values
taken by the `python -c` program and the two `sqlite3` queries extracted from the 5d block
of this file at test time (no copy in the test, brief drill-qty-1203), the program run
through the FakeBroker (which hands qty over as the SDK's string) and the SQL on a read-only
journal connection, the doc's checks, the four-field write with the mode kept; the dry-run
exits 0 with `dryrun:noop:CSP_OPEN stable`, the RUN OK line last, no scan, one clock read and
no submit; the rebuilt wheel equals the copy. Negatives, same rebuild then `contract_symbol`
wrong (`BAC261218P00046000`) or the key removed: neither gives the noop; both exit 4 with
`dryrun:HALT:snapshot unexpected position BAC261218P00047000 qty -1`, wheel unchanged.

CC_OPEN (brief drill-cc-1208): seeded with 100 BAC and the short call `BAC261218C00050000`
(clock 9 Dec), the assigned put's two `orders` rows (`BAC261204P00048000`, strike 48 = the
copy's cost_basis) and place_cc's two rows for the call; the same steps 2-5b, then step 5e's
WHOLE bash block, extracted from this file at test time and run by bash (HOME the tempdir,
`.venv/bin/python` a shim that runs the block's program against the FakeBroker, `date` a shim
that answers only `TZ=America/New_York date +%y%m%d` with the pinned fixture date; jq,
sqlite3, awk the host's); the five-field write with the mode kept; the dry-run exits 0 with
`dryrun:noop:CC_OPEN stable`, the RUN OK line last, no scan, one clock read and no submit; the
rebuilt wheel equals the copy. Negatives: N3 `contract_symbol` wrong after the rebuild exits 4
with `dryrun:HALT:snapshot unexpected position BAC261218C00050000 qty -1`; 5e refuses, writing
nothing, when the copy's cost_basis is not the last put's strike (N4), when the broker holds
the call and no shares (N6), and on the call's expiry date (N7). N5: a wrong cost_basis
(46.0) written past 5e gives `dryrun:noop:CC_OPEN stable` and is kept; at the call's expiry it
moves into HOLDING as the basis. N5n: a null cost_basis also gives the noop, and HALTs
`holding_basis_invalid cost_basis=None` at expiry.
