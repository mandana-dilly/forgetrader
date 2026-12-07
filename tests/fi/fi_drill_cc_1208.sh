#!/usr/bin/env bash
# Brief drill-cc-1208 fault injection: three single-line mutations of the
# drill doc's step 5e bash block (docs/drills/RECOVERY_DRILL_B.md:283), each
# deleting one of 5e's refusal checks.
# Run AS forgedev from anywhere:  bash tests/fi/fi_drill_cc_1208.sh
# Same harness as tests/fi/fi_wheel_ops_1202.sh: everything runs in a temp
# copy of this tree (tracked files only, .venv linked in because test_ops uses
# ROOT/.venv); the tree it lives in is never mutated. Per mutation: check the
# target line is the 5e block and holds the deleted text exactly once, sed -i
# ONE line-addressed change, count mutated_lines (must be 1), run ALL suites,
# cp restore from the pristine copy, sha256sum -c. A test NAME is
# suite:first word of a failure line. Judged: the set of failing names across
# EVERY suite must equal the predicted set exactly, the recovery_drill failed
# count must equal the predicted count, and no suite may crash.
# Predictions are registered here and in docs/prereg/DRILL_CC_1208.md before
# the first run and never edited after it.
# Output lines translate the less-than and greater-than characters to underscores.
set -u
SRC=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d /tmp/fi_drill_cc_1208.XXXXXX)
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

SOURCES="docs/drills/RECOVERY_DRILL_B.md"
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
all_green || { echo "FI_DRILL_CC_1208: baseline not green, nothing injected"; exit 1; }

MISMATCH=0
SUMMARY=""
DOC=docs/drills/RECOVERY_DRILL_B.md
LINE=283
MARK='cd ~/forgetrader-b && D=$(ls -1d ~/drill-b-* | tail -1) && [ "$(cat "$D"/STAGE)" = CC_OPEN ] && '

# mutate ID NEEDLE SED_EXPR "PREDICTED NAMES" PREDICTED_COUNT DESCRIPTION
mutate() {
    local id=$1 needle=$2 expr=$3 pred=$4 pcount=$5 desc=$6
    local t name rc out nplus nminus judged="" crash="" bit=NO ok=1 restore got want n count=NONE
    echo
    echo "=== $id $desc"
    n=$(sed -n "${LINE}p" "$DOC" | grep -o -F -- "$needle" | wc -l)
    if [ "$(sed -n "${LINE}p" "$DOC" | cut -c1-${#MARK})" != "$MARK" ] || [ "$n" != 1 ]; then
        echo "    target moved: $DOC:$LINE is not the 5e block or holds the needle $n times" | safe
        echo "$id bit=NO mutated_lines=0 restore_sha=NOT_RUN PREDICTION_MISMATCH"
        MISMATCH=1; SUMMARY="$SUMMARY
$id NOT_RUN PREDICTION_MISMATCH"
        return
    fi
    echo "    $DOC:$LINE delete: $needle" | safe
    sed -i "${LINE}${expr}" "$DOC"
    nplus=$(diff "$PRISTINE/$DOC" "$DOC" | grep -c '^>')
    nminus=$(diff "$PRISTINE/$DOC" "$DOC" | grep -c '^<')
    [ "$nplus" = 1 ] && [ "$nminus" = 1 ] || ok=0
    n=$(sed -n "${LINE}p" "$DOC" | grep -o -F -- "$needle" | wc -l)
    echo "    needle left on the line after sed: $n (expect 0)"
    [ "$n" = 0 ] || ok=0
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
            grep -E '^  [^ ]' "$out" | cut -c1-200 | safe
            [ "$name" = recovery_drill ] && count=$(tail -1 "$out" | sed -n 's/^FAIL: \([0-9]*\) failed of .*/\1/p')
        fi
    done
    cp -p "$PRISTINE/$DOC" "$DOC"
    if sha256sum -c "$W/sources.sha256" >/dev/null 2>&1; then restore=OK; else restore=FAIL; ok=0; fi
    got=$(echo $judged | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    want=$(echo $pred | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    [ "$got" = "$want" ] || ok=0
    [ "$count" = "$pcount" ] || ok=0
    [ $bit = YES ] || ok=0
    echo "$id bit=$bit mutated_lines=$nplus restore_sha=$restore"
    echo "    failing:   ${got:-none} (recovery_drill failed count $count)"
    echo "    predicted: ${want:-none} (recovery_drill failed count $pcount)"
    [ -n "$crash" ] && echo "    CRASH in:$crash"
    if [ $ok -eq 1 ]; then word=all_predictions_match; else word=PREDICTION_MISMATCH; MISMATCH=1; fi
    echo "    $id RESULT: $word"
    SUMMARY="$SUMMARY
$id bit=$bit mutated_lines=$nplus restore_sha=$restore $word"
}

mutate M1 ' [ "$BK" = "$K" ] &&' 's/ \[ "\$BK" = "\$K" \] &&//' \
    "recovery_drill:N4" 2 \
    "5e cost_basis check removed (copy basis vs last put strike)"

mutate M2 ' [ "$S" = 100 ] &&' 's/ \[ "\$S" = 100 \] &&//' \
    "recovery_drill:N6" 2 \
    "5e 100-shares check removed"

mutate M3 ' [ "$N" \< "$E" ] &&' 's/ \[ "\$N" \\< "\$E" \] &&//' \
    "recovery_drill:N7" 2 \
    "5e expiry guard removed"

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
    echo "FI_DRILL_CC_1208: all 3 mutations bit as predicted, every source restored, suites green"
    exit 0
fi
echo "FI_DRILL_CC_1208: FINDING - see PREDICTION_MISMATCH / CRASH / sha256 / suite lines above"
exit 1
