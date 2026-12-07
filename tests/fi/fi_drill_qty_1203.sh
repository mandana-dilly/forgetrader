#!/usr/bin/env bash
# Brief drill-qty-1203 (Tier 2) fault injection: finding F14, drill B step 5d qty.
# Run AS forgedev from anywhere:  bash tests/fi/fi_drill_qty_1203.sh
# Same harness as tests/fi/fi_wheel_ops_1202.sh: everything runs in a temp copy
# of this tree (tracked files only, .venv linked in because test_ops uses
# ROOT/.venv); the tree it lives in is never mutated. Per mutation: check the
# target line still holds the expected original text, sed -i ONE line-addressed
# change, count mutated_lines (must be 1), run ALL suites, cp restore from the
# pristine copy, sha256sum -c. Judged: the set of failing suite:name across
# EVERY suite must equal the predicted set, no suite may crash, and every
# REQUIRED line must appear verbatim in test_recovery_drill's output (the
# suite prints the 5d program it extracted from the doc and the qty types it
# read, so each mutation shows the state it reached).
#
# Predictions are registered here before the first run and never edited after it.
#
# Code facts the predictions rest on (base 3ec35ed): the FakeBroker
# (tests/test_forced_paths.py:147) ALREADY hands qty over as str, the SDK type;
# read_broker_financials converts every position qty with _safe_int =
# int(float(qty)) (forgetrader_state.py:421-425, 782), so the 5d expression
# sees int -1 whatever type the fake hands over.
#
# M1 doc reverted to p[0]['qty'] == -1, fake str (unchanged).
#    Brief predicts: CSP_OPEN scenario FAILS.
#    Registered here: NO suite fails; CSP_OPEN passes (read_broker_financials
#    returns int -1, so == -1 holds). A pass here is the F14 disagreement shown
#    in bytes: at this code the old 5d line cannot refuse on qty type.
# M2 fake int (qty=q), doc fixed (float).
#    Brief and here: all 6 scenarios PASS, no suite fails (every suite meets
#    the fake's qty only through _safe_int).
# M3 fake str, doc fixed, N1's wrong contract_symbol changed to another wrong
#    one (strike 48 instead of 46). Brief and here: N1 still exits 4 with
#    HALT:snapshot unexpected position BAC261218P00047000 qty -1; no suite
#    fails. REGRESSION GUARD, not a bite: it shows the float() fix leaves the
#    wrong-contract refusal intact, nothing in it is expected to fail.
# Output lines translate the less-than and greater-than characters to underscores.
set -u
SRC=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d /tmp/fi_drill_qty_1203.XXXXXX)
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

SOURCES="docs/drills/RECOVERY_DRILL_B.md tests/test_forced_paths.py tests/test_recovery_drill.py"
for f in $SOURCES; do
    mkdir -p "$PRISTINE/$(dirname "$f")"
    cp -p "$f" "$PRISTINE/$f"
done
sha256sum $SOURCES >| "$W/sources.sha256"
cat "$W/sources.sha256"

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
all_green || { echo "FI_DRILL_QTY_1203: baseline not green, nothing injected"; exit 1; }

MISMATCH=0
SUMMARY=""

# mutate ID FILE LINE ORIGINAL_SUBSTRING SED_EXPR "PREDICTED NAMES" REQUIRED_LINES DESCRIPTION
# REQUIRED_LINES: newline-separated lines that must appear verbatim in
# test_recovery_drill's output.
mutate() {
    local id=$1 file=$2 line=$3 orig=$4 expr=$5 pred=$6 required=$7 desc=$8
    local t name rc out nplus nminus judged="" crash="" bit=NO ok=1 restore got want req
    echo
    echo "=== $id $desc"
    if [ "$(sed -n "${line}p" "$file" | grep -cF -- "$orig")" != 1 ]; then
        echo "    target line moved: $file:$line does not hold: $orig" | safe
        echo "$id bit=NO mutated_lines=0 restore_sha=NOT_RUN PREDICTION_MISMATCH"
        MISMATCH=1; SUMMARY="$SUMMARY
$id NOT_RUN PREDICTION_MISMATCH"
        return
    fi
    echo "    $file:$line original holds: $orig" | safe
    sed -i "${line}${expr}" "$file"
    nplus=$(diff "$PRISTINE/$file" "$file" | grep -c '^>')
    nminus=$(diff "$PRISTINE/$file" "$file" | grep -c '^<')
    [ "$nplus" = 1 ] && [ "$nminus" = 1 ] || ok=0
    echo "    mutated_lines=$nplus"
    diff "$PRISTINE/$file" "$file" | grep '^[<>]' | cut -c1-240 | sed 's/^/    /' | safe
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
    echo "    test_recovery_drill output (5d / CSP_OPEN / N1 / N2 / last line):"
    grep -E '^doc 5d|^D-CSP_OPEN|^N1 |^N2 |^  D-CSP_OPEN|^  N1|^  N2|^PASS|^FAIL' "$W/out.recovery_drill" \
        | cut -c1-300 | sed 's/^/      /' | safe
    while IFS= read -r req; do
        [ -z "$req" ] && continue
        if grep -qxF -- "$req" "$W/out.recovery_drill"; then
            echo "    required present: $req" | safe
        else
            echo "    REQUIRED MISSING: $req" | safe; ok=0
        fi
    done <<< "$required"
    cp -p "$PRISTINE/$file" "$file"
    if sha256sum -c "$W/sources.sha256" >/dev/null 2>&1; then restore=OK; else restore=FAIL; ok=0; fi
    got=$(echo $judged | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    want=$(echo $pred | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    [ "$got" = "$want" ] || ok=0
    echo "$id bit=$bit mutated_lines=$nplus restore_sha=$restore"
    echo "    failing:   ${got:-none}"
    echo "    predicted: ${want:-none}"
    [ -n "$crash" ] && echo "    CRASH in:$crash"
    if [ $ok -eq 1 ]; then word=all_predictions_match; else word=PREDICTION_MISMATCH; MISMATCH=1; fi
    echo "    $id RESULT: $word"
    SUMMARY="$SUMMARY
$id bit=$bit mutated_lines=$nplus restore_sha=$restore $word"
}

PASS_LINE='PASS: test_recovery_drill 6 scenarios (FLAT HOLDING rollback CSP_OPEN N1-wrong N2-missing), 106 assertions'
N1_LINE="N1 contract_symbol wrong: exit=4 runs=['dryrun:HALT:snapshot unexpected position BAC261218P00047000 qty -1']"

mutate M1 docs/drills/RECOVERY_DRILL_B.md 205 "float(p[0]['qty']) == -1 and not" \
    's/float(\(p.0...qty..\)) == -1/\1 == -1/' \
    "" \
    "doc 5d python: import re, forgetrader_state as fs; f=fs.read_broker_financials(); p=f['positions']; print(p[0]['symbol'] if len(p) == 1 and p[0]['qty'] == -1 and not f['open_orders'] and re.fullmatch('[A-Z]{1,6}[0-9]{6}P[0-9]{8}', p[0]['symbol']) else '')
D-CSP_OPEN qty: fake broker hands '-1' (str), read_broker_financials returns -1 (int)
$PASS_LINE" \
    "doc 5d reverted to p[0]['qty'] == -1, fake str (brief: CSP_OPEN FAILS; registered: PASS)"

mutate M2 tests/test_forced_paths.py 147 "qty=str(q)," \
    's/qty=str(q),/qty=q,/' \
    "" \
    "D-CSP_OPEN qty: fake broker hands -1 (int), read_broker_financials returns -1 (int)
$N1_LINE
$PASS_LINE" \
    "fake hands qty as int, doc fixed (all 6 scenarios PASS)"

mutate M3 tests/test_recovery_drill.py 428 '"BAC261218P00046000"' \
    's/"BAC261218P00046000"/"BAC261218P00048000"/' \
    "" \
    "D-CSP_OPEN qty: fake broker hands '-1' (str), read_broker_financials returns -1 (int)
$N1_LINE
$PASS_LINE" \
    "fake str, doc fixed, N1 contract_symbol another wrong strike (regression guard: N1 exits 4)"

echo
echo "=== final source check"
sha256sum -c "$W/sources.sha256"
echo
echo "SUMMARY:$SUMMARY"
if [ $MISMATCH -eq 0 ]; then
    echo "FI_DRILL_QTY_1203: all_predictions_match"
else
    echo "FI_DRILL_QTY_1203: PREDICTION_MISMATCH"
fi
exit $MISMATCH
