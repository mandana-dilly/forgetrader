"""Brief-done ping (brief wheel-tidy-1201 T3): one Telegram message.

    /usr/bin/python3 -I deploy/notify.py ENV_FILE TEXT

Stdlib only. Like crash_alert.py it never imports the forgetrader package,
alerts.py, credentials.py or python-dotenv and never uses .venv. The .env
parser and the sender are crash_alert's own (load_env, send), imported, not
copied: ENV_FILE is read for TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID only,
exactly as crash_alert reads it.

TEXT: every control character (Unicode category Cc, newlines and tabs
included) becomes a space, the result is cut to MAX_TEXT characters and sent
as PREFIX + TEXT. Empty or all-blank TEXT is refused.

Exit 0 sent; 1 not sent (ENV_FILE unreadable, a Telegram value missing or
empty, or the send failed), with one stderr line naming the error CLASS only;
2 usage error (argument count, empty TEXT). Nothing printed ever carries the
token, the chat id, the request URL, exception text or TEXT itself.
"""
import sys
import unicodedata
from pathlib import Path

# -I drops the script's directory from sys.path; put deploy/ back explicitly
# so crash_alert (a sibling file) imports. Appended, never inserted first: a
# file in deploy/ named like a stdlib module can never shadow the stdlib.
sys.path.append(str(Path(__file__).resolve().parent))

import crash_alert  # noqa: E402

PREFIX = "[forge] "
MAX_TEXT = 300
USAGE = "usage: notify.py ENV_FILE TEXT"


def build_text(text):
    """PREFIX + text with control characters as spaces, capped at MAX_TEXT
    characters (the prefix not counted). None if nothing but blanks remain.
    Pure."""
    clean = "".join(" " if unicodedata.category(c) == "Cc" else c for c in text)
    clean = clean[:MAX_TEXT]
    if not clean.strip():
        return None
    return PREFIX + clean


def main(argv=None, sender=None):
    argv = sys.argv[1:] if argv is None else argv
    sender = crash_alert.send if sender is None else sender
    if len(argv) != 2:
        print(f"notify: {USAGE}", file=sys.stderr)
        return 2
    msg = build_text(argv[1])
    if msg is None:
        print("notify: refused: empty TEXT", file=sys.stderr)
        return 2
    try:
        cfg = crash_alert.load_env(argv[0])
        sender(cfg["TELEGRAM_BOT_TOKEN"], cfg["TELEGRAM_CHAT_ID"], msg)
    except BaseException as e:  # class name only: exception text can carry the URL
        print(f"notify: NOT SENT {type(e).__name__}", file=sys.stderr)
        return 1
    print(f"notify: sent chars={len(msg)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
