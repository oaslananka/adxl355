#!/usr/bin/env bash
# Regression tests for scripts/retry.sh. Runs without real pauses.
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
RETRY="$REPO_ROOT/scripts/retry.sh"

tmpdir="$(mktemp -d)"
trap 'rm -rf -- "$tmpdir"' EXIT

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

assert_eq() {
  local case_name="$1" expected="$2" actual="$3"
  if [ "$expected" != "$actual" ]; then
    printf 'FAIL: %s: expected %s, got %s\n' "$case_name" "$expected" "$actual" >&2
    exit 1
  fi
}

assert_file_eq() {
  local case_name="$1" expected="$2" path="$3"
  local actual
  actual="$(cat -- "$path")"
  assert_eq "$case_name" "$expected" "$actual"
}

assert_grep() {
  local case_name="$1" pattern="$2" path="$3"
  if ! grep -Fq -- "$pattern" "$path"; then
    printf 'FAIL: %s: missing %s\n' "$case_name" "$pattern" >&2
    printf '--- stderr ---\n' >&2
    cat -- "$path" >&2
    exit 1
  fi
}

# Case 1: fails twice and then succeeds -> exit 0 after exactly 3 runs.
case_name="fails twice then succeeds exits 0 after exactly 3 runs"
counter="$tmpdir/counter.txt"
stderr="$tmpdir/case1.stderr"
probe="$tmpdir/probe_succeed_on_third.sh"
cat > "$probe" << 'PROBE'
#!/usr/bin/env bash
set -euo pipefail
n=0
if [ -f "$1" ]; then n=$(cat -- "$1"); fi
n=$((n + 1))
printf "%s" "$n" > "$1"
[ "$n" -ge 3 ]
PROBE
chmod +x "$probe"
if "$RETRY" --attempts 4 --pauses "0 0 0" -- "$probe" "$counter" \
  >"$tmpdir/case1.stdout" 2>"$stderr"; then
  status=0
else
  status=$?
fi
assert_eq "$case_name: exit status" "0" "$status"
assert_file_eq "$case_name: attempt count" "3" "$counter"
assert_grep "$case_name" "attempt 1 of 4 failed" "$stderr"
assert_grep "$case_name" "attempt 2 of 4 failed" "$stderr"

# Case 2: never succeeds -> command exit status preserved after exactly N attempts,
# and each attempt is named on stderr.
case_name="never succeeds keeps exit status 42 after exactly 3 attempts"
counter="$tmpdir/counter2.txt"
stderr="$tmpdir/case2.stderr"
fail_cmd="$tmpdir/fail_42.sh"
cat > "$fail_cmd" << 'PROBE'
#!/usr/bin/env bash
set -euo pipefail
printf x >> "$1"
exit 42
PROBE
chmod +x "$fail_cmd"
if "$RETRY" --attempts 3 --pauses "0 0" -- "$fail_cmd" "$counter" \
  >"$tmpdir/case2.stdout" 2>"$stderr"; then
  status=0
else
  status=$?
fi
assert_eq "$case_name: exit status" "42" "$status"
assert_file_eq "$case_name: attempt count" "xxx" "$counter"
assert_grep "$case_name" "attempt 1 of 3 failed" "$stderr"
assert_grep "$case_name" "attempt 2 of 3 failed" "$stderr"
assert_grep "$case_name" "attempt 3 of 3 failed" "$stderr"

# Case 3: arguments with spaces arrive unchanged.
case_name="arguments with spaces arrive unchanged"
out="$tmpdir/argv.txt"
stderr="$tmpdir/case3.stderr"
argv_cmd="$tmpdir/record_argv.sh"
cat > "$argv_cmd" << 'PROBE'
#!/usr/bin/env bash
set -euo pipefail
out="$1"
shift
printf "%s\n" "$@" > "$out"
PROBE
chmod +x "$argv_cmd"
if "$RETRY" --attempts 1 --pauses "" -- "$argv_cmd" "$out" "two words" "three four" \
  >"$tmpdir/case3.stdout" 2>"$stderr"; then
  status=0
else
  status=$?
fi
assert_eq "$case_name: exit status" "0" "$status"
expected_argv="$(printf '%s\n%s\n' 'two words' 'three four')"
actual_argv="$(cat -- "$out")"
assert_eq "$case_name: argv" "$expected_argv" "$actual_argv"

# Case 4: wrong use -> exit 2 and never runs the command.
run_wrong_use() {
  local name="$1"
  shift
  local marker err
  marker="$tmpdir/marker-$(printf '%s' "$name" | tr ' /' '__').txt"
  err="$tmpdir/err-$(printf '%s' "$name" | tr ' /' '__').txt"
  rm -f -- "$marker"
  if "$@" >"$tmpdir/wrong.stdout" 2>"$err"; then
    status=0
  else
    status=$?
  fi
  assert_eq "$name: exit status" "2" "$status"
  if [ -e "$marker" ]; then
    fail "$name: command ran but should not have"
  fi
}

run_wrong_use "no command" \
  "$RETRY" --attempts 2 --pauses "0"

touch_cmd="$tmpdir/touch_marker.sh"
cat > "$touch_cmd" << 'PROBE'
#!/usr/bin/env bash
set -euo pipefail
touch -- "$1"
PROBE
chmod +x "$touch_cmd"

run_wrong_use "pause is not a number" \
  "$RETRY" --attempts 2 --pauses "5 nope 30" -- "$touch_cmd" "$tmpdir/marker-pause_is_not_a_number.txt"

run_wrong_use "attempts is not a number" \
  "$RETRY" --attempts abc --pauses "0" -- "$touch_cmd" "$tmpdir/marker-attempts_is_not_a_number.txt"

printf 'ok: %s\n' "retry.sh tests passed"
