"""Offline net for deploy/backup.py (brief wheel-ops-1202 T3). Temp dirs only:
every INSTANCE_DIR and DEST_ROOT is a mkdtemp dir (refused if under
/home/forge); journal.db fixtures are built with forgetrader_state's own DDL
(journal_connect, record_run, record_order), state.json fixtures are fake.

  BR refusals, each exit 2, one stderr line, DEST_ROOT not created, no file
     content printed: BR1 state.json missing, BR2 empty, BR2b blank, BR3 not
     JSON, BR4 journal.db missing.
  BM MANIFEST: exactly "SHA256  BYTES  NAME" for journal.db and state.json,
     sorted, matching the written files; state.json bytes identical.
  BT round trip: backup, --verify exit 0, row counts equal per table.
  BX a tampered state.json copy (same length, still JSON) fails --verify.
  BV --verify fails on: missing MANIFEST, an extra file, a journal.db that is
     not a database even with a MANIFEST rewritten to match it.
  BK rotation: 16 old snapshots plus a new one keep the newest 14; a foreign
     dir, a stamp-named symlink to a dir outside, and a .tmp- dir are left
     alone, the symlink target untouched.
  BC a db written by another connection during a stepped backup: the copy
     passes integrity_check and --verify.
  BP modes: instance dir, snapshot dir 700; MANIFEST, state.json, journal.db
     600, under umask 022.
  BS /usr/bin/python3 -I deploy/backup.py: backup, --verify, usage exit 2.
  BI isolation: stdlib imports only, no ".env", no forgetrader import.
  BU units: oneshot service, A then B, crash alert, UMask; timer
     Mon..Sat 09:15 Australia/Sydney, Persistent=false.
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import forgetrader_state as fs  # noqa: E402

SCRIPT = Path(ROOT) / "deploy" / "backup.py"
DEPLOY = Path(ROOT) / "deploy"
SYS_PY = "/usr/bin/python3"
FORBIDDEN = Path("/home/forge")
CANARY = "CANARY-test_backup-content-NOT-A-KEY"
NOW = datetime(2026, 12, 1, 22, 15, 0, tzinfo=timezone.utc)

_spec = importlib.util.spec_from_file_location("backup", SCRIPT)
bk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bk)

failures = []
n = 0


def check(cond, msg):
    global n
    n += 1
    if not cond:
        failures.append(msg)


def tmpdir(name):
    d = Path(tempfile.mkdtemp(prefix="test_backup.")) / name
    d.mkdir()
    if d.resolve() == FORBIDDEN or FORBIDDEN in d.resolve().parents:
        raise SystemExit(f"REFUSED: fixture path under {FORBIDDEN}: {d}")
    return d


STATE = {"wheel": {"stage": "FLAT", "ticker": None}, "note": CANARY, "n": 1}


def instance(name="forgetrader", state=None, journal=True, runs=3):
    d = tmpdir(name)
    if state is not False:
        data = state if isinstance(state, bytes) else json.dumps(state or STATE).encode()
        (d / "state.json").write_bytes(data)
    if journal:
        conn = fs.journal_connect(d / "journal.db")
        for i in range(runs):
            fs.record_run(conn, fs.new_run_id(), f"live:noop:FLAT stable {i}",
                          ts=(NOW - timedelta(days=i)).isoformat())
        fs.record_order(conn, fs.new_run_id(), "NOK261211P00007000", "sell", 1, 0.16,
                        status=None, ts=NOW.isoformat(), client_order_id="c1")
        conn.close()
    (d / ".env").write_text(f"ALPACA_API_SECRET_KEY={CANARY}\n")
    return d


def dest():
    return tmpdir("dest") / "backups"


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = bk.main(argv)
    return rc, out.getvalue(), err.getvalue()


def counts(db):
    conn = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("runs", "decisions", "orders", "events")}
    finally:
        conn.close()


def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


def snapshots(inst_dir):
    return sorted(p.name for p in Path(inst_dir).iterdir() if bk.STAMP_RE.fullmatch(p.name))


def part_br():
    cases = (("BR1", dict(state=False), "state.json missing"),
             ("BR2", dict(state=b""), "state.json empty"),
             ("BR2b", dict(state=b" \n\t"), "state.json empty"),
             ("BR3", dict(state=f'{{"wheel": "{CANARY}"'.encode()), "state.json not JSON"),
             ("BR4", dict(journal=False), "journal.db missing"))
    for tag, kw, reason in cases:
        d, root = instance(**kw), dest()
        rc, out, err = run_main([str(d), str(root)])
        check(rc == 2, f"{tag} exit {rc} err={err!r}")
        check(out == "" and err == f"backup: REFUSED {reason}\n", f"{tag} output {err!r}")
        check(not os.path.lexists(root), f"{tag} DEST_ROOT written")
        check(CANARY not in out + err, f"{tag} file content printed")
    # non-UTF-8 bytes are not JSON either, and never printed
    d, root = instance(state=b"\xff\xfe" + CANARY.encode()), dest()
    rc, out, err = run_main([str(d), str(root)])
    check(rc == 2 and err == "backup: REFUSED state.json not JSON\n"
          and not os.path.lexists(root), f"BR3 non-UTF-8 rc={rc} err={err!r}")


def part_bm():
    d, root = instance(), dest()
    snap, _ = bk.backup(d, root, now=NOW)
    check(snap == root / "forgetrader" / "20261201T221500Z", f"BM snapshot path {snap}")
    check(sorted(os.listdir(snap)) == ["MANIFEST", "journal.db", "state.json"],
          f"BM files {sorted(os.listdir(snap))}")
    text = (snap / "MANIFEST").read_text()
    want = "".join(f"{bk._sha256(snap / f)}  {(snap / f).stat().st_size}  {f}\n"
                   for f in ("journal.db", "state.json"))
    check(text == want, f"BM manifest {text!r}")
    import hashlib
    src_state = (d / "state.json").read_bytes()
    check((snap / "state.json").read_bytes() == src_state, "BM state.json bytes differ")
    check(f"{hashlib.sha256(src_state).hexdigest()}  {len(src_state)}  state.json\n" in text,
          "BM state.json line not the source sha256 and size")
    check(not any(p.name == ".env" for p in snap.iterdir()), "BM .env copied")


def part_bt():
    d, root = instance(runs=5), dest()
    rc, out, err = run_main([str(d), str(root)])
    snaps = snapshots(root / "forgetrader")
    check(rc == 0 and len(snaps) == 1, f"BT backup rc={rc} err={err!r} snaps={snaps}")
    snap = root / "forgetrader" / snaps[0]
    check(out == f"backup: OK {snap} rotated=0\n", f"BT stdout {out!r}")
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 0 and out == f"verify: OK {snap}\n" and err == "", f"BT verify rc={rc} {err!r}")
    check(counts(snap / "journal.db") == counts(d / "journal.db"),
          f"BT row counts {counts(snap / 'journal.db')} vs {counts(d / 'journal.db')}")
    check(counts(d / "journal.db")["runs"] == 5, "BT fixture runs")


def part_bx():
    d, root = instance(), dest()
    snap, _ = bk.backup(d, root, now=NOW)
    p = snap / "state.json"
    data = p.read_bytes()
    tampered = data.replace(b'"n": 1', b'"n": 2')
    check(tampered != data and len(tampered) == len(data), "BX fixture tamper")
    json.loads(tampered)
    os.chmod(p, 0o600)
    p.write_bytes(tampered)
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 1 and out == "" and err == "verify: FAIL state.json sha256 differs from MANIFEST\n",
          f"BX tampered copy rc={rc} err={err!r}")


def part_bv():
    d, root = instance(), dest()
    snap, _ = bk.backup(d, root, now=NOW)
    (snap / "extra").write_text("x")
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 1 and "not in MANIFEST" in err, f"BV extra file rc={rc} err={err!r}")
    (snap / "extra").unlink()
    m = (snap / "MANIFEST").read_text()
    (snap / "MANIFEST").unlink()
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 1 and "MANIFEST unreadable" in err, f"BV no manifest rc={rc} err={err!r}")
    # a journal.db that is not a database, with a MANIFEST that matches it
    (snap / "journal.db").write_bytes(b"not a database " * 100)
    lines = [ln for ln in m.splitlines(True) if not ln.endswith("  journal.db\n")]
    j = snap / "journal.db"
    (snap / "MANIFEST").write_text(f"{bk._sha256(j)}  {j.stat().st_size}  journal.db\n"
                                   + "".join(lines))
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 1 and err.startswith("verify: FAIL journal.db"), f"BV bad db rc={rc} err={err!r}")
    rc, out, err = run_main(["--verify", str(root / "nope")])
    check(rc == 1, f"BV missing snapshot rc={rc}")


def part_bk():
    d, root = instance(), dest()
    inst = root / "forgetrader"
    inst.mkdir(parents=True)
    old = [(NOW - timedelta(days=30 - i)).strftime(bk.STAMP_FMT) for i in range(16)]
    for s in old:
        (inst / s).mkdir()
        (inst / s / "MANIFEST").write_text("old\n")
    (inst / "notes").mkdir()
    (inst / "notes" / "keep.txt").write_text("foreign")
    (inst / ".tmp-crashed").mkdir()
    outside = tmpdir("outside")
    (outside / "precious.txt").write_text("precious")
    link = "20000101T000000Z"  # stamp-named, oldest of all by name
    os.symlink(outside, inst / link)
    snap, removed = bk.backup(d, root, now=NOW)
    left = snapshots(inst)
    real = [s for s in left if not os.path.islink(inst / s)]
    check(len(real) == 14, f"BK kept {len(real)} snapshots, want 14")
    check(real == sorted(old + [snap.name])[-14:], f"BK kept the wrong ones {real}")
    check(sorted(removed) == sorted(old)[:3], f"BK removed {removed}")
    check(os.path.islink(inst / link) and (outside / "precious.txt").read_text() == "precious",
          "BK symlink or its target touched")
    check((inst / "notes" / "keep.txt").read_text() == "foreign", "BK foreign dir touched")
    check((inst / ".tmp-crashed").is_dir(), "BK .tmp- dir touched")
    check(bk.KEEP == 14, f"BK KEEP {bk.KEEP}")
    # a symlinked instance dir is refused, never followed
    root2 = dest()
    root2.mkdir()
    os.symlink(outside, root2 / "forgetrader")
    rc, out, err = run_main([str(d), str(root2)])
    check(rc == 2 and "symlink" in err and sorted(os.listdir(outside)) == ["precious.txt"],
          f"BK symlinked instance dir rc={rc} err={err!r}")


def part_bc():
    d, root = instance(runs=1), dest()
    w = sqlite3.connect(str(d / "journal.db"))
    w.execute("CREATE TABLE pad (x TEXT)")
    w.executemany("INSERT INTO pad VALUES (?)", [("p" * 500,)] * 400)
    w.commit()
    steps = []

    def progress(status, remaining, total):
        steps.append(remaining)
        if len(steps) <= 3:  # another connection writes mid-backup
            fs.record_run(w, fs.new_run_id(), f"live:writer {len(steps)}",
                          ts=NOW.isoformat())
            w.executemany("INSERT INTO pad VALUES (?)", [("q" * 500,)] * 50)
            w.commit()

    snap, _ = bk.backup(d, root, now=NOW, pages=2, progress=progress)
    w.close()
    check(len(steps) > 3, f"BC backup was not stepped ({len(steps)} steps)")
    conn = sqlite3.connect((snap / "journal.db").resolve().as_uri() + "?mode=ro", uri=True)
    ic = conn.execute("PRAGMA integrity_check").fetchall()
    runs = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
    conn.close()
    check(ic == [("ok",)], f"BC integrity_check {ic}")
    check(runs == counts(d / "journal.db")["runs"] == 4, f"BC copy runs {runs}")
    rc, out, err = run_main(["--verify", str(snap)])
    check(rc == 0, f"BC verify rc={rc} err={err!r}")


def part_bp():
    old = os.umask(0o022)
    try:
        d, root = instance(), dest()
        rc, out, err = run_main([str(d), str(root)])
    finally:
        os.umask(old)
    check(rc == 0, f"BP rc={rc} err={err!r}")
    inst = root / "forgetrader"
    snap = inst / snapshots(inst)[0] if rc == 0 else inst
    for p, want in ((root, 0o700), (inst, 0o700), (snap, 0o700), (snap / "MANIFEST", 0o600),
                    (snap / "state.json", 0o600), (snap / "journal.db", 0o600)):
        check(os.path.exists(p) and mode(p) == want,
              f"BP {p.name} mode {oct(mode(p)) if os.path.exists(p) else None} want {oct(want)}")


def part_bs():
    if not os.path.exists(SYS_PY):
        check(False, f"BS {SYS_PY} missing")
        return
    d, root = instance("forgetrader-b"), dest()
    cwd = tempfile.mkdtemp(prefix="test_backup.cwd.")
    p = subprocess.run([SYS_PY, "-I", str(SCRIPT), str(d), str(root)],
                       capture_output=True, text=True, cwd=cwd, timeout=60, env={})
    snaps = snapshots(root / "forgetrader-b") if (root / "forgetrader-b").is_dir() else []
    check(p.returncode == 0 and len(snaps) == 1 and p.stderr == "",
          f"BS -I backup rc={p.returncode} err={p.stderr!r}")
    if snaps:
        snap = root / "forgetrader-b" / snaps[0]
        q = subprocess.run([SYS_PY, "-I", str(SCRIPT), "--verify", str(snap)],
                           capture_output=True, text=True, cwd=cwd, timeout=60, env={})
        check(q.returncode == 0 and q.stdout == f"verify: OK {snap}\n",
              f"BS -I verify rc={q.returncode} err={q.stderr!r}")
    for argv in ([], [str(d)], [str(d), str(root), "x"], ["--verify"]):
        q = subprocess.run([SYS_PY, "-I", str(SCRIPT), *argv],
                           capture_output=True, text=True, cwd=cwd, timeout=60, env={})
        check(q.returncode == 2 and q.stderr.startswith("backup: usage"),
              f"BS usage {len(argv)} args rc={q.returncode}")
    check(CANARY not in p.stdout + p.stderr, "BS content printed")


def part_bi():
    src = SCRIPT.read_text()
    tree = ast.parse(src)
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0])
    stdlib = {"hashlib", "json", "os", "re", "shutil", "sqlite3", "stat", "sys",
              "tempfile", "datetime", "pathlib"}
    check(mods <= stdlib, f"BI imports {sorted(mods - stdlib)}")
    strings = [c.value for c in ast.walk(tree)
               if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    check(not any(".env" in s for s in strings[1:]), "BI .env named outside the docstring")
    check(".venv" not in "".join(strings[1:]), "BI .venv named")
    calls = {c.func.attr for c in ast.walk(tree)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
    check("copyfile" not in calls and "copy2" not in calls and "copy" not in calls,
          f"BI a file copy call {sorted(calls & {'copyfile', 'copy2', 'copy'})}")
    check("backup" in calls, "BI sqlite3 backup API not used")


def part_bu():
    svc = (DEPLOY / "forgetrader-backup.service").read_text().splitlines()
    tmr = (DEPLOY / "forgetrader-backup.timer").read_text().splitlines()
    execs = [ln for ln in svc if ln.startswith("ExecStart=")]
    check(execs == ["ExecStart=/usr/bin/python3 -I %h/forgetrader/deploy/backup.py "
                    "%h/forgetrader %h/forgetrader-backups",
                    "ExecStart=/usr/bin/python3 -I %h/forgetrader/deploy/backup.py "
                    "%h/forgetrader-b %h/forgetrader-backups"], f"BU ExecStart {execs}")
    for line in ("Type=oneshot", "UMask=0077", "OnFailure=forgetrader-crash-alert@%n.service"):
        check(line in svc, f"BU service missing {line}")
    check(not any(ln.startswith("[Install]") for ln in svc), "BU service has [Install]")
    cals = [ln for ln in tmr if ln.startswith("OnCalendar=")]
    check(cals == ["OnCalendar=Mon..Sat 09:15 Australia/Sydney"], f"BU OnCalendar {cals}")
    check("Persistent=false" in tmr and "WantedBy=timers.target" in tmr, "BU timer shape")


def main():
    for part in (part_br, part_bm, part_bt, part_bx, part_bv, part_bk, part_bc, part_bp,
                 part_bs, part_bi, part_bu):
        try:
            part()
        except Exception as e:  # a crash is reported, never a silent pass
            check(False, f"{part.__name__} crashed: {type(e).__name__}: {e}")
    if failures:
        for f in failures:
            print("  " + f)
        print(f"FAIL: {len(failures)} failed of {n} assertions")
        return 1
    print(f"PASS: test_backup {n} assertions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
