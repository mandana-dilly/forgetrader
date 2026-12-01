#!/usr/bin/env bash
# Brief wheel-ops-1202 Tier 1 fault injection (T1 F12 LAG / STUCK_PENDING,
# T2 notify sys.path, T3 backup).
# Run AS forgedev from anywhere:  bash tests/fi/fi_wheel_ops_1202.sh
# Same harness as tests/fi/fi_wheel_tidy_1201.sh: everything runs in a temp copy
# of this tree (tracked files only, .venv linked in because test_ops uses
# ROOT/.venv); the tree it lives in is never mutated. Per mutation: check the
# target line still holds the expected original text, sed -i ONE line-addressed
# change, count mutated_lines (must be 1), run ALL suites, cp restore from the
# pristine copy, sha256sum -c. A test NAME is suite:first word of a failure line
# (journal_report:L3, backup:BX, ...). Judged, stricter than 1201: the set of
# failing names across EVERY suite must equal the predicted set exactly, and no
# suite may crash.
# Predictions are registered here before the first run and never edited after it.
# The brief predicts M3 = L1 L6. Registered here is C L1 L3 L6: L3 also asserts
# discrepancies=0 on its LAG line, and C (c_clean) asserts discrepancies=0 with
# c3 now a LAG line (no runs rows in that journal).
# Output lines translate the less-than and greater-than characters to underscores.
set -u
SRC=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d /tmp/fi_wheel_ops_1202.XXXXXX)
trap 'rm -rf "$W"' EXIT
COPY="$W/tree"
PRISTINE="$W/pristine"
mkdir -p "$COPY" "$PRISTINE"
(cd "$SRC" && git ls-files -z | tar --null -cf - -T -) | tar -xf - -C "$COPY"
ln -s "$(readlink -f "$SRC/.venv")" "$COPY/.venv"
cd "$COPY" || exit 1
PY=.venv/bin/python
safe() { tr '<>' '__'; }
echo "source: $SRC"
echo "HEAD: $(git -C "$SRC" rev-parse HEAD)"
echo "temp copy: $COPY"

SOURCES="forgetrader/journal_report.py deploy/notify.py deploy/backup.py"
for f in $SOURCES; do
    mkdir -p "$PRISTINE/$(dirname "$f")"
    cp -p "$f" "$PRISTINE/$f"
done
sha256sum $SOURCES >| "$W/sources.sha256"
cat "$W/sources.sha256"
(cd "$SRC" && sha256sum $SOURCES) >| "$W/src_tree.sha256"

all_green() {  # every suite exits 0 with a PASS last line; prints the failures
    local t rc bad=0
    for t in tests/test_*.py; do
        $PY "$t" </dev/null >| "$W/t.out" 2>&1; rc=$?
        if [ $rc -ne 0 ] || ! tail -1 "$W/t.out" | grep -q '^PASS'; then
            echo "    $t exit=$rc | $(tail -1 "$W/t.out" | safe)"; bad=$((bad + 1))
        fi
    done
    echo "    suites run: $(ls tests/test_*.py | wc -l), not green: $bad"
    [ $bad -eq 0 ]
}

names() {  # $1 = suite output, $2 = suite name -> sorted unique suite:first words
    grep -E '^  [^ ]' "$1" | awk -v s="$2" '{print s ":" $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'
}

echo
echo "=== baseline (unmutated copy)"
all_green || { echo "FI_WHEEL_OPS_1202: baseline not green, nothing injected"; exit 1; }

MISMATCH=0
SUMMARY=""

# mutate ID FILE LINE ORIGINAL SED_EXPR "PREDICTED NAMES" DESCRIPTION
mutate() {
    local id=$1 file=$2 line=$3 orig=$4 expr=$5 pred=$6 desc=$7
    local t name rc out nplus nminus judged="" crash="" bit=NO ok=1 restore got want
    echo
    echo "=== $id $desc"
    if [ "$(sed -n "${line}p" "$file")" != "$orig" ]; then
        echo "    target line moved: $file:$line is not: $orig" | safe
        echo "$id bit=NO mutated_lines=0 restore_sha=NOT_RUN PREDICTION_MISMATCH"
        MISMATCH=1; SUMMARY="$SUMMARY
$id NOT_RUN PREDICTION_MISMATCH"
        return
    fi
    echo "    $file:$line original: $(echo "$orig" | sed 's/^ *//')" | safe
    sed -i "${line}${expr}" "$file"
    nplus=$(diff "$PRISTINE/$file" "$file" | grep -c '^>')
    nminus=$(diff "$PRISTINE/$file" "$file" | grep -c '^<')
    [ "$nplus" = 1 ] && [ "$nminus" = 1 ] || ok=0
    echo "    $file:$line mutated:  $(sed -n "${line}p" "$file" | sed 's/^ *//')" | safe
    for t in tests/test_*.py; do
        name=$(basename "$t" .py); name=${name#test_}
        out="$W/out.$name"
        $PY "$t" </dev/null >| "$out" 2>&1; rc=$?
        if grep -q 'Traceback (most recent call last)' "$out"; then
            crash="$crash $name"; bit=YES; ok=0; continue
        fi
        if [ $rc -ne 0 ] || ! tail -1 "$out" | grep -q '^PASS'; then
            bit=YES
            judged="$judged $(names "$out" "$name")"
            echo "    $name: $(tail -1 "$out")" | safe
        fi
    done
    cp -p "$PRISTINE/$file" "$file"
    if sha256sum -c "$W/sources.sha256" >/dev/null 2>&1; then restore=OK; else restore=FAIL; ok=0; fi
    got=$(echo $judged | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    want=$(echo $pred | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    [ "$got" = "$want" ] || ok=0
    [ $bit = YES ] || ok=0
    echo "$id bit=$bit mutated_lines=$nplus restore_sha=$restore"
    echo "    failing:   ${got:-none}"
    echo "    predicted: ${want:-none}"
    [ -n "$crash" ] && echo "    CRASH in:$crash"
    if [ $ok -eq 1 ]; then word=all_predictions_match; else word=PREDICTION_MISMATCH; MISMATCH=1; fi
    echo "    $id RESULT: $word"
    SUMMARY="$SUMMARY
$id bit=$bit mutated_lines=$nplus restore_sha=$restore $word"
}

# ---- T1 F12 (forgetrader/journal_report.py) ----------------------------------
mutate M1 forgetrader/journal_report.py 400 '    if any(t > order_ts for t in run_ts):' \
    's/if any(t > order_ts for t in run_ts):/if any(t >= order_ts for t in run_ts):/' \
    "journal_report:L3" \
    "strictly later becomes later-or-equal"

mutate M2 forgetrader/journal_report.py 129 'NOT_DISCREPANCY = frozenset({"LAG"})' \
    's/NOT_DISCREPANCY = frozenset({"LAG"})/NOT_DISCREPANCY = frozenset({"LAG", "STUCK_PENDING"})/' \
    "journal_report:L2" \
    "STUCK_PENDING not a discrepancy"

mutate M3 forgetrader/journal_report.py 129 'NOT_DISCREPANCY = frozenset({"LAG"})' \
    's/NOT_DISCREPANCY = frozenset({"LAG"})/NOT_DISCREPANCY = frozenset()/' \
    "journal_report:C journal_report:L1 journal_report:L3 journal_report:L6" \
    "LAG counted as a discrepancy"

# ---- T3 backup (deploy/backup.py) --------------------------------------------
mutate M4 deploy/backup.py 229 '        if _sha256(p) != want_sha:' \
    's/if _sha256(p) != want_sha:/if False:/' \
    "backup:BX" \
    "--verify skips the sha256 compare"

mutate M5 deploy/backup.py 51 'KEEP = 14' \
    's/KEEP = 14/KEEP = 15/' \
    "backup:BK" \
    "keep 14 becomes 15"

mutate M6 deploy/backup.py 106 '        json.loads(data)' \
    's/json.loads(data)/pass/' \
    "backup:BR3" \
    "invalid-JSON refusal removed"

# ---- T2 notify (deploy/notify.py) --------------------------------------------
mutate M7 deploy/notify.py 27 'sys.path.append(str(Path(__file__).resolve().parent))' \
    's/sys.path.append(str(Path(__file__).resolve().parent))/sys.path.insert(0, str(Path(__file__).resolve().parent))/' \
    "notify:NA" \
    "append back to insert(0)"

echo
echo "=== SUMMARY"
echo "$SUMMARY" | sed '/^$/d'
echo
echo "=== FINAL sha256sum -c (every mutated source restored in the copy)"
sha256sum -c "$W/sources.sha256"; SHA_RC=$?
echo "=== source tree untouched (sha256sum -c in $SRC)"
(cd "$SRC" && sha256sum -c "$W/src_tree.sha256"); SRC_RC=$?
echo "=== all suites after the last restore"
all_green; GREEN_RC=$?
echo "sha256 copy exit=$SHA_RC source exit=$SRC_RC final suites exit=$GREEN_RC"
if [ $MISMATCH -eq 0 ] && [ $SHA_RC -eq 0 ] && [ $SRC_RC -eq 0 ] && [ $GREEN_RC -eq 0 ]; then
    echo "FI_WHEEL_OPS_1202: all 7 mutations bit as predicted, every source restored, suites green"
    exit 0
fi
echo "FI_WHEEL_OPS_1202: FINDING - see PREDICTION_MISMATCH / CRASH / sha256 / suite lines above"
exit 1
