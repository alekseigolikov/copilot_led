#!/bin/sh
# Builds and runs the host test of src/effects.c with the system C compiler.
# Usage: host_test/run.sh   (CC=clang host_test/run.sh to use another compiler)
set -eu
cd "$(dirname "$0")"
CC=${CC:-cc}
mkdir -p build

SAN="-fsanitize=address,undefined -fno-sanitize-recover=all"
if ! printf 'int main(void){return 0;}\n' | $CC $SAN -x c -o build/probe - 2>/dev/null; then
    SAN=""
    echo "note: sanitizers not available, building without them"
fi
rm -f build/probe

# shellcheck disable=SC2086  # SAN is a list of flags
$CC -std=c11 -O1 -g -Wall -Wextra -Werror $SAN -o build/test_effects test_effects.c ../src/effects.c
./build/test_effects
