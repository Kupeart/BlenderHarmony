#!/bin/bash
# Run the Blender Harmony test suite in background Blender (4 at a time).
#   BLENDER=/path/to/blender ./tests/run_tests.sh [log dir]
# The add-on must be installed (or linked) as the extension bl_ext.user_default.blender_harmony.
# Each test prints PASS / FAIL lines; a summary lands in <log dir>/summary.txt.
BLENDER=${BLENDER:-blender}
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/tmp/bh_tests/suite}
mkdir -p "$OUT" /tmp/bh_tests/tmp/refmedia /tmp/bh_tests/def
export TMPDIR=/tmp/bh_tests/tmp          # Blender's autosave / temp files stay out of your own temp folder
cd "$HERE"
ls test_*.py | xargs -P 4 -I{} sh -c 'timeout 300 '"$BLENDER"' -b --python "$PWD/{}" > "'"$OUT"'/{}.log" 2>&1'
for f in "$OUT"/*.log; do
  echo "$(basename "$f" .py.log) ok=$(grep -c '^PASS' "$f") fail=$(grep -c '^FAIL' "$f") tb=$(grep -c Traceback "$f")"
done > "$OUT/summary.txt"
grep -v "fail=0 tb=0$" "$OUT/summary.txt"; echo "tests: $(wc -l < "$OUT/summary.txt")"
