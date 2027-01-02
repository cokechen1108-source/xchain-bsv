# 附录｜M2 本地复测

> 仓库复测请先读[阶段索引](../../README.md)。命令从本阶段报告所在目录执行，源码用对应阶段的独立副本。补丁与压缩包仅为原验收包的复核方式，仓库用户可跳过。

仅使用临时目录和测试币。不要使用历史地址、钱包或链状态。源码已有本轮改动，切勿对当前工作目录重复应用补丁。

## 选定复核起点

- 如从干净的官方快照 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a` 独立复核，只在另备的空白工作副本上检查并应用 `M1-M2-from-upstream.patch`。
- 如已有与 `d474443e4b36badfa1aa11a6566b195f5ff21488` 一致的 M1 文件树，只使用 `M2-only.patch`。两个补丁不能叠加。本轮已在独立临时索引及对象目录用 `git apply --cached --check --whitespace=error` 检查再重放，结果相同，未写入正常暂存区。
- [文件清单](snapshot.json)给出两个补丁及 47 个源文件的摘要。M0 一页简报与独立历史材料不在补丁中。仓库复核直接使用对应阶段提交。
- 新链的节点和网页测试只用回环地址。本机本次在 macOS arm64 上使用 Apple Clang、CMake、Ninja、OpenSSL 3.6.5、Python 3.9.6、Node 22.23.2、Playwright 1.60.0 和 Chrome for Testing 148.0.7778.96。未随包提供官方全库、真实钱包、运行库、私钥或浏览器配置。外部工具链兼容文件沿用 M0，原有选测驱动沿用 M1，均在本次重新编译运行。

## 本机从源码复测

在验收包根目录执行。下面的默认路径复用本机已有代码和依赖。其他副本应替换源码目录和依赖位置。若外部节点或浏览器运行环境不同，先核实工具版本与可用空间。构建时 CMake 会生成三个调试软链接，排除在代码范围以外。整套上游测试未运行，所选脚本用例也会用到较大的临时内存。

```sh
set -eu
umask 077
OUT="$PWD"
W="${XCHAIN_SOURCE:?}"
V="${XCHAIN_TOOLCHAIN:?}"
DEPS="$V/deps"
S=$(mktemp -d)
export XCHAIN_DEPS="$DEPS" TMPDIR="$S/tmp" CLANG_MODULE_CACHE_PATH="$S/modules"
export PATH="$HOME/.nvm/versions/node/v22.23.2/bin:$V/toolenv/lib/python3.9/site-packages/cmake/data/bin:$V/toolenv/bin:$V/deps/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONDONTWRITEBYTECODE=1
export NODE_MODULES="${NODE_MODULES:?}"
mkdir -p "$TMPDIR" "$S/runs" "$S/core" "$S/sdk"
cd "$W"
cmake -S "$W" -B "$S/build" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O0 -g0' -DCMAKE_C_FLAGS_RELEASE='-O0 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF -DUSE_HARDENING=OFF \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" \
  "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$OUT/evidence/core/compat/apple-clang.cmake"
ninja -C "$S/build" -j3 bitcoind bitcoin-cli
DAEMON="$S/build/src/bitcoind"
for name in isolation accept authorization policy budget
do
  python3 -B "xchain/m1/$name.py" --daemon "$DAEMON" --scratch "$S/runs"
done
python3 -B "$OUT/../M1/evidence/core/run-selected.py" "$S/build" "$S/core"
python3 -B "$OUT/../M1/evidence/core/consensus-extra.py" "$S/build" "$S/core"
/usr/bin/python3 -B xchain/m2/sdk/check_interop.py --scratch "$S/sdk"
for name in tests/joint_node tests/sdk_node mining/check_pool
do
  /usr/bin/python3 -B "xchain/m2/$name.py" --daemon "$DAEMON" --scratch "$S/runs"
done
CHROME="$HOME/Library/Caches/ms-playwright/chromium-1223/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$S/extension"
/usr/bin/python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$S/extension" \
  --daemon "$DAEMON" --scratch "$S/runs" --out "$S/browser-evidence"
```

测试用例每次新建密钥和链。比较拒绝原因、交易字节数、报价、节点与轻验证状态，区块哈希、端口、地址和交易号会变化。网页测试用本机拦截页与扩展真实交互，测试脚本负责把用户批准的交易交给节点。

## 证据版本

- 末轮矿池记录为 [pool.jsonl](pool.jsonl)，SDK 与节点指纹以 [snapshot.json](snapshot.json) 和 [verification.json](verification.json) 为准。[矿池独立进程记录](mining/cli.jsonl)保留两次出块结果。`mining/` 中的整套早期记录产生在 Python 增加并发关闭保护前，其 `sources.sha256` 仅对应这次早期运行。末轮用已加保护的实现重新完成整套组网、成熟奖励、轻验证和重组测试。
- [浏览器记录](wallet/wallet.json)给出实际使用的节点与 Python、JS 代码摘要、九个扩展文件摘要及十二组事件。三份临时浏览器配置不在验收包内。
- M1 回归记录在 `m1/` 下，来自本轮 M2 节点。完整选测列表见 [results.txt](core/results.txt)。测试构建关闭节点内置钱包与生产加固，不用于部署。
