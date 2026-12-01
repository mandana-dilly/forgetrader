#!/usr/bin/env bash
# Brief wheel-tidy-1201 Tier 1 fault injection (T1 share leg, T3 notify).
# Run AS forgedev from anywhere:  bash tests/fi/fi_wheel_tidy_1201.sh
# Same harness as tests/fi/fi_report_fixes.sh: everything runs in a temp copy of
# this tree (tracked files only, .venv linked in because test_ops uses ROOT/.venv);
# the tree it lives in is never mutated. Per mutation: check the target line still
# holds the expected original text, sed -i ONE line-addressed change, count
# mutated_lines (must be 1), run ALL suites, cp restore from the pristine copy,
# sha256sum -c. A test NAME is the first word of a suite's failure line (T1c,
# NP, ...). Judged: the set of failing names of this brief's tests (T1* in
# test_journal_report, N* in test_notify) must equal the predicted set, and no
# suite may crash. Every other failing name is printed for review, not judged.
# Predictions are registered here before the first run and never edited after it.
# The brief predicts M1 = T1b T1c; registered here is T1b T1c T1e, because T1e's
# call OPTRD is -100 and M1 makes every call -100 a qty mismatch too.
# M4 and M5 (T2) are not run: T2 is BLOCKED (docs/findings/RECON_wheel-tidy-1201.md).
# Output lines translate the less-than and greater-than characters to underscores.
set -u
SRC=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d /tmp/fi_wheel_tidy_1201.XXXXXX)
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

SOURCES="forgetrader/journal_report.py deploy/notify.py"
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

names() {  # $1 = suite output -> sorted unique first words of its failure lines
    grep -E '^  [^ ]' "$1" | awk '{print $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'
}

echo
echo "=== baseline (unmutated copy)"
all_green || { echo "FI_WHEEL_TIDY_1201: baseline not green, nothing injected"; exit 1; }

MISMATCH=0
SUMMARY=""

# mutate ID FILE LINE ORIGINAL SED_EXPR "PREDICTED NAMES" DESCRIPTION
mutate() {
    local id=$1 file=$2 line=$3 orig=$4 expr=$5 pred=$6 desc=$7
    local t name rc out nplus nminus judged="" other="" crash="" bit=NO ok=1 restore got want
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
            case $name in
                journal_report) judged="$judged $(names "$out" | tr ' ' '\n' | grep -E '^T1' | tr '\n' ' ')"
                                other="$other $name:[$(names "$out" | tr ' ' '\n' | grep -vE '^T1' | tr '\n' ' ' | sed 's/ $//')]" ;;
                notify)         judged="$judged $(names "$out" | tr ' ' '\n' | grep -E '^N' | tr '\n' ' ')"
                                other="$other $name:[$(names "$out" | tr ' ' '\n' | grep -vE '^N' | tr '\n' ' ' | sed 's/ $//')]" ;;
                *)              other="$other $name:[$(names "$out")] ($(tail -1 "$out"))" ;;
            esac
        fi
    done
    cp -p "$PRISTINE/$file" "$file"
    if sha256sum -c "$W/sources.sha256" >/dev/null 2>&1; then restore=OK; else restore=FAIL; ok=0; fi
    got=$(echo $judged | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    want=$(echo $pred | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ' | sed 's/ $//')
    [ "$got" = "$want" ] || ok=0
    [ $bit = YES ] || ok=0
    echo "$id bit=$bit mutated_lines=$nplus restore_sha=$restore"
    echo "    failing (judged):    ${got:-none}"
    echo "    predicted:           ${want:-none}"
    echo "    failing (not judged):${other:- none}" | safe
    [ -n "$crash" ] && echo "    CRASH in:$crash"
    if [ $ok -eq 1 ]; then word=all_predictions_match; else word=PREDICTION_MISMATCH; MISMATCH=1; fi
    echo "    $id RESULT: $word"
    SUMMARY="$SUMMARY
$id bit=$bit mutated_lines=$nplus restore_sha=$restore $word"
}

# ---- T1 OPASN share leg (forgetrader/journal_report.py) ----------------------
mutate M1 forgetrader/journal_report.py 463 '    if (shares > 0) != (ev["symbol"][-9] == "P"):' \
    's/(ev\["symbol"\]\[-9\] == "P")/(ev["symbol"][-9] in "PC")/' \
    "T1b T1c T1e" \
    "call expected sign flipped to + (every OPTRD must be positive)"

mutate M2 forgetrader/journal_report.py 476 '    return price == Decimal(ev["symbol"][-8:]).scaleb(-3)' \
    's/return price == Decimal(ev\["symbol"\]\[-8:\]).scaleb(-3)/return True/' \
    "T1e" \
    "price compare disabled"

mutate M3 forgetrader/journal_report.py 488 '        return ["ASSIGN_NO_SHARE_TRADE"]' \
    's/return \["ASSIGN_NO_SHARE_TRADE"\]/return []/' \
    "T1f" \
    "missing OPTRD treated as OK"

echo
echo "=== M4 SKIPPED: T2 BLOCKED (strictly-later runs row)"
echo "=== M5 SKIPPED: T2 BLOCKED (STUCK_PENDING as a discrepancy)"

# ---- T3 notify (deploy/notify.py) --------------------------------------------
mutate M6 deploy/notify.py 30 'PREFIX = "[forge] "' \
    's/PREFIX = "\[forge\] "/PREFIX = ""/' \
    "NP" \
    "notify prefix removed"

echo
echo "=== SUMMARY"
echo "$SUMMARY" | sed '/^$/d'
echo "M4 SKIPPED T2 BLOCKED"
echo "M5 SKIPPED T2 BLOCKED"
echo
echo "=== FINAL sha256sum -c (every mutated source restored in the copy)"
sha256sum -c "$W/sources.sha256"; SHA_RC=$?
echo "=== source tree untouched (sha256sum -c in $SRC)"
(cd "$SRC" && sha256sum -c "$W/src_tree.sha256"); SRC_RC=$?
echo "=== all suites after the last restore"
all_green; GREEN_RC=$?
echo "sha256 copy exit=$SHA_RC source exit=$SRC_RC final suites exit=$GREEN_RC"
if [ $MISMATCH -eq 0 ] && [ $SHA_RC -eq 0 ] && [ $SRC_RC -eq 0 ] && [ $GREEN_RC -eq 0 ]; then
    echo "FI_WHEEL_TIDY_1201: all 4 mutations bit as predicted, every source restored, suites green"
    exit 0
fi
echo "FI_WHEEL_TIDY_1201: FINDING - see PREDICTION_MISMATCH / CRASH / sha256 / suite lines above"
exit 1
