#!/bin/sh
# Run a command at another date with libfaketime: faketime.sh SPEC COMMAND...
# SPEC is a FAKETIME value: "+N" or "-N" seconds from now, or
# "@YYYY-MM-DD HH:MM:SS" for a clock that starts at that moment.
set -eu

spec="$1"
shift

lib="${E2E_FAKETIME_LIB:-}"
if [ -z "${lib}" ]; then
    for candidate in \
        /usr/lib/faketime/libfaketimeMT.so.1 \
        /usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1 \
        /usr/lib/aarch64-linux-gnu/faketime/libfaketimeMT.so.1 \
        /usr/local/lib/faketime/libfaketimeMT.so.1; do
        if [ -e "${candidate}" ]; then
            lib="${candidate}"
            break
        fi
    done
fi

if [ -z "${lib}" ]; then
    echo "faketime.sh: libfaketime not found." >&2
    echo "Install libfaketime 0.9.11 or later, or set E2E_FAKETIME_LIB." >&2
    exit 1
fi

# The monotonic clock stays real, so timeouts keep their length. File dates
# stay real too: with shifted dates, Python takes every .pyc for stale and
# compiles the whole venv again. No shared memory: a process killed while it
# holds the lock would block the next one (FAKETIME_DISABLE_SHM needs
# libfaketime 0.9.10, older versions ignore it).
LD_PRELOAD="${lib}" \
    FAKETIME="${spec}" \
    FAKETIME_DONT_FAKE_MONOTONIC=1 \
    NO_FAKE_STAT=1 \
    FAKETIME_DISABLE_SHM=1 \
    exec "$@"
