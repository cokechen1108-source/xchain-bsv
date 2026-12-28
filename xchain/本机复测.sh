#!/bin/sh
# Local-only. Use pinned test software and private, fresh directories.
set -eu
umask 077
out=$(CDPATH='' cd "$(dirname "$0")" && pwd -P)
repo=$(CDPATH='' cd "$out/.." && pwd -P)
export XCHAIN_SCRATCH="${XCHAIN_SCRATCH:-${XDG_CACHE_HOME:-$HOME/.cache}/xchain-local-v2}"
export XCHAIN_DAEMON="${XCHAIN_DAEMON:-$XCHAIN_SCRATCH/lab-build/src/xchain-labd}"
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE
modules="${NODE_MODULES:-$out/clients/node_modules}"
chrome="${CHROME_TEST:-}"
scratch="${LOCAL_TEST_ROOT:-$XCHAIN_SCRATCH/runs}"
vectors="${ACVP_VECTORS:-$XCHAIN_SCRATCH/acvp}"
PY="${XCHAIN_PYTHON:-python3}"
case "${1:-core}" in
  browser|manual|smoke|wallet|session|durable|durable-smoke|reopen) test -x "$chrome" || { echo '请设置 CHROME_TEST，指向 Chrome for Testing 可执行文件。'; exit 1; };;
esac
mkdir -p "$scratch"
scratch=$(CDPATH='' cd "$scratch" && pwd -P)
case "$scratch/" in "$repo/"*) echo '请将测试目录放在仓库外。'; exit 1;; esac
free=$(df -k "$scratch" | awk 'END {print $4}')
if [ "$free" -lt 29296875 ]; then echo '卷可用空间低于 30 GB。只运行本次指定的隔离测试。'; fi
# The upstream protocol_tests/net_messages fixture writes a 4 GiB body.
# Leave space for its compiler objects and simultaneous memory pressure.
case "${1:-core}" in
  upstream) [ "$free" -ge 29296875 ] || { echo '上游全套回归包含 4 GiB 临时文件，请预留 30 GB 可用空间。'; exit 1; };;
esac
[ "$free" -ge 20507813 ] || { echo '空间不足，请预留测试与系统空间。'; exit 1; }
work=$(mktemp -d "$scratch/verify-XXXXXXXX")
export TMPDIR="$work"
echo "本次测试记录目录 $work"
cd "$repo"
run_log() {
    name=$1
    shift
    echo "正在检查 $name"
    if "$@" > "$work/$name.log" 2>&1; then
        echo "通过 $name"
    else
        tail -n 12 "$work/$name.log" | cut -c1-240
        echo "停止于 $name，保留该次记录，不自动重试。"
        exit 1
    fi
}
client() {
    "$PY" -B "$out/clients/qa.py" --mode node --node-source "$repo/xchain" --daemon "$XCHAIN_DAEMON" \
       --scratch "$work" --modules "$modules" --chrome "$chrome" --size-mib 33 "$@"
}
case "${1:-core}" in
  build) mkdir -p "$XCHAIN_SCRATCH"; run_log build sh "$repo/xchain/run_lab.sh";;
  performance)
    run_log perf-build cmake --build "$XCHAIN_SCRATCH/lab-build" --target test_bitcoin --parallel 3
    mkdir "$work/performance"
    (cd "$work/performance" && export HOME="$PWD" TMPDIR="$PWD" &&
      run_log performance "$XCHAIN_SCRATCH/lab-build/src/test/test_bitcoin" --color_output=no --report_level=short --log_level=message --run_test=eviction_candidates_tracker_tests/performance)
    ;;
  upstream)
    run_log upstream-build cmake --build "$XCHAIN_SCRATCH/lab-build" --target test_bitcoin --parallel 3
    mkdir "$work/upstream"
    (cd "$work/upstream" && export HOME="$PWD" TMPDIR="$PWD" &&
      run_log upstream "$XCHAIN_SCRATCH/lab-build/src/test/test_bitcoin" --color_output=no --report_level=short --log_level=error)
    ;;
  stress) run_log stress "$PY" -Bu xchain/test_peers.py --stress;;
  submit-check) run_log wallet-submit "$PY" -Bu xchain/test_wallet_submit.py;;
  network)
    shasum -a 256 "$XCHAIN_DAEMON" > "$work/daemon.sha256"
    for name in peers link stratum sharebook follower; do
        run_log "$name" "$PY" -Bu "xchain/test_$name.py"
    done
    shasum -a 256 -c "$work/daemon.sha256"
    ;;
  store)
    run_log store "$PY" -Bu "$out/clients/test_order_store.py"
    ;;
  reopen)
    run_log reopen "$PY" -Bu "$out/clients/test_durable_ui.py" --daemon "$XCHAIN_DAEMON" --chrome "$chrome" --modules "$modules"
    ;;
  durable|durable-smoke)
    if [ "$1" = durable ]; then
      set -- --root "${XCHAIN_R8_WORKSPACE:?Choose a dedicated new workspace outside the repository}"
    else
      set -- --smoke
    fi
    "$PY" -Bu "$out/clients/durable_ui.py" --daemon "$XCHAIN_DAEMON" --chrome "$chrome" --modules "$modules" "$@"
    ;;
  wallet)
    run_log wallet "$PY" -Bu "$out/clients/wallet_qa.py" --modules "$modules" --scratch "$work" --chrome "$chrome" --daemon "$XCHAIN_DAEMON"
    ;;
  session)
    export CLIENT_RUNS="$work" NODE_MODULES="$modules"
    run_log session "$PY" -Bu "$out/clients/r8_session_qa.py"
    ;;
  regression) run_log regression "$PY" -B xchain/regression.py "$work" "$XCHAIN_SCRATCH/lab-build";;
  core)
    shasum -a 256 "$XCHAIN_DAEMON" > "$work/daemon.sha256"
    run_log vectors "$PY" -Bu xchain/test_vectors.py "$vectors" "$modules/@noble/post-quantum/ml-dsa.js"
    run_log wallet-guards node "$out/clients/verify_guards.mjs" "$modules"
    run_log payment-guards node "$out/clients/wallet_guards.mjs" "$modules"
    for name in lab localnet pool; do
        run_log "$name" "$PY" -Bu "xchain/test_$name.py" --daemon "$XCHAIN_DAEMON" --work-dir "$work"
    done
    for name in consensus view mining bridge quota restore r8; do run_log "$name" "$PY" -Bu "xchain/test_$name.py"; done
    run_log identity "$PY" -Bu -m unittest -v xchain.test_identity xchain.test_identity_node
    run_log capacity "$PY" -Bu xchain/test_capacity.py --daemon "$XCHAIN_DAEMON" --work-dir "$work"
    shasum -a 256 -c "$work/daemon.sha256"
    ;;
  browser)
    client
    set -- "$work"/node-*
    [ "$#" -eq 1 ] && [ -d "$1" ] || exit 1
    run_log ledger "$PY" -B xchain/reconcile.py "$1"
    ;;
  manual) client --manual;;
  smoke) client --manual-smoke;;
  *) echo '可选 build、core、network、stress、submit-check、regression、upstream、performance、browser、wallet、session、store、reopen、durable、durable-smoke、manual、smoke。'; exit 2;;
esac
