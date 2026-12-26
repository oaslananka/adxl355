#!/usr/bin/env bash
# Run a command with a bounded number of attempts and growing pauses so a
# short network failure does not fail a CI step. After the last attempt the
# script exits with the command's own exit status, so a real defect still
# fails the step. Usage:
#   scripts/retry.sh [--attempts N] [--pauses "S ..."] -- command [args...]
set -euo pipefail

attempts=4
pauses=(5 15 30)
usage='usage: scripts/retry.sh [--attempts N] [--pauses "S ..."] -- command [args...]'

while (($# > 0)); do
  case "$1" in
    --attempts)
      if (($# < 2)); then printf '%s\n' "$usage" >&2; exit 2; fi
      attempts="$2"
      shift 2
      ;;
    --pauses)
      if (($# < 2)); then printf '%s\n' "$usage" >&2; exit 2; fi
      IFS=' ' read -r -a pauses <<< "$2"
      shift 2
      ;;
    --)
      shift
      break
      ;;
    *)
      break
      ;;
  esac
done

if (($# == 0)) || ! [[ "$attempts" =~ ^[1-9][0-9]*$ ]]; then
  printf '%s\n' "$usage" >&2
  exit 2
fi
for pause in "${pauses[@]}"; do
  if ! [[ "$pause" =~ ^[0-9]+$ ]]; then
    printf 'scripts/retry.sh: invalid pause seconds: %s\n' "$pause" >&2
    exit 2
  fi
done

attempt=1
while :; do
  if "$@"; then
    exit 0
  else
    status=$?
  fi
  if ((attempt >= attempts)); then
    printf 'retry: attempt %d of %d failed with exit status %d; giving up\n' \
      "$attempt" "$attempts" "$status" >&2
    exit "$status"
  fi
  pause=0
  if ((${#pauses[@]} > 0)); then
    index=$((attempt - 1))
    if ((index >= ${#pauses[@]})); then
      index=$((${#pauses[@]} - 1))
    fi
    pause="${pauses[index]}"
  fi
  printf 'retry: attempt %d of %d failed with exit status %d; retrying in %ss\n' \
    "$attempt" "$attempts" "$status" "$pause" >&2
  if ((pause > 0)); then
    sleep "$pause"
  fi
  attempt=$((attempt + 1))
done
