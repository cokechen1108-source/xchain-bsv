# 附录｜M1 在本机怎样复测

> 仓库复测请先读[阶段索引](../../README.md)。命令从本阶段报告所在目录执行，源码用对应阶段的独立副本。补丁与压缩包仅为原验收包的复核方式，仓库用户可跳过。

只用于本机隔离实验。不会连接外网，不使用现有钱包。请先核对 `evidence/snapshot.json`。本轮变更已经在新分支工作目录中，不要在该目录重复应用补丁。全新复核时可在独立的官方快照副本上检查和应用 `M1-local.patch`，将下方的工作目录指向该副本。

以下步骤从本阶段报告所在目录开始，使用本机已有工具和 M0 的外部编译兼容文件。在新的临时目录构建，避免覆盖本轮证据。CMake 会在源码目录重新生成三处调试软链接，不能纳入补丁。脚本不会提交或推送。

```sh
set -eu
umask 077
OUT="$PWD"
W="${XCHAIN_SOURCE:?}"
V="${XCHAIN_TOOLCHAIN:?}"
DEPS="$V/deps"
S=$(mktemp -d)
export XCHAIN_DEPS="$DEPS" TMPDIR="$S/tmp" CLANG_MODULE_CACHE_PATH="$S/modules"
export PATH="$V/toolenv/lib/python3.9/site-packages/cmake/data/bin:$V/toolenv/bin:$V/deps/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR" "$S/runs"
cd "$W"
cmake -S "$W" -B "$S/build" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O0 -g0' -DCMAKE_C_FLAGS_RELEASE='-O0 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF -DUSE_HARDENING=OFF \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$OUT/../M2/evidence/core/compat/apple-clang.cmake"
ninja -C "$S/build" -j3 bitcoind bitcoin-cli
for test_name in isolation accept authorization policy budget
do
  python3 -B "xchain/m1/$test_name.py" --daemon "$S/build/src/bitcoind" \
    --scratch "$S/runs" > "$S/$test_name.jsonl" 2> "$S/$test_name.err"
done
python3 -B "$OUT/evidence/core/run-selected.py" "$S/build" "$S/core"
python3 -B "$OUT/evidence/core/consensus-extra.py" "$S/build" "$S/core"
```

五组脚本每次从独立测试目录和新测试钥匙开始，交易号、区块哈希和端口会变化。复核时比较接受或拒绝、拒绝原因、费用和数量边界、三端账本状态。首轮预构建历史及复测说明见主报告。上游完整套件包含大体积临时文件，本次未运行。

## 本次核验依据

- [构建环境与二进制指纹](verification.json)包括校验过的 M0 兼容文件、10 个静态库和 6 个测试文件的摘要。两组上游测试使用相同的节点库。
- [差异快照](snapshot.json)记录从官方快照重放补丁后的树编号和所有 21 个文件的摘要。补丁不含调试链接、原版构建产物、M0 简报或节点数据。
- 正式复测逐项检查退出码和测试前后文件指纹。隔离模式下提示出站连接数从 8 调至 0，与默认不联网设置一致。
- 所有资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。其他机器、正式上线条件和完整上游回归均为**没有数据**。
