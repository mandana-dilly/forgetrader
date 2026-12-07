"""Recovery drill simulation for account B (brief wheel-prep-1125 T4,
milestone 14, funding criterion 5). Never the network, never a key, never a
live file: every account dir is a mkdtemp dir named forgetrader-b.

docs/drills/RECOVERY_DRILL_B.md is the paste-ready drill. This suite walks
the same steps in a tempdir against the file-backed FakeBroker of
tests/test_forced_paths.py (fp.engine_env: real fs paths re-pointed, fake
credentials and clients, alerts / alert_stub to files), with
FORGE_INSTANCE=b, for BOTH post-1-Dec stages:

  D1 FLAT     (CC_OPEN called away: wheel fresh, broker holds nothing)
  D2 HOLDING  (CC expired: wheel HOLDING BAC basis 48.00, broker 100 BAC)
  D3 CSP_OPEN (brief drill-csp-1202: short put BAC261218P00047000, no
              shares, a day before expiry)

Each drill, in order (steps numbered as in the doc):
  2  timestamped copies of state.json and journal.db, sha256 equal
  3a --init refuses while state.json exists (exit 3, file untouched)
  3  delete state.json
  4  --dry-run: exit 4, HALT:state_missing, exact stdout / stderr lines,
     one runs row dryrun:HALT:state_missing, no state.json created, no
     clock or broker read, one alert
  5  real `forgetrader_state.py --init` (main(["--init"])) against the
     FakeBroker: exit 0, exact stdout, FLAT state with broker positions,
     journal rows init / init; for HOLDING the jq edit of the doc (stage,
     ticker, cost_basis from the copy) written to a temp file in the same
     dir, then renamed over
  6  --dry-run: exit 0, dryrun:noop:<STAGE> stable, RUN OK line, the scan
     for that stage ran, zero submit_order calls; the rebuilt wheel equals
     the copied wheel
  R  rollback: a wrong rebuild (FLAT while the broker holds 100 BAC) HALTs
     (snapshot, exit 4); restoring the copy makes the dry-run noop again

CSP_OPEN (doc step 5d): the values come from the FakeBroker through the
doc's own `python -c` program and from read-only journal queries with the
doc's SQL, never from the copy; the copy is only compared. Program, SQL and
the OCC tail length are EXTRACTED from the 5d bash block of
docs/drills/RECOVERY_DRILL_B.md at run time (brief drill-qty-1203): the test
holds no copy, so doc and test cannot drift. The FakeBroker hands qty over as
the SDK's string ('-1'); read_broker_financials converts it with _safe_int
(forgetrader_state.py:421-425, 782). The CSP_OPEN drill prints both types.
N1 / N2: the same rebuild with contract_symbol wrong / missing must NOT give
noop:CSP_OPEN stable (observed: HALT:snapshot unexpected position, exit 4).

CC_OPEN (doc step 5e, brief drill-cc-1208): the WHOLE 5e bash block is
extracted from the doc and run by bash (never -x) in the tempdir: HOME is the
tempdir's parent (so ~/forgetrader-b and ~/drill-b-* resolve there), the
account dir's .venv/bin/python is a shim that runs the doc's -c program in
this file's --py-shim child against the FakeBroker (fp.engine_env), and
`date` is a PATH shim that answers only TZ=America/New_York date +%y%m%d with
the pinned fixture date (never the real clock). jq, sqlite3 and awk are the
host's. So the doc's own checks decide, and a doc mutation bites here.
  D-CC_OPEN  100 BAC + short call BAC261218C00050000, clock 9 Dec, copy basis
             48.0 = last put BAC261204P00048000's strike: 5e writes the
             five-field wheel (mode kept), dry-run noop:CC_OPEN stable, wheel
             equals the copy
  N3  rebuild, then contract_symbol wrong: HALT:snapshot unexpected position
      CALL qty -1, exit 4
  N4  copy's cost_basis 47.0 (last put strike 48): 5e refuses, nothing written
  N5  rebuild, then cost_basis 46.0 written past 5e: the ENGINE gives
      noop:CC_OPEN stable (nothing compares cost_basis at CC_OPEN), keeps 46.0;
      at the call's expiry with 100 shares it moves to HOLDING with 46.0
  N5n the same with cost_basis null: noop at CC_OPEN; at expiry
      HALT:holding_basis_invalid cost_basis=None, exit 4
  N6  broker holds the call and 0 shares: 5e refuses (shares=NONE)
  N7  today ET is the call's expiry date: 5e refuses
"""
import subprocess
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import types
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)

import test_forced_paths as fp  # noqa: E402  (imports test_run_stages: FORGE_INSTANCE=a)

os.environ["FORGE_INSTANCE"] = "b"  # account B

import alpaca.trading.client as _alp_trading  # noqa: E402
import forgetrader_state as fs  # noqa: E402
import wheel_dryrun  # noqa: E402
from forgetrader import cc_scan as _cc_scan_mod  # noqa: E402
from forgetrader.run import run  # noqa: E402

_REAL_STATE = Path(fs.STATE_PATH)
_REAL_JOURNAL = Path(fs.JOURNAL_PATH)
_REAL_SCANS = Path(fs.SCANS_DIR)

UTC = timezone.utc
CLOCK = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)  # after 1 Dec, outside B's timer minutes
BASIS = 48.0
MONEY = {"equity": 5100.0, "cash": 300.0, "options_buying_power": 300.0}
FRESH_WHEEL = {"stage": "FLAT", "ticker": None, "cost_basis": None, "intent": None,
               "contract_symbol": None, "strike": None, "expiry": None,
               "opened_at": None, "client_order_id": None}
PUT = "BAC261218P00047000"  # expiry 2026-12-18, after CLOCK's ET date
OPENED = "2026-11-30T15:00:00+00:00"  # place_csp's as_of_ts: opened_at and both orders ts
STAGES = {
    "FLAT": {"wheel": FRESH_WHEEL, "positions": []},
    "HOLDING": {"wheel": dict(FRESH_WHEEL, stage="HOLDING", ticker="BAC", cost_basis=BASIS),
                "positions": [["BAC", 100]]},
    "CSP_OPEN": {"wheel": dict(FRESH_WHEEL, stage="CSP_OPEN", ticker="BAC",
                               contract_symbol=PUT, opened_at=OPENED),
                 "positions": [[PUT, -1]]},
}
CC_CLOCK = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)  # Wed 9 Dec 15:00 ET, after CC_PENDING 8 Dec
CALL = "BAC261218C00050000"  # expiry 2026-12-18, strike 50
LAST_PUT = "BAC261204P00048000"  # the assigned put: strike 48 = BASIS
PUT_OPENED = "2026-11-30T15:00:00+00:00"
CC_OPENED = "2026-12-08T15:00:00+00:00"  # place_cc's as_of_ts: opened_at and both orders ts
CC_WHEEL = dict(FRESH_WHEEL, stage="CC_OPEN", ticker="BAC", cost_basis=BASIS,
                contract_symbol=CALL, opened_at=CC_OPENED)
STAGES["CC_OPEN"] = {"wheel": CC_WHEEL, "positions": [["BAC", 100], [CALL, -1]],
                     "clock": CC_CLOCK}
DOC = Path(ROOT) / "docs" / "drills" / "RECOVERY_DRILL_B.md"

t = fp.trs.T()


def doc_5d():
    """Extract step 5d's pieces from the doc's one bash block under '### 5d:'.
    Returns {"prog", "last_put_sql", "opened_sql", "tail"}; raises ValueError
    naming the piece not found exactly once. Inside bash double quotes the
    program and SQL pass literally only without $, backtick and backslash;
    the only expansion allowed is the opened_at SQL's one $C."""
    text = DOC.read_text()
    sec = re.findall(r"^### 5d:.*?(?=^##)", text, re.S | re.M)
    if len(sec) != 1:
        raise ValueError(f"doc 5d sections: {len(sec)}")
    blocks = re.findall(r"^```bash\n(.*?)\n```", sec[0], re.S | re.M)
    if len(blocks) != 1:
        raise ValueError(f"doc 5d bash blocks: {len(blocks)}")
    b = blocks[0]
    progs = re.findall(r'C=\$\(\.venv/bin/python -c "([^"]*)"\)', b)
    sqls = re.findall(r'\$\(sqlite3 -readonly journal\.db "([^"]*)"\)', b)
    tails = re.findall(r"T=\$\{C%(\?+)\}", b)
    if len(progs) != 1 or len(sqls) != 2 or len(tails) != 1:
        raise ValueError(f"doc 5d pieces: python {len(progs)} sqlite3 {len(sqls)} tail {len(tails)}")
    for piece in (progs[0], sqls[0], sqls[1].replace("$C", "", 1)):
        if any(ch in piece for ch in "$`\\"):
            raise ValueError(f"doc 5d piece has a shell expansion: {piece!r}")
    if sqls[1].count("$C") != 1:
        raise ValueError(f"doc 5d opened_at SQL without one $C: {sqls[1]!r}")
    return {"prog": progs[0], "last_put_sql": sqls[0], "opened_sql": sqls[1],
            "tail": len(tails[0])}


def _sha(p):
    p = Path(p)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


class CountingBroker(fp.FakeBroker):
    CALLS = []

    def get_clock(self):
        CountingBroker.CALLS.append("get_clock")
        return super().get_clock()

    def get_account(self):
        CountingBroker.CALLS.append("get_account")
        return super().get_account()

    def submit_order(self, req):
        CountingBroker.CALLS.append("submit_order")
        raise AssertionError("TRIPWIRE: submit_order in a recovery drill")


def _scans(d):
    def flat(*a, **k):
        fp._log(d / "scans.log", "scan_watchlist")
        return fp.trs._scan_result([])

    def cc(*a, **k):
        fp._log(d / "scans.log", "scan_calls")
        return types.SimpleNamespace(
            ticker="BAC", cost_basis=BASIS, candidates=[], all_rows=[],
            reject_tally=Counter(), rejection=None, chain_fetch_errors=[],
            wl_rejected=[], wl_warnings=[])
    return flat, cc


def engine(d, fn):
    """fn() inside fp.engine_env(d) with the counting broker and empty scans.
    Returns (result, stdout, stderr, broker calls, journal rows added)."""
    before = fp._journal(d)
    CountingBroker.CALLS = []
    out, err = io.StringIO(), io.StringIO()
    with fp.engine_env(d):
        _alp_trading.TradingClient = CountingBroker  # engine_env restores the original
        wheel_dryrun.scan_watchlist, _cc_scan_mod.scan_calls = _scans(d)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                res = fn()
            except Exception as e:  # reported by the caller's rc assertion
                res = f"EXC {type(e).__name__}: {e}"
    after = fp._journal(d)
    rows = {k: after[k][len(before[k]):] for k in after}
    return res, out.getvalue(), err.getvalue(), list(CountingBroker.CALLS), rows


def seed(stage):
    d = Path(tempfile.mkdtemp(prefix="recovery_drill_")) / "forgetrader-b"
    d.mkdir()
    spec = STAGES[stage]
    clock = spec.get("clock", CLOCK)
    fs.pin_now(clock - timedelta(days=1))
    try:
        s = fs.fresh_flat_state(**MONEY)
        s["wheel"] = dict(spec["wheel"])
        s["positions"] = [{"symbol": sym, "qty": q, "avg_entry_price": 1.0,
                           "market_value": 1.0} for sym, q in spec["positions"]]
        s["last_run"] = {"ts": (clock - timedelta(days=1)).isoformat(),
                         "outcome": f"live:noop:{stage} stable"}
        fs.write_state(s, d / "state.json")
        conn = fs.journal_connect(d / "journal.db")
        fs.record_run(conn, fs.new_run_id(), f"live:noop:{stage} stable")
        if stage == "CSP_OPEN":  # place_csp's intent row, then the submitted row
            rid = fs.new_run_id()
            for status in (None, "accepted"):
                fs.record_order(conn, rid, PUT, "sell", 1, 0.5, status, ts=OPENED,
                                client_order_id="coid-csp", broker_order_id=status and "oid-1")
        if stage == "CC_OPEN":  # the assigned put's two rows, then place_cc's two rows
            for sym, ts, coid in ((LAST_PUT, PUT_OPENED, "coid-csp"), (CALL, CC_OPENED, "coid-cc")):
                rid = fs.new_run_id()
                for status in (None, "accepted"):
                    fs.record_order(conn, rid, sym, "sell", 1, 0.5, status, ts=ts,
                                    client_order_id=coid, broker_order_id=status and f"oid-{coid}")
        conn.close()
    finally:
        fs.pin_now(None)
    fp.broker_save(d / "broker.json", {
        "clock_ts": clock.isoformat(), "money": dict(MONEY),
        "positions": [list(p) for p in spec["positions"]], "orders": {},
        "submits": [], "submit_mode": "accept"})
    return d


def dry(d):
    return engine(d, lambda: run(live=False))


def init(d):
    return engine(d, lambda: fs.main(["--init"]))


def jq_edit(d, backup_state):
    """The doc's step 5 HOLDING edit: jq sets stage / ticker / cost_basis from
    the copy into a temp file in the same dir, then mv over state.json."""
    s = json.loads((d / "state.json").read_text())
    w = backup_state["wheel"]
    s["wheel"]["stage"], s["wheel"]["ticker"] = "HOLDING", w["ticker"]
    s["wheel"]["cost_basis"] = w["cost_basis"]
    tmp = d / "state.json.drill.tmp"
    tmp.write_text(json.dumps(s, indent=2) + "\n")
    os.replace(tmp, d / "state.json")


def csp_edit(d, bk):
    """The doc's step 5d CSP_OPEN edit, pieces extracted from the doc. C =
    stdout of the doc's `python -c` program (through read_broker_financials
    and the FakeBroker), trailing newlines stripped as $( ) strips them; T =
    C minus the doc's ${C%???...} tail (bash: unchanged when C is shorter);
    P / O from the doc's two SQL strings on a read-only journal connection,
    $C substituted as bash does; the doc's checks; jq's four fields to a
    temp file in the same dir, the original mode, then mv. Returns (values,
    refused reason or None)."""
    doc = doc_5d()

    def broker_put():
        exec(doc["prog"], {"__name__": "drill_5d"})
    _, out, _, calls, _ = engine(d, broker_put)
    C = out.rstrip("\n")
    n = doc["tail"]
    T = C[:-n] if len(C) >= n else C
    ro = sqlite3.connect((d / "journal.db").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        P = (ro.execute(doc["last_put_sql"]).fetchone() or [""])[0]
        O = (ro.execute(doc["opened_sql"].replace("$C", C)).fetchone() or [""])[0]
    finally:
        ro.close()
    copy = json.loads((bk / "state.json").read_text())["wheel"]
    today_et = _et_yymmdd(CLOCK)  # the doc: TZ=America/New_York date +%y%m%d
    vals = {"C": C, "T": T, "P": P, "O": O, "today_et": today_et, "calls": calls}
    for ok, why in ((C != "", "no put"), (T != "", "no ticker"), (O != "", "no opened_at"),
                    (C == P, "broker put != last put"),
                    (C == copy["contract_symbol"], "put != copy"),
                    (T == copy["ticker"], "ticker != copy"),
                    (today_et < C[-15:-9], "on or after expiry")):
        if not ok:
            return vals, why
    s = json.loads((d / "state.json").read_text())
    s["wheel"]["stage"], s["wheel"]["ticker"] = "CSP_OPEN", T
    s["wheel"]["contract_symbol"], s["wheel"]["opened_at"] = C, O
    tmp = d / "state.json.drill.tmp"
    tmp.write_text(json.dumps(s, indent=2) + "\n")
    shutil.copymode(d / "state.json", tmp)
    os.replace(tmp, d / "state.json")
    return vals, None


def _et_yymmdd(instant):
    from zoneinfo import ZoneInfo
    return instant.astimezone(ZoneInfo("America/New_York")).strftime("%y%m%d")


def doc_5e():
    """The one bash block under '### 5e:' of the doc, verbatim."""
    sec = re.findall(r"^### 5e:.*?(?=^##)", DOC.read_text(), re.S | re.M)
    if len(sec) != 1:
        raise ValueError(f"doc 5e sections: {len(sec)}")
    blocks = re.findall(r"^```bash\n(.*?)\n```", sec[0], re.S | re.M)
    if len(blocks) != 1:
        raise ValueError(f"doc 5e bash blocks: {len(blocks)}")
    if not blocks[0].startswith("cd ~/forgetrader-b && "):
        raise ValueError(f"doc 5e block does not start in ~/forgetrader-b: {blocks[0][:40]!r}")
    return blocks[0]


_DATE_SHIM = """#!/bin/sh
if [ "$TZ" = America/New_York ] && [ "$#" = 1 ] && [ "$1" = +%y%m%d ] && [ -n "$DRILL_TODAY_ET" ]; then
    echo "$DRILL_TODAY_ET"; exit 0
fi
echo "date shim: unexpected call TZ=$TZ $*" 1>&2; exit 97
"""


def py_shim(argv):
    """Child: `.venv/bin/python -c PROG` as the doc runs it, cwd the account
    dir; PROG runs inside fp.engine_env(cwd) with the counting broker. Broker
    calls are appended to py_calls.log; the program's stdout is the output."""
    if len(argv) != 2 or argv[0] != "-c":
        print(f"py shim: unexpected argv {argv!r}", file=sys.stderr)
        return 98
    d = Path.cwd()
    CountingBroker.CALLS = []
    with fp.engine_env(d):
        _alp_trading.TradingClient = CountingBroker
        try:
            exec(argv[1], {"__name__": "drill_5e"})
        finally:
            fp._log(d / "py_calls.log", json.dumps(CountingBroker.CALLS))
    return 0


def run_5e(d, today_et):
    """Run the doc's 5e block with bash in d's tempdir. Returns (rc, stdout,
    stderr, broker calls of the python program or None if it never ran)."""
    base = d.parent
    (base / "bin").mkdir(exist_ok=True)
    (base / "bin" / "date").write_text(_DATE_SHIM)
    (base / "bin" / "date").chmod(0o755)
    venv = d / ".venv" / "bin"
    venv.mkdir(parents=True, exist_ok=True)
    (venv / "python").write_text(
        f'#!/bin/sh\nexec "{sys.executable}" "{os.path.abspath(__file__)}" --py-shim "$@"\n')
    (venv / "python").chmod(0o755)
    (d / "py_calls.log").unlink(missing_ok=True)
    env = {"HOME": str(base), "PATH": f"{base / 'bin'}:/usr/bin:/bin", "LANG": "C",
           "DRILL_TODAY_ET": today_et, "FORGE_INSTANCE": "b"}
    r = subprocess.run(["bash", "-c", doc_5e()], cwd=str(base), env=env,
                       capture_output=True, text=True, timeout=120)
    calls = fp._lines(d / "py_calls.log")
    return r.returncode, r.stdout, r.stderr, (json.loads(calls[-1]) if calls else None)


def cc_line(call=CALL, shares="100", basis="48.0", today=None):
    return (f"broker call={call} shares={shares} ticker=BAC last put={LAST_PUT} strike=48.00 "
            f"copy cost_basis={basis} opened_at={CC_OPENED if call == CALL else ''} "
            f"today_et={today or _et_yymmdd(CC_CLOCK)} expiry=261218")


def expect_5e_written(tag, d, rc, out, err, calls, mode0):
    """5e passed: the print line, then the wheel jq printed equals the file's,
    the five fields set, mode kept, no temp file, one account read."""
    st_p = d / "state.json"
    w = json.loads(st_p.read_text())["wheel"]
    t.ok(rc == 0 and err == "", f"{tag} 5e rc={rc!r} err={err!r} out={out!r}")
    t.ok(out.splitlines()[:1] == [cc_line()], f"{tag} 5e print line {out.splitlines()[:1]!r}")
    try:
        printed = json.loads("\n".join(out.splitlines()[1:]))
    except ValueError:
        printed = None
    t.ok(printed == w == CC_WHEEL, f"{tag} 5e wheel printed={printed!r} file={w!r}")
    t.ok(st_p.stat().st_mode == mode0 and not (d / "state.json.drill.tmp").exists(),
         f"{tag} 5e mode {oct(st_p.stat().st_mode)} != {oct(mode0)} or temp file left")
    t.ok(calls == ["get_account"], f"{tag} 5e broker calls {calls!r}")


def cc_prepare(tag, broker_positions=None):
    """seed CC_OPEN, step 2 copy (+ STAGE), step 3 delete, 5b --init. The
    broker's positions are replaced before --init when given. Returns (d, bk)."""
    d = seed("CC_OPEN")
    bk = d.parent / "drill-b-20261209T200000Z"
    bk.mkdir()
    shutil.copy2(d / "state.json", bk / "state.json")
    shutil.copy2(d / "journal.db", bk / "journal.db")
    (bk / "STAGE").write_text("CC_OPEN\n")
    (d / "state.json").unlink()
    if broker_positions is not None:
        b = fp.broker_load(d / "broker.json")
        b["positions"] = broker_positions
        fp.broker_save(d / "broker.json", b)
    res, _, err, _, _ = init(d)
    t.ok(res == 0, f"{tag} init exit {res!r} err={err!r}")
    return d, bk


def set_wheel(d, **kw):
    """A hand write past the doc's checks: temp file in the same dir, mv."""
    s = json.loads((d / "state.json").read_text())
    s["wheel"].update(kw)
    tmp = d / "state.json.hand.tmp"
    tmp.write_text(json.dumps(s, indent=2) + "\n")
    shutil.copymode(d / "state.json", tmp)
    os.replace(tmp, d / "state.json")


def expect_noop(tag, d, stage, res, out, calls, rows, scan):
    st = json.loads((d / "state.json").read_text())
    outcome = f"dryrun:noop:{stage} stable"
    t.ok(res == 0, f"{tag} dry-run exit {res!r}")
    t.ok(rows["runs"] == [outcome], f"{tag} runs {rows['runs']!r}")
    t.ok(rows["decisions"][:1] == [f"noop:{stage} stable"], f"{tag} decisions {rows['decisions']!r}")
    t.ok(st["last_run"]["outcome"] == outcome, f"{tag} last_run {st['last_run']!r}")
    t.ok(f"RUN OK  stage={stage}  action=noop:{stage} stable  state: {d / 'state.json'}" in out,
         f"{tag} RUN OK line {out!r}")
    if scan is None:  # CSP_OPEN: no scan, the RUN OK line is the last stdout line
        t.ok("SCAN " not in out and not (d / "scans.log").exists()
             and out.splitlines()[-1:] == [
                 f"RUN OK  stage={stage}  action=noop:{stage} stable  state: {d / 'state.json'}"],
             f"{tag} no-scan stdout {out!r}")
    else:
        t.ok(f"SCAN {scan}" in out, f"{tag} scan line {out!r}")
    t.ok("submit_order" not in calls and calls.count("get_clock") == 1,
         f"{tag} broker calls {calls!r}")
    return st


def drill(stage):
    tag = f"D-{stage}"
    d = seed(stage)
    state_p, journal_p = d / "state.json", d / "journal.db"
    try:
        # 2. timestamped copies
        bk = d.parent / "drill-b-20261202T200000Z"
        bk.mkdir()
        shutil.copy2(state_p, bk / "state.json")
        shutil.copy2(journal_p, bk / "journal.db")
        (bk / "STAGE").write_text(stage + "\n")  # jq -r '.wheel.stage' of the copy
        t.ok(_sha(bk / "state.json") == _sha(state_p) and _sha(bk / "journal.db") == _sha(journal_p),
             f"{tag} copies differ")
        backup = json.loads((bk / "state.json").read_text())

        # 3a. --init refuses while state.json exists
        sha0 = _sha(state_p)
        res, out, err, calls, rows = init(d)
        t.ok(res == 3 and "REFUSE: " in err and _sha(state_p) == sha0 and calls == [],
             f"{tag} init over existing state rc={res!r} err={err!r} calls={calls!r}")

        # 3. delete state.json
        state_p.unlink()

        # 4. --dry-run must HALT:state_missing
        res, out, err, calls, rows = dry(d)
        t.ok(res == 4, f"{tag} state_missing exit {res!r}")
        t.ok(rows["runs"] == ["dryrun:HALT:state_missing"] and rows["decisions"] == [],
             f"{tag} state_missing rows {rows!r}")
        t.ok(out == "", f"{tag} state_missing stdout {out!r}")
        t.ok(err == f"HALT state_missing: {state_p} absent; run --init deliberately\n",
             f"{tag} state_missing stderr {err!r}")
        t.ok(fp._lines(d / "alerts.log")[-1:] ==
             [f"HALT state_missing | {state_p} absent; run --init deliberately"],
             f"{tag} alert_stub {fp._lines(d / 'alerts.log')!r}")
        t.ok(fp._lines(d / "sent.log")[-1:] == ["dryrun:HALT:state_missing stage=None ticker=None"],
             f"{tag} telegram {fp._lines(d / 'sent.log')!r}")
        t.ok(not state_p.exists() and not (d / "state.json.tmp").exists(),
             f"{tag} state_missing created a state file")
        t.ok(calls == [], f"{tag} state_missing touched the broker {calls!r}")

        # 5. rebuild: --init (broker facts), then the HOLDING edit
        res, out, err, calls, rows = init(d)
        t.ok(res == 0, f"{tag} init exit {res!r} err={err!r}")
        t.ok(out == "broker facts read OK (equity/cash/options_bp/positions populated)\n"
                    f"wrote fresh FLAT state at {state_p}\n", f"{tag} init stdout {out!r}")
        t.ok(rows["runs"] == ["init"] and rows["decisions"] == ["init"], f"{tag} init rows {rows!r}")
        t.ok(calls == ["get_account"], f"{tag} init broker calls {calls!r}")
        st = json.loads(state_p.read_text())
        t.ok(st["wheel"] == FRESH_WHEEL, f"{tag} init wheel {st['wheel']!r}")
        t.ok([(p["symbol"], p["qty"]) for p in st["positions"]]
             == [tuple(p) for p in STAGES[stage]["positions"]], f"{tag} init positions {st['positions']!r}")
        t.ok((st["cash"], st["equity"], st["options_buying_power"])
             == (MONEY["cash"], MONEY["equity"], MONEY["options_buying_power"]),
             f"{tag} init money {st!r}")
        if stage == "HOLDING":
            jq_edit(d, backup)
        if stage == "CSP_OPEN":
            seen, _, _, _, _ = engine(d, lambda: (
                CountingBroker().get_all_positions()[0].qty,
                fs.read_broker_financials()["positions"][0]["qty"]))
            print(f"{tag} qty: fake broker hands {seen[0]!r} ({type(seen[0]).__name__}), "
                  f"read_broker_financials returns {seen[1]!r} ({type(seen[1]).__name__})")
            vals, refused = csp_edit(d, bk)
            t.ok(refused is None, f"{tag} 5d refused: {refused} {vals!r}")
            t.ok((vals["C"], vals["T"], vals["P"], vals["O"]) == (PUT, "BAC", PUT, OPENED),
                 f"{tag} 5d values {vals!r}")
            t.ok(vals["calls"] == ["get_account"], f"{tag} 5d broker calls {vals['calls']!r}")
            w = json.loads(state_p.read_text())["wheel"]
            t.ok(w == dict(FRESH_WHEEL, stage="CSP_OPEN", ticker="BAC", contract_symbol=PUT,
                           opened_at=OPENED), f"{tag} 5d wheel {w!r}")
        if stage == "CC_OPEN":
            mode0 = state_p.stat().st_mode
            rc, out, err, pcalls = run_5e(d, _et_yymmdd(CC_CLOCK))
            print(f"{tag} 5e stdout first line: {out.splitlines()[:1]!r}")
            expect_5e_written(tag, d, rc, out, err, pcalls, mode0)

        # 6. --dry-run must be noop:<STAGE>
        res, out, err, calls, rows = dry(d)
        scan = {"FLAT": "all_rejected", "HOLDING": "cc_all_rejected"}.get(stage)  # open stages: no scan
        st = expect_noop(tag, d, stage, res, out, calls, rows, scan)
        t.ok(st["wheel"] == backup["wheel"], f"{tag} rebuilt wheel {st['wheel']!r} != copy")
        t.ok(_sha(bk / "state.json") is not None and _sha(bk / "journal.db") is not None,
             f"{tag} copies gone")
        conn = sqlite3.connect(str(journal_p))
        n_runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        conn.close()
        t.ok(n_runs == 4, f"{tag} journal runs rows {n_runs} != seed + HALT + init + noop")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def rollback():
    """A wrong rebuild HALTs; the rollback block restores the copy."""
    tag = "R"
    d = seed("HOLDING")
    state_p = d / "state.json"
    try:
        bk = d.parent / "drill-b-20261202T200000Z"
        bk.mkdir()
        shutil.copy2(state_p, bk / "state.json")
        state_p.unlink()
        init(d)  # rebuild left at FLAT: the HOLDING edit was skipped
        res, out, err, calls, rows = dry(d)
        t.ok(res == 4 and rows["runs"] == ["dryrun:HALT:snapshot unexpected position BAC qty 100"],
             f"{tag} wrong rebuild rc={res!r} runs={rows['runs']!r}")
        # rollback: copy back to a temp name in the same dir, then mv over
        shutil.copy2(bk / "state.json", d / "state.json.rollback.tmp")
        os.replace(d / "state.json.rollback.tmp", state_p)
        t.ok(_sha(state_p) == _sha(bk / "state.json"), f"{tag} restored copy differs")
        res, out, err, calls, rows = dry(d)
        expect_noop(tag, d, "HOLDING", res, out, calls, rows, "cc_all_rejected")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def csp_negative(kind):
    """N1 contract_symbol wrong / N2 contract_symbol missing after the doc's
    CSP_OPEN rebuild: the dry-run must NOT give noop:CSP_OPEN stable."""
    tag = {"wrong": "N1", "missing": "N2"}[kind]
    d = seed("CSP_OPEN")
    state_p = d / "state.json"
    try:
        bk = d.parent / "drill-b-20261202T200000Z"
        bk.mkdir()
        shutil.copy2(state_p, bk / "state.json")
        state_p.unlink()
        init(d)
        vals, refused = csp_edit(d, bk)
        t.ok(refused is None, f"{tag} 5d refused: {refused} {vals!r}")
        s = json.loads(state_p.read_text())
        if kind == "wrong":
            s["wheel"]["contract_symbol"] = "BAC261218P00046000"  # strike 46, not the broker's 47
        else:
            del s["wheel"]["contract_symbol"]
        state_p.write_text(json.dumps(s, indent=2) + "\n")
        before = state_p.read_text()
        res, out, err, calls, rows = dry(d)
        st = json.loads(state_p.read_text())
        halt = f"dryrun:HALT:snapshot unexpected position {PUT} qty -1"
        print(f"{tag} contract_symbol {kind}: exit={res!r} runs={rows['runs']!r}")
        t.ok(rows["runs"] != ["dryrun:noop:CSP_OPEN stable"] and "noop:CSP_OPEN" not in out,
             f"{tag} gave the noop {rows['runs']!r}")
        t.ok(res == 4 and rows["runs"] == [halt], f"{tag} rc={res!r} runs={rows['runs']!r}")
        t.ok(st["wheel"] == json.loads(before)["wheel"] and st["last_run"]["outcome"] == halt,
             f"{tag} wheel changed or last_run {st['last_run']!r}")
        t.ok("submit_order" not in calls, f"{tag} broker calls {calls!r}")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def cc_wrong_call():
    """N3: the doc's CC_OPEN rebuild, then contract_symbol wrong (a hand
    write): the dry-run must HALT on the broker's call as unexpected."""
    tag = "N3"
    d, bk = cc_prepare(tag)
    try:
        mode0 = (d / "state.json").stat().st_mode
        rc, out, err, calls = run_5e(d, _et_yymmdd(CC_CLOCK))
        expect_5e_written(tag, d, rc, out, err, calls, mode0)
        set_wheel(d, contract_symbol="BAC261218C00052000")  # strike 52, not the broker's 50
        before = json.loads((d / "state.json").read_text())["wheel"]
        res, out, err, calls, rows = dry(d)
        st = json.loads((d / "state.json").read_text())
        halt = f"dryrun:HALT:snapshot unexpected position {CALL} qty -1"
        print(f"{tag} contract_symbol wrong: exit={res!r} runs={rows['runs']!r}")
        t.ok(res == 4 and rows["runs"] == [halt] and "noop:CC_OPEN" not in out,
             f"{tag} rc={res!r} runs={rows['runs']!r}")
        t.ok(st["wheel"] == before and st["last_run"]["outcome"] == halt,
             f"{tag} wheel changed or last_run {st['last_run']!r}")
        t.ok("submit_order" not in calls, f"{tag} broker calls {calls!r}")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def cc_refused(kind):
    """N4 copy's cost_basis wrong / N6 0 shares at the broker / N7 today is
    the call's expiry date: 5e must refuse and write nothing. The print line
    shows every other value correct, so the refusing check is the named one."""
    tag = {"basis": "N4", "no_shares": "N6", "expiry_day": "N7"}[kind]
    today = "261218" if kind == "expiry_day" else _et_yymmdd(CC_CLOCK)
    d, bk = cc_prepare(tag, [[CALL, -1]] if kind == "no_shares" else None)
    try:
        if kind == "basis":
            c = json.loads((bk / "state.json").read_text())
            c["wheel"]["cost_basis"] = 47.0  # the last put's strike is 48
            (bk / "state.json").write_text(json.dumps(c, indent=2) + "\n")
        sha0 = _sha(d / "state.json")
        rc, out, err, calls = run_5e(d, today)
        print(f"{tag} 5e {kind}: rc={rc!r} stdout={out!r}")
        t.ok(rc == 1 and '"stage"' not in out, f"{tag} 5e not refused rc={rc!r} out={out!r} err={err!r}")
        t.ok(_sha(d / "state.json") == sha0 and not (d / "state.json.drill.tmp").exists(),
             f"{tag} 5e wrote state.json {json.loads((d / 'state.json').read_text())['wheel']!r}")
        want = {"basis": cc_line(basis="47.0"), "no_shares": cc_line(shares="NONE"),
                "expiry_day": cc_line(today="261218")}[kind]
        t.ok(out.splitlines()[:1] == [want] and calls == ["get_account"],
             f"{tag} 5e print line {out.splitlines()[:1]!r} != {want!r} calls={calls!r}")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def cc_basis_past_doc(kind):
    """N5 / N5n: the doc's rebuild, then cost_basis 46.0 / null written past
    5e's check. Records what the ENGINE does (predicted from recon, see
    docs/prereg/DRILL_CC_1208.md): at CC_OPEN the dry-run is noop:CC_OPEN
    stable and keeps the value; at the call's expiry (call gone, 100 shares,
    clock 18 Dec 16:00 ET) 46.0 moves into HOLDING, null HALTs
    holding_basis_invalid."""
    tag = {"wrong": "N5", "null": "N5n"}[kind]
    basis = {"wrong": 46.0, "null": None}[kind]
    d, bk = cc_prepare(tag)
    try:
        mode0 = (d / "state.json").stat().st_mode
        rc, out, err, calls = run_5e(d, _et_yymmdd(CC_CLOCK))
        expect_5e_written(tag, d, rc, out, err, calls, mode0)
        set_wheel(d, cost_basis=basis)
        res, out, err, calls, rows = dry(d)
        st = json.loads((d / "state.json").read_text())
        print(f"{tag} cost_basis={basis!r} at CC_OPEN: exit={res!r} runs={rows['runs']!r} "
              f"wheel cost_basis={st['wheel']['cost_basis']!r}")
        expect_noop(tag, d, "CC_OPEN", res, out, calls, rows, None)
        t.ok(st["wheel"] == dict(CC_WHEEL, cost_basis=basis),
             f"{tag} engine changed the wheel {st['wheel']!r}")
        t.ok(st["wheel"] != json.loads((bk / "state.json").read_text())["wheel"],
             f"{tag} wheel equals the copy: WHEEL_MATCHES_COPY would not catch it")
        b = fp.broker_load(d / "broker.json")  # the call expires worthless, shares kept
        b["positions"] = [["BAC", 100]]
        b["clock_ts"] = datetime(2026, 12, 18, 21, 0, tzinfo=UTC).isoformat()
        fp.broker_save(d / "broker.json", b)
        res, out, err, calls, rows = dry(d)
        st = json.loads((d / "state.json").read_text())
        print(f"{tag} cost_basis={basis!r} at expiry: exit={res!r} runs={rows['runs']!r} "
              f"wheel={st['wheel']!r}")
        if kind == "wrong":
            t.ok(res == 0 and rows["runs"] == ["dryrun:CC_OPEN->HOLDING (cc_expired_worthless)"],
                 f"{tag} expiry rc={res!r} runs={rows['runs']!r}")
            t.ok(st["wheel"] == dict(FRESH_WHEEL, stage="HOLDING", ticker="BAC", cost_basis=46.0),
                 f"{tag} expiry wheel {st['wheel']!r}")
        else:
            halt = "dryrun:HALT:holding_basis_invalid cost_basis=None"
            t.ok(res == 4 and rows["runs"] == [halt], f"{tag} expiry rc={res!r} runs={rows['runs']!r}")
            t.ok(st["wheel"] == dict(CC_WHEEL, cost_basis=None) and st["last_run"]["outcome"] == halt,
                 f"{tag} expiry wheel {st['wheel']!r} last_run {st['last_run']!r}")
        t.ok("submit_order" not in calls, f"{tag} broker calls {calls!r}")
    finally:
        shutil.rmtree(d.parent, ignore_errors=True)


def main():
    try:
        b5e = doc_5e()
        print(f"doc 5e block: {len(b5e)} chars, sha256 {hashlib.sha256(b5e.encode()).hexdigest()}")
    except ValueError as e:
        t.ok(False, f"doc 5e extraction: {e}")
    try:
        doc = doc_5d()
        print(f"doc 5d python: {doc['prog']}")
        print(f"doc 5d sql: {doc['last_put_sql']} | {doc['opened_sql']} | tail {doc['tail']}")
        t.ok(doc["tail"] == 15, f"doc 5d OCC tail {doc['tail']} != 15")
    except ValueError as e:
        t.ok(False, f"doc 5d extraction: {e}")
    before = (_sha(_REAL_STATE), _sha(_REAL_JOURNAL),
              sorted(os.listdir(_REAL_SCANS)) if _REAL_SCANS.exists() else None)
    scenarios = 0
    for fn, arg in ((drill, "FLAT"), (drill, "HOLDING"), (rollback, None),
                    (drill, "CSP_OPEN"), (csp_negative, "wrong"), (csp_negative, "missing"),
                    (drill, "CC_OPEN"), (cc_wrong_call, None), (cc_refused, "basis"),
                    (cc_basis_past_doc, "wrong"), (cc_basis_past_doc, "null"),
                    (cc_refused, "no_shares"), (cc_refused, "expiry_day")):
        scenarios += 1
        try:
            fn(arg) if arg else fn()
        except Exception as e:  # a crash is reported, never a silent pass
            t.ok(False, f"{fn.__name__} {arg} crashed: {type(e).__name__}: {e}")
    after = (_sha(_REAL_STATE), _sha(_REAL_JOURNAL),
             sorted(os.listdir(_REAL_SCANS)) if _REAL_SCANS.exists() else None)
    print(f"isolation state.json sha256 before={before[0]} after={after[0]}")
    print(f"isolation journal.db sha256 before={before[1]} after={after[1]}")
    t.ok(before == after, "ISOLATION: real state.json / journal.db / scans changed")
    if t.failures:
        for f in t.failures:
            print("  " + f)
        print(f"FAIL: {len(t.failures)} failed of {t.n} assertions")
        return 1
    print(f"PASS: test_recovery_drill {scenarios} scenarios (FLAT HOLDING rollback "
          f"CSP_OPEN N1-wrong N2-missing CC_OPEN N3-wrong-call N4-basis N5-basis-past-doc "
          f"N5n-null-basis N6-no-shares N7-expiry-day), "
          f"{t.n} assertions")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--py-shim"]:
        sys.exit(py_shim(sys.argv[2:]))
    sys.exit(main())
