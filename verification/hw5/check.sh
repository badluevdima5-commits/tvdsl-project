#!/bin/sh
set -eu

model_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
spin_command=${SPIN:-spin}
compiler=${CC:-cc}
properties='no_error ack_follows_request request_starts_idle eventual_response ready_after_ack'

if [ -z "${SPIN:-}" ] && ! command -v spin >/dev/null 2>&1 &&
    [ -x "$model_dir/.tools/spin" ]; then
    spin_command="$model_dir/.tools/spin"
fi
if ! command -v "$spin_command" >/dev/null 2>&1; then
    printf '%s\n' 'Spin not found. Install Spin or set SPIN to the absolute path of its executable.' >&2
    exit 1
fi

work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT
trap 'exit 1' HUP INT TERM
cp "$model_dir/request_response.pml" "$work_dir/"
cd "$work_dir"

"$spin_command" -V

check_variant() {
    variant=$1
    shift
    printf '\n=== Model %s ===\n' "$variant"
    "$spin_command" "$@" -a request_response.pml
    "$compiler" -O2 -DNOREDUCE -o pan pan.c

    for property in $properties; do
        printf '\n--- %s / %s ---\n' "$variant" "$property"
        log="$variant-$property.log"
        ./pan -a -N "$property" -b -m10000 -w12 > "$log" 2>&1 || {
            cat "$log"
            return 1
        }
        cat "$log"
        if [ "$variant" = baseline ] && [ "$property" = eventual_response ]; then
            grep -q 'errors: 1$' "$log" && grep -q '^pan:.*acceptance cycle' "$log" || {
                printf '%s\n' 'Expected one acceptance cycle in the baseline.' >&2
                return 1
            }
            printf '\n--- Counterexample replay ---\n'
            ./pan -N "$property" -r request_response.pml.trail > replay.log 2>&1
            cat replay.log
            grep -q 'START OF CYCLE' replay.log && ! grep -q 'pan: Error' replay.log || {
                printf '%s\n' 'The counterexample trail could not be replayed.' >&2
                return 1
            }
        else
            grep -q 'errors: 0$' "$log" || {
                printf '%s\n' "Unexpected verification result for $variant/$property." >&2
                return 1
            }
        fi
    done
}

check_variant baseline
check_variant guaranteed -DGUARANTEED_RESPONSE
printf '\nAll 10 checks matched the expected results.\n'
