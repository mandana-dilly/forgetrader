"""Snapshot backup of one instance's state.json and journal.db (brief
wheel-ops-1202 T3). Run by forgetrader-backup.service, or by hand:

    /usr/bin/python3 -I deploy/backup.py INSTANCE_DIR DEST_ROOT
    /usr/bin/python3 -I deploy/backup.py --verify SNAPSHOT_DIR

Stdlib only. Like crash_alert.py it never imports the forgetrader package and
never uses .venv. It opens exactly two files in INSTANCE_DIR, state.json and
journal.db; it never reads .env or anything else there.

Backup. Refused (exit 2, one line naming the reason, never file contents,
nothing written) when state.json is missing, empty (blank), or not JSON, or
journal.db is missing, or DEST_ROOT/<instance> is a symlink or not a dir.
Otherwise:
  - state.json: its bytes are read once, proven to parse as JSON, and those
    same bytes are written to the snapshot.
  - journal.db: the sqlite3 backup API, from a source connection opened
    read-only (URI mode=ro), never a file copy. A write by another connection
    during the backup makes sqlite restart it, so the copy is consistent.
  - MANIFEST: one line per file, "SHA256  BYTES  NAME", sorted by name.
  - Built in a temp dir (.tmp-*) inside DEST_ROOT/<instance>, fsynced, then
    renamed to DEST_ROOT/<instance>/<UTC stamp YYYYMMDDTHHMMSSZ>. <instance>
    is the basename of INSTANCE_DIR. Dirs 700, files 600, whatever the umask.
  - Rotation: of the entries in DEST_ROOT/<instance> whose name matches the
    stamp pattern and that are real dirs (lstat, never a symlink), all but
    the newest KEEP are removed. Nothing else there is touched.
Exit 0 written; 2 refused; 1 failed after the start (the temp dir is removed,
nothing renamed).

--verify SNAPSHOT_DIR: MANIFEST lists exactly state.json and journal.db and
the dir holds nothing else; each file's bytes and sha256 match MANIFEST;
state.json parses as JSON; journal.db opens read-only and PRAGMA
integrity_check returns ok. Exit 0 only if all pass, else 1.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

STATE = "state.json"
JOURNAL = "journal.db"
MANIFEST = "MANIFEST"
FILES = (JOURNAL, STATE)  # sorted: MANIFEST order
KEEP = 14
STAMP_FMT = "%Y%m%dT%H%M%SZ"
STAMP_RE = re.compile(r"\d{8}T\d{6}Z")
USAGE = "usage: backup.py INSTANCE_DIR DEST_ROOT | backup.py --verify SNAPSHOT_DIR"


class Refused(Exception):
    """A named reason to write nothing and exit 2."""


class VerifyFailed(Exception):
    """A named reason --verify fails, exit 1."""


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ro_uri(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def read_state(instance_dir):
    """The bytes of INSTANCE_DIR/state.json, refused if missing, blank or not
    JSON. No content ever reaches a message."""
    path = Path(instance_dir) / STATE
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise Refused(f"{STATE} missing")
    except OSError as e:
        raise Refused(f"{STATE} unreadable ({type(e).__name__})")
    if not data.strip():
        raise Refused(f"{STATE} empty")
    try:
        json.loads(data)
    except ValueError:
        raise Refused(f"{STATE} not JSON")
    return data


def copy_journal(src, dst, pages=-1, progress=None):
    """sqlite3 backup API from src opened mode=ro into a new dst (600)."""
    os.close(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    s = sqlite3.connect(_ro_uri(src), uri=True)
    try:
        d = sqlite3.connect(str(dst))
        try:
            s.backup(d, pages=pages, progress=progress)
        finally:
            d.close()
    finally:
        s.close()
    with open(dst, "rb") as f:
        os.fsync(f.fileno())


def _ensure_dir(path):
    """mkdir 700 if missing; refuse a symlink or a non-dir. Never follows."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        os.mkdir(path, 0o700)
        os.chmod(path, 0o700)
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{path} is a symlink or not a directory")


def rotate(inst_dir, keep=KEEP):
    """Remove all but the newest `keep` stamp-named real dirs. Returns the
    removed names."""
    snaps = []
    for name in os.listdir(inst_dir):
        if not STAMP_RE.fullmatch(name):
            continue
        if stat.S_ISDIR(os.lstat(os.path.join(inst_dir, name)).st_mode):
            snaps.append(name)
    snaps.sort()
    old = snaps[:-keep] if len(snaps) > keep else []
    for name in old:
        shutil.rmtree(os.path.join(inst_dir, name))
    return old


def backup(instance_dir, dest_root, now=None, pages=-1, progress=None):
    """Write one snapshot; return (snapshot path, removed names). Refused
    before anything is written."""
    instance_dir = Path(instance_dir).resolve()
    if not instance_dir.is_dir():
        raise Refused("INSTANCE_DIR is not a directory")
    state = read_state(instance_dir)
    if not (instance_dir / JOURNAL).is_file():
        raise Refused(f"{JOURNAL} missing")
    dest_root = Path(dest_root)
    if dest_root.exists() and not dest_root.is_dir():
        raise Refused("DEST_ROOT is not a directory")
    inst_dir = dest_root / instance_dir.name
    if inst_dir.is_symlink() or (inst_dir.exists() and not inst_dir.is_dir()):
        raise Refused(f"{inst_dir} is a symlink or not a directory")
    if not dest_root.exists() and not dest_root.parent.is_dir():
        raise Refused("DEST_ROOT parent is not a directory")

    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(STAMP_FMT)
    final = inst_dir / stamp
    if os.path.lexists(final):
        raise Refused(f"snapshot {stamp} already exists")
    _ensure_dir(dest_root)
    _ensure_dir(inst_dir)
    tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=inst_dir))
    try:
        os.chmod(tmp, 0o700)
        _write_new(tmp / STATE, state)
        copy_journal(instance_dir / JOURNAL, tmp / JOURNAL, pages, progress)
        lines = []
        for name in FILES:
            p = tmp / name
            os.chmod(p, 0o600)
            lines.append(f"{_sha256(p)}  {p.stat().st_size}  {name}\n")
        _write_new(tmp / MANIFEST, "".join(lines).encode())
        _fsync_dir(tmp)
        os.rename(tmp, final)
        _fsync_dir(inst_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return final, rotate(inst_dir)


def read_manifest(snap):
    try:
        text = (Path(snap) / MANIFEST).read_text()
    except OSError as e:
        raise VerifyFailed(f"{MANIFEST} unreadable ({type(e).__name__})")
    entries = {}
    for i, line in enumerate(text.splitlines(), 1):
        m = re.fullmatch(r"([0-9a-f]{64})  (\d+)  (\S+)", line)
        if m is None or m.group(3) in entries:
            raise VerifyFailed(f"{MANIFEST} line {i} malformed")
        entries[m.group(3)] = (m.group(1), int(m.group(2)))
    if sorted(entries) != sorted(FILES):
        raise VerifyFailed(f"{MANIFEST} does not list exactly {' '.join(FILES)}")
    return entries


def verify(snap):
    snap = Path(snap)
    if snap.is_symlink() or not snap.is_dir():
        raise VerifyFailed("SNAPSHOT_DIR is a symlink or not a directory")
    entries = read_manifest(snap)
    if sorted(os.listdir(snap)) != sorted((*FILES, MANIFEST)):
        raise VerifyFailed("snapshot holds files not in MANIFEST")
    for name, (want_sha, want_bytes) in sorted(entries.items()):
        p = snap / name
        if p.is_symlink() or not p.is_file():
            raise VerifyFailed(f"{name} missing or not a regular file")
        if p.stat().st_size != want_bytes:
            raise VerifyFailed(f"{name} bytes differ from {MANIFEST}")
        if _sha256(p) != want_sha:
            raise VerifyFailed(f"{name} sha256 differs from {MANIFEST}")
    try:
        json.loads((snap / STATE).read_bytes())
    except ValueError:
        raise VerifyFailed(f"{STATE} not JSON")
    try:
        conn = sqlite3.connect(_ro_uri(snap / JOURNAL), uri=True)
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise VerifyFailed(f"{JOURNAL} unreadable ({type(e).__name__})")
    if rows != [("ok",)]:
        raise VerifyFailed(f"{JOURNAL} integrity_check not ok")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(f"backup: {USAGE}", file=sys.stderr)
        return 2
    if argv[0] == "--verify":
        try:
            verify(argv[1])
        except VerifyFailed as e:
            print(f"verify: FAIL {e}", file=sys.stderr)
            return 1
        except Exception as e:  # class name only
            print(f"verify: FAIL {type(e).__name__}", file=sys.stderr)
            return 1
        print(f"verify: OK {argv[1]}")
        return 0
    if argv[0].startswith("-") or argv[1].startswith("-"):
        print(f"backup: {USAGE}", file=sys.stderr)
        return 2
    os.umask(0o077)
    try:
        final, removed = backup(argv[0], argv[1])
    except Refused as e:
        print(f"backup: REFUSED {e}", file=sys.stderr)
        return 2
    except Exception as e:  # class name only: never file contents
        print(f"backup: FAILED {type(e).__name__}", file=sys.stderr)
        return 1
    print(f"backup: OK {final} rotated={len(removed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
