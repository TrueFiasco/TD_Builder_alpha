#!/usr/bin/env bash
# Ticket 178, PROOF ONLY, never merged. One lane of the proof job of .github/workflows/ci.yml.
#   LANE   hermpair-N | pair-N | time-N | herm-N | order-SEED | hermorder-SEED | measure-N | files | pack-N | gc-on | gc-freeze | hermgc-on | hermgc-freeze | tmpf-N | hermtmpf-N | both-SEED | asserts-head | asserts-base
#   FILES  the touched test files (for the lane "files")
# The commit to test is the working folder; the plugins are in $RUNNER_TEMP/t178, the commit to
# compare with in $RUNNER_TEMP/base. Results go to $RUNNER_TEMP/out.
set -uo pipefail
T="$(cygpath -m "$RUNNER_TEMP")"
export PYTHONPATH="$T/t178" PYTHONIOENCODING=utf-8
OUT="$T/out"; mkdir -p "$OUT"
OLDTMP="$(cygpath -w "${TEMP:-/tmp}")"
ALL="tests/engine tests/unit"
NOKB='not requires_kb'
clean() { find tests -name __pycache__ -type d -prune -exec rm -rf {} + ; }
bad=0
case "$LANE" in
  time*)      python -m pytest $ALL -q --durations=60 ; bad=$? ;;
  herm-*)     python -m pytest $ALL -m "$NOKB" -q --durations=60 ; bad=$? ;;
  order*)     T178_SEED="${LANE#*-}" python -m pytest $ALL -q -p t178_order --durations=25 ; bad=$? ;;
  hermorder*) T178_SEED="${LANE#*-}" python -m pytest $ALL -m "$NOKB" -q -p t178_order --durations=25 ; bad=$? ;;
  measure*)   T178_OUT="$OUT/t178-$LANE.json" python -m pytest $ALL -q -p t178_measure --durations=60 ; bad=$? ;;
  pack*)      # a stand-in for the packing tool, as on a computer with TouchDesigner: who calls it?
    mkdir -p "$RUNNER_TEMP/pack"
    printf '@echo off\r\n(for /L %%%%i in (1,1,12) do @echo a stand-in) > "%%~dpn1"\r\n' > "$RUNNER_TEMP/pack/toecollapse.cmd"
    cat "$RUNNER_TEMP/pack/toecollapse.cmd"
    TD_TOECOLLAPSE="$T/pack/toecollapse.cmd" T178_OUT="$OUT/t178-$LANE.json" python -m pytest $ALL -q -p t178_measure --durations=60 ; bad=$? ;;
  hermgcset*|gcset*)   # the collector's settings in turn on this one machine
    case "$LANE" in hermgcset*) M="$NOKB"; N=2 ;; *) M="requires_kb or not requires_kb"; N=1 ;; esac
    for i in $(seq 1 $N); do for how in $FILES; do
      T178_GC=$how python -m pytest $ALL -m "$M" -q -p t178_gc -p t178_sums > "$OUT/gc-$how-$i.txt" 2>&1 || { bad=1; tail -60 "$OUT/gc-$how-$i.txt"; }
      grep -E "^SUMS| in [0-9.]+s|^t178 gc: " "$OUT/gc-$how-$i.txt" | cut -c1-700 | sed "s/^/GC $how $i: /"
    done; done ;;
  hermopts*|opts*)   # one option of pytest after the other (FILES) on this one machine
    case "$LANE" in hermopts*) M="$NOKB"; N=2 ;; *) M="requires_kb or not requires_kb"; N=1 ;; esac
    for i in $(seq 1 $N); do for how in $FILES; do
      python -m pytest $ALL -m "$M" -q -p t178_sums $how > "$OUT/opt$how-$i.txt" 2>&1 || { bad=1; tail -60 "$OUT/opt$how-$i.txt"; }
      grep -E "^SUMS| in [0-9.]+s" "$OUT/opt$how-$i.txt" | cut -c1-300 | sed "s/^/OPT $how $i: /"
    done; done ;;
  hermtemp*|temp*)   # the temp folders on the drive of the user, then on the drive of the checkout
    case "$LANE" in hermtemp*) M="$NOKB"; N=2 ;; *) M="requires_kb or not requires_kb"; N=1 ;; esac
    for i in $(seq 1 $N); do for how in checkout user; do
      if [ $how = checkout ]; then mkdir -p "$RUNNER_TEMP/tt"; export TMP="$RUNNER_TEMP\\tt" TEMP="$RUNNER_TEMP\\tt"; else export TMP="$OLDTMP" TEMP="$OLDTMP"; fi
      python -c "import tempfile; print('TEMP $how:', tempfile.gettempdir())"
      python -m pytest $ALL -m "$M" -q -p t178_sums > "$OUT/temp-$how-$i.txt" 2>&1 || { bad=1; tail -60 "$OUT/temp-$how-$i.txt"; }
      grep -E "^SUMS| in [0-9.]+s" "$OUT/temp-$how-$i.txt" | cut -c1-300 | sed "s/^/TEMP $how $i: /"
    done; done ;;
  hermprof*|prof*)   # where the time goes, function by function (main thread)
    case "$LANE" in hermprof*) M="$NOKB" ;; *) M="requires_kb or not requires_kb" ;; esac
    WHAT="$ALL"; [ "$FILES" != "-" ] && WHAT="$FILES"
    python -m cProfile -o "$OUT/$LANE.prof" -m pytest $WHAT -m "$M" -q | tail -3 ; bad=${PIPESTATUS[0]}
    python "$T/t178/t178_prof.py" "$OUT/$LANE.prof" ;;
  hermthreads*) python -m pytest $ALL -m "$NOKB" -q -p t178_threads ; bad=$? ;;
  threads*)   python -m pytest $ALL -q -p t178_threads ; bad=$? ;;
  hermopens*) python -m pytest $ALL -m "$NOKB" -q -p t178_opens ; bad=$? ;;
  opens*)     python -m pytest $ALL -q -p t178_opens ; bad=$? ;;
  unit*)      python "$T/t178/t178_unit_costs_a.py"; python "$T/t178/t178_unit_costs_b.py" 3
              powershell -NoProfile -Command '$s = Get-MpComputerStatus; "real-time scan $($s.RealTimeProtectionEnabled)"' ;;
  gc-*)       T178_GC="${LANE#*-}" python -m pytest $ALL -q -p t178_gc ; bad=$? ;;
  hermgc-*)   T178_GC="${LANE#*-}" python -m pytest $ALL -m "$NOKB" -q -p t178_gc ; bad=$? ;;
  tmpf-*)     python -m pytest $ALL -q -o tmp_path_retention_policy=failed ; bad=$? ;;
  hermtmpf-*) python -m pytest $ALL -m "$NOKB" -q -o tmp_path_retention_policy=failed ; bad=$? ;;
  both-*)     T178_SEED="${LANE#*-}" T178_ASSERTS="$OUT/asserts-head.json" python -m pytest $ALL -q -p t178_order -p t178_asserts -o enable_assertion_pass_hook=true ; bad=$? ;;
  asserts-head) T178_ASSERTS="$OUT/asserts-head.json" python -m pytest $ALL -q -p t178_asserts -o enable_assertion_pass_hook=true ; bad=$? ;;
  asserts-base) cd "$RUNNER_TEMP/base" && T178_ASSERTS="$OUT/asserts-base.json" python -m pytest $ALL -q -p t178_asserts -o enable_assertion_pass_hook=true ; bad=$? ;;
  hermpair*|pair*)   # both commits in turn on this one machine
    case "$LANE" in hermpair*) M="$NOKB"; N=2 ;; *) M="requires_kb or not requires_kb"; N=1 ;; esac
    for i in $(seq 1 $N); do
      for which in before after; do
        [ $which = before ] && D="$RUNNER_TEMP/base" || D="$PWD"
        rm -rf "$(cygpath -u "$OLDTMP")"/pytest-of-*
        ( cd "$D" && python -m pytest $ALL -m "$M" -q -p t178_sums > "$OUT/$which-$i.txt" 2>&1 ) || { bad=1; tail -60 "$OUT/$which-$i.txt"; }
        grep -E "^SUMS| in [0-9.]+s" "$OUT/$which-$i.txt" | sed "s/^/PAIR $which $i: /"
      done
    done ;;
  kbstart*)   # what a starting server reads
    for i in 1 2; do python "$T/t178/t178_start.py" 2>/dev/null | grep "^START" ; done ;;
  hermcommonpair*|commonpair*|hermsamepair*|samepair*)   # the commit to compare with as its lane ran then (temp folders on the drive of the user),
    # the commit to test as the lane runs now (on the drive of the checkout); the tests both have
    case "$LANE" in herm*) M="$NOKB"; N=4 ;; *) M="requires_kb or not requires_kb"; N=2 ;; esac
    A=""; B=""
    for i in $(seq 1 $N); do
      [ $((i % 2)) = 1 ] && TURN="before after" || TURN="after before"   # neither is always the second one
      for which in $TURN; do
        rm -rf "$RUNNER_TEMP/tt" "$(cygpath -u "$OLDTMP")"/pytest-of-* ; mkdir -p "$RUNNER_TEMP/tt"
        [ $which = before ] && D="$RUNNER_TEMP/base" || D="$PWD"
        # samepair: both write on the drive of the checkout; commonpair: the first as its lane ran then
        case "$which $LANE" in "before "*common*) export TMP="$OLDTMP" TEMP="$OLDTMP" ;; *) export TMP="$RUNNER_TEMP\\tt" TEMP="$RUNNER_TEMP\\tt" ;; esac
        ( cd "$D" && T178_EACH="$OUT/$which-$i.json" python -m pytest $ALL -m "$M" -q -p t178_each > "$OUT/$which-$i.txt" 2>&1 ) || { bad=1; tail -60 "$OUT/$which-$i.txt"; }
        grep -E " in [0-9.]+s" "$OUT/$which-$i.txt" | tail -1 | sed "s/^/PAIR $which $i: /"
        [ $which = before ] && A="$A $OUT/$which-$i.json" || B="$B $OUT/$which-$i.json"
      done
    done
    python "$T/t178/t178_common.py" $A -- $B ;;
  hermxdist*|xdist*)   # the same lane in one process, then in several at a time (pytest-xdist)
    case "$LANE" in hermxdist*) M="$NOKB" ;; *) M="requires_kb or not requires_kb" ;; esac
    pip install -q pytest-xdist
    export TMP="$RUNNER_TEMP\\tt" TEMP="$RUNNER_TEMP\\tt"
    for how in one several one several; do
      rm -rf "$RUNNER_TEMP/tt"; mkdir -p "$RUNNER_TEMP/tt"
      [ $how = one ] && X="-p no:xdist" || X="-n ${LANE#*-} --dist loadfile"
      python -m pytest $ALL -m "$M" -q $X > "$OUT/x-$how.txt" 2>&1 || { bad=1; tail -80 "$OUT/x-$how.txt"; }
      grep -E " in [0-9.]+s" "$OUT/x-$how.txt" | tail -1 | sed "s/^/PAIR $how: /"
    done ;;
  hermmeasure*) T178_OUT="$OUT/t178-$LANE.json" python -m pytest $ALL -m "$NOKB" -q -p t178_measure --durations=60 ; bad=$? ;;
  files)
    for f in $FILES; do
      echo "== by itself: $f"
      python -m pytest "$f" -q --durations=5 || bad=1
      echo "== by itself, in a random order: $f"
      T178_SEED=7 python -m pytest "$f" -q -p t178_order || bad=1
    done
    clean
    echo "== the assertions, the commit to test"
    T178_ASSERTS="$OUT/files-head.json" python -m pytest $FILES -q -p t178_asserts -o enable_assertion_pass_hook=true || bad=1
    echo "== the assertions, the commit to compare with"
    OLD=""; for f in $FILES; do [ -e "$RUNNER_TEMP/base/$f" ] && OLD="$OLD $f"; done
    [ -z "$OLD" ] && echo "all of these files are new" && exit $bad
    ( cd "$RUNNER_TEMP/base" && T178_ASSERTS="$OUT/files-base.json" python -m pytest $OLD -q -p t178_asserts -o enable_assertion_pass_hook=true ) || bad=1
    python "$T/t178/t178_compare.py" "$OUT/files-base.json" "$OUT/files-head.json" ;;
  *) echo "no such lane: $LANE"; bad=2 ;;
esac
exit $bad
