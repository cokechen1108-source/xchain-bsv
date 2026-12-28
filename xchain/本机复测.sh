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
  browser|manual|smoke) test -x "$chrome" || { echo '请设置 CHROME_TEST，指向 Chrome for Testing 可执行文件。'; exit 1; };;
esac
mkdir -p "$scratch"
scratch=$(CDPATH='' cd "$scratch" && pwd -P)
case "$scratch/" in "$repo/"*) echo '请将测试目录放在仓库外。'; exit 1;; esac
free=$(df -k "$scratch" | awk 'END {print $4}')
if [ "$free" -lt 29296875 ]; then echo '卷可用空间低于 30 GB。只运行本次指定的隔离测试。'; fi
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
  regression) run_log regression "$PY" -B xchain/regression.py "$work" "$XCHAIN_SCRATCH/lab-build";;
  core)
    shasum -a 256 "$XCHAIN_DAEMON" > "$work/daemon.sha256"
    run_log vectors "$PY" -Bu xchain/test_vectors.py "$vectors" "$modules/@noble/post-quantum/ml-dsa.js"
    run_log wallet-guards node "$out/clients/verify_guards.mjs" "$modules"
    for name in lab localnet pool; do
        run_log "$name" "$PY" -Bu "xchain/test_$name.py" --daemon "$XCHAIN_DAEMON" --work-dir "$work"
    done
    for name in consensus view mining bridge quota restore; do run_log "$name" "$PY" -Bu "xchain/test_$name.py"; done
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
  *) echo '可选 build、core、regression、browser、manual、smoke。'; exit 2;;
esac
