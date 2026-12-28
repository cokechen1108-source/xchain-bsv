#!/bin/sh
# Offline test build only. Uses a local dependency prefix and an out-of-tree
# build. No installations, wallet, default Bitcoin directory or remote peers.
set -eu
umask 077
root=$(CDPATH='' cd "$(dirname "$0")/.." && pwd -P)
: "${XCHAIN_DEPS:?Set XCHAIN_DEPS to an existing dependency prefix}"
: "${XCHAIN_SCRATCH:?Set XCHAIN_SCRATCH to a separate writable build directory}"
deps=$(CDPATH='' cd "$XCHAIN_DEPS" && pwd -P)
work=$(CDPATH='' cd "$XCHAIN_SCRATCH" && pwd -P)
case "$work/" in
    "$root/"*) echo 'Build outside the source tree.' >&2; exit 1 ;;
esac
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$work/lab-runs"
set -- -G Ninja "-DCMAKE_PREFIX_PATH=$deps" "-DOPENSSL_ROOT_DIR=$deps" \
    -DCMAKE_BUILD_TYPE=Release '-DCMAKE_CXX_FLAGS_RELEASE=-O0 -g0' \
    '-DCMAKE_C_FLAGS_RELEASE=-O0 -g0' -DBUILD_BITCOIN_WALLET=OFF \
    -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF
if [ "$(uname -s)" = Darwin ]; then
    # This upstream option passes GNU ld -z switches unsupported on macOS.
    # Split libevent avoids two event loops with different thread settings.
    for library in libevent_core libevent_extra libevent_pthreads; do
        test -r "$deps/lib/$library.dylib" || { echo "Missing $library.dylib" >&2; exit 1; }
    done
    set -- "$@" -DUSE_HARDENING=OFF -DHAVE_ARM64_CRC32C=OFF \
        "-DEVENT_LIBRARY:STRING=$deps/lib/libevent_core.dylib;$deps/lib/libevent_extra.dylib"
fi
cmake -S "$root" -B "$work/lab-build" "$@"
cmake --build "$work/lab-build" --target xchain-labd --parallel 3
python3 -B "$root/xchain/test_lab.py" --daemon "$work/lab-build/src/xchain-labd" \
    --work-dir "$work/lab-runs"
