"""Offline net for deploy/notify.py (brief wheel-tidy-1201 T3). Never the
network: in-process every send goes to a fake sender; the -I subprocess runs
only stop before any send (usage error, a Telegram value missing). The temp
env files hold CANARY values, never a real token.

  NU usage: wrong argument count, empty and all-blank TEXT exit 2, no send,
     no env read.
  NP prefix: the message is exactly "[forge] " + TEXT.
  NC cap: TEXT cut to 300 characters (prefix not counted); 300 kept whole.
  NK control characters (C0, DEL, C1, newline, tab) become spaces.
  NX canary: token and chat id reach the sender, never stdout or stderr: on
     success, on a send error whose text holds both and the URL, on a
     missing key. Error lines name the class only.
  NI isolation: imports only sys, unicodedata, pathlib and crash_alert;
     load_env / send are crash_alert's own, not copies.
  NS /usr/bin/python3 -I deploy/notify.py: crash_alert imports (exit 1
     EnvError on a missing chat id, canary never printed), usage exit 2.
  NA deploy/ is appended to sys.path, never inserted first, so it cannot
     shadow the stdlib. Method: notify.py and crash_alert.py are copied into
     a temp dir next to a decoy base64.py. base64 is stdlib, is first
     imported AFTER notify's sys.path line (by crash_alert's urllib.request),
     and is not loaded by notify's earlier imports (urllib itself is: pathlib
     loads urllib.parse, so a decoy urllib could never bite); a probe asserts
     that precondition so the test cannot go vacuous. The decoy prints a
     marker and exits 97. The copy is run as in NS: with append the stdlib
     base64 wins (exit 1 EnvError, no marker); with insert(0) the decoy wins
     (exit 97, marker). In-process too: the only entry the import added is
     deploy/, and it sits after the stdlib directory in sys.path.
"""
import ast
import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
SCRIPT = Path(ROOT) / "deploy" / "notify.py"
SYS_PY = "/usr/bin/python3"

_PATH_BEFORE = list(sys.path)
_spec = importlib.util.spec_from_file_location("notify", SCRIPT)
nf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nf)
_PATH_AFTER = list(sys.path)

CANARY_TOKEN = "123456:CANARY-test_notify-token-NOT-A-KEY"
CANARY_CHAT = "CANARY-chat-777"
CANARY_OTHER = "CANARY-other-key-NOT-A-KEY"

failures = []
n = 0


def check(cond, msg):
    global n
    n += 1
    if not cond:
        failures.append(msg)


def env_file(text):
    d = Path(tempfile.mkdtemp(prefix="test_notify."))
    p = d / "fake.env"
    p.write_text(text)
    return p


GOOD_ENV = (f"ALPACA_API_SECRET_KEY={CANARY_OTHER}\n"
            f"TELEGRAM_BOT_TOKEN={CANARY_TOKEN}\n"
            f"TELEGRAM_CHAT_ID={CANARY_CHAT}\n")
NO_CHAT_ENV = f"TELEGRAM_BOT_TOKEN={CANARY_TOKEN}\n"


class Sender:
    def __init__(self, raises=None):
        self.calls, self.raises = [], raises

    def __call__(self, token, chat_id, text):
        self.calls.append((token, chat_id, text))
        if self.raises is not None:
            raise self.raises


def run_main(argv, sender):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = nf.main(argv, sender=sender)
    return rc, out.getvalue(), err.getvalue()


def clean_output(text, tag):
    for secret in (CANARY_TOKEN, CANARY_CHAT, CANARY_OTHER, "CANARY"):
        check(secret not in text, f"{tag}: {secret[:12]} printed")
    check("http" not in text.lower() and "api.telegram" not in text, f"{tag}: URL printed")
    check(">" not in text, f"{tag}: redirect-shaped token printed")


GOOD = env_file(GOOD_ENV)


def part_nu():
    for argv in ([], [str(GOOD)], [str(GOOD), "a", "b"], [str(GOOD), ""],
                 [str(GOOD), " \t\n "], [str(GOOD), "\x00\x07"]):
        s = Sender()
        rc, out, err = run_main(argv, s)
        check(rc == 2 and s.calls == [], f"NU argv={argv[1:]!r} rc={rc} calls={len(s.calls)}")
        check(out == "" and err.startswith("notify: "), f"NU argv={argv[1:]!r} output {err!r}")
        clean_output(out + err, f"NU {argv[1:]!r}")
    # usage is refused before ENV_FILE is opened
    s = Sender()
    rc, out, err = run_main(["/nonexistent/notify-test.env", ""], s)
    check(rc == 2 and "FileNotFoundError" not in err, f"NU empty text before env read {err!r}")


def part_np():
    s = Sender()
    rc, out, err = run_main([str(GOOD), "wheel-tidy-1201 bundled"], s)
    check(rc == 0 and len(s.calls) == 1, f"NP rc={rc} calls={s.calls!r}")
    check(s.calls and s.calls[0][2] == "[forge] wheel-tidy-1201 bundled",
          f"NP prefix text {s.calls and s.calls[0][2]!r}")
    check(nf.build_text("x") == "[forge] x", f"NP build_text {nf.build_text('x')!r}")


def part_nc():
    check(nf.MAX_TEXT == 300, f"NC cap {nf.MAX_TEXT}")
    body = "".join(chr(ord("a") + i % 26) for i in range(450))
    s = Sender()
    rc, out, err = run_main([str(GOOD), body], s)
    sent = s.calls[0][2] if s.calls else ""
    check(rc == 0 and sent == nf.PREFIX + body[:300], f"NC cut to 300 len={len(sent)}")
    check(nf.build_text(body[:300]) == nf.PREFIX + body[:300], "NC exactly 300 kept whole")
    check(nf.build_text(body[:301]) == nf.PREFIX + body[:300], "NC 301 cut to 300")
    check(out == f"notify: sent chars={len(nf.PREFIX) + 300}\n", f"NC stdout {out!r}")


def part_nk():
    raw = "a\nb\tc\x00d\x7fe\x85f\rg\x1bh"
    s = Sender()
    rc, out, err = run_main([str(GOOD), raw], s)
    sent = s.calls[0][2] if s.calls else ""
    check(rc == 0 and sent == nf.PREFIX + "a b c d e f g h", f"NK sent {sent!r}")
    check(nf.build_text("café ✓") == nf.PREFIX + "café ✓",
          "NK printable non-ASCII kept")


def part_nx():
    s = Sender()
    rc, out, err = run_main([str(GOOD), "done"], s)
    check(rc == 0 and s.calls and s.calls[0][:2] == (CANARY_TOKEN, CANARY_CHAT),
          f"NX sender got the env values rc={rc}")
    check(err == "", f"NX success stderr {err!r}")
    clean_output(out + err, "NX sent")

    boom = RuntimeError(f"403 https://api.telegram.org/bot{CANARY_TOKEN}/sendMessage "
                        f"chat_id={CANARY_CHAT}")
    rc, out, err = run_main([str(GOOD), "done"], Sender(raises=boom))
    check(rc == 1 and err == "notify: NOT SENT RuntimeError\n" and out == "",
          f"NX send error rc={rc} err={err!r}")
    clean_output(out + err, "NX send error")

    s = Sender()
    rc, out, err = run_main([str(env_file(NO_CHAT_ENV)), "done"], s)
    check(rc == 1 and err == "notify: NOT SENT EnvError\n" and s.calls == [],
          f"NX missing chat id rc={rc} err={err!r}")
    clean_output(out + err, "NX missing key")

    rc, out, err = run_main(["/nonexistent/notify-test.env", "done"], Sender())
    check(rc == 1 and err == "notify: NOT SENT FileNotFoundError\n",
          f"NX missing env file rc={rc} err={err!r}")


def part_ni():
    tree = ast.parse(SCRIPT.read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0])
    check(mods == {"sys", "unicodedata", "pathlib", "crash_alert"}, f"NI imports {sorted(mods)}")
    defs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    check(not defs & {"send", "load_env", "parse_env_text"}, f"NI copied functions {defs}")
    check(nf.crash_alert.load_env.__module__ == "crash_alert"
          and nf.crash_alert.send.__module__ == "crash_alert", "NI crash_alert functions")
    check(Path(nf.crash_alert.__file__).resolve() == SCRIPT.parent / "crash_alert.py",
          f"NI crash_alert from deploy/ {nf.crash_alert.__file__}")
    check("urlopen" not in SCRIPT.read_text() and ".venv" not in SCRIPT.read_text().replace(
          "never uses .venv", ""), "NI no own network call, no .venv")


def part_ns():
    if not os.path.exists(SYS_PY):
        check(False, f"NS {SYS_PY} missing")
        return
    cwd = tempfile.mkdtemp(prefix="test_notify.cwd.")  # not deploy/: -I must find it
    p = subprocess.run([SYS_PY, "-I", str(SCRIPT), str(env_file(NO_CHAT_ENV)), "done"],
                       capture_output=True, text=True, cwd=cwd, timeout=30, env={})
    check(p.returncode == 1 and p.stderr == "notify: NOT SENT EnvError\n" and p.stdout == "",
          f"NS -I missing chat id rc={p.returncode} err={p.stderr!r}")
    clean_output(p.stdout + p.stderr, "NS EnvError")
    p = subprocess.run([SYS_PY, "-I", str(SCRIPT), str(GOOD)],
                       capture_output=True, text=True, cwd=cwd, timeout=30, env={})
    check(p.returncode == 2 and p.stderr.startswith("notify: usage"),
          f"NS -I usage rc={p.returncode} err={p.stderr!r}")
    clean_output(p.stdout + p.stderr, "NS usage")


DECOY = "base64"
DECOY_MARK = f"DECOY-{DECOY}-shadowed-stdlib"


def part_na():
    deploy = str(SCRIPT.parent)
    added = [p for p in _PATH_AFTER if p not in _PATH_BEFORE]
    check(added == [deploy], f"NA import added {added!r}, want deploy/ only")
    stdlib = os.path.dirname(os.__file__)
    check(deploy in _PATH_AFTER and stdlib in _PATH_AFTER
          and _PATH_AFTER.index(deploy) > _PATH_AFTER.index(stdlib),
          "NA deploy/ is not after the stdlib in sys.path")
    if not os.path.exists(SYS_PY):
        check(False, f"NA {SYS_PY} missing")
        return
    cwd = tempfile.mkdtemp(prefix="test_notify.cwd.")
    probe = subprocess.run(
        [SYS_PY, "-I", "-c", "import sys, unicodedata, pathlib; "
         f"before = {DECOY!r} in sys.modules; import urllib.request; "
         f"print(before, {DECOY!r} in sys.modules)"],
        capture_output=True, text=True, cwd=cwd, timeout=30, env={})
    check(probe.stdout == "False True\n",
          f"NA precondition: {DECOY} not first loaded by urllib.request {probe.stdout!r}")
    w = Path(tempfile.mkdtemp(prefix="test_notify.shadow."))
    for f in ("notify.py", "crash_alert.py"):
        shutil.copy2(SCRIPT.parent / f, w / f)
    (w / f"{DECOY}.py").write_text(f"import sys\nprint({DECOY_MARK!r})\nsys.exit(97)\n")
    p = subprocess.run([SYS_PY, "-I", str(w / "notify.py"), str(env_file(NO_CHAT_ENV)), "done"],
                       capture_output=True, text=True, cwd=cwd, timeout=30, env={})
    check(p.returncode == 1 and p.stderr == "notify: NOT SENT EnvError\n"
          and DECOY_MARK not in p.stdout + p.stderr,
          f"NA decoy {DECOY} shadowed the stdlib rc={p.returncode} "
          f"marker={DECOY_MARK in p.stdout + p.stderr}")
    clean_output(p.stdout + p.stderr, "NA shadow")


def main():
    for part in (part_nu, part_np, part_nc, part_nk, part_nx, part_ni, part_ns, part_na):
        try:
            part()
        except Exception as e:  # a crash is reported, never a silent pass
            check(False, f"{part.__name__} crashed: {type(e).__name__}")
    if failures:
        for f in failures:
            print("  " + f)
        print(f"FAIL: {len(failures)} failed of {n} assertions")
        return 1
    print(f"PASS: test_notify {n} assertions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
