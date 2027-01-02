# M0 核查记录｜旧版已归档，官方源码在本机适配后编译通过

> [M0–M4 阶段索引](../README.md) · 本文记录 M0 验收当时的状态。提交、推送及停点描述保留原验收时间口径。仓库副本已去除本机路径并更新链接。

2026 年 12 月 28 日 · 仅限本机 · 已停在 M0

**旧版已保留，新分支从官方原始快照建立。** 为保留旧双窗口启动入口，新旧分支使用同一仓库的两个独立工作目录。旧目录保持原分支，新增简报在新目录中。未改动旧版和 RC2，未提交、推送或合并。

**编译分两次记录。** 第一次直接编译，苹果系统的内存复制函数声明和两处整数类型差异导致失败。第二次只给受影响的三个文件加上本机构建兼容设置，节点和命令行工具都成功生成，版本查询均通过。逐项核对后，官方源码没有差异。这个结果依赖仓库外的构建设置，仅适用于本机验证。

**磁盘**　清理前可用 24.01 GB，清理后 24.10 GB，编译及核查后约 23.81 GB。只清理了 287 个已确认无人使用、可由原构建清单重建的旧编译对象。卷可用空间还受其他进程影响。保留原程序、构建依赖、日志、测试数据和旧订单。构建目录与交付文件分开保存。

**范围**　[抗量子影响简报](../../../xchain/BRC21-抗量子影响最小核查-20261228.md) 已完成一页排版核对。新链启动、签验、性能、完整回归及其他平台结果均为**没有数据**。未开始新链功能开发。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

## 附录 A · 分支与工作目录

| 本地分支 | 提交 | 说明 |
|---|---|---|
| `archive/old-16-item-lab` | `60ec8bf13ca12a1a9045217dd76c14254dc1374e` | 保留旧 16 项实验版 |
| `dev/minimal-pq-bsv` | `0b0bc2eb0554f953aaade611cb7e0c1820b8785a` | 官方 v1.2.3 快照，[该阶段源码](https://github.com/cokechen1108-source/xchain-bsv/tree/0b0bc2eb0554f953aaade611cb7e0c1820b8785a) |
| `dev/isolated-lab`、`main` | `60ec8bf13ca12a1a9045217dd76c14254dc1374e` | 原位置与引用不变 |

- 干净基准树为 `d4ffa2398b26919ce97adf74a69eaa556af090ce`。新目录已跟踪内容与基准一致，暂存区为空，唯一未跟踪文件为指定的简报。原工作目录已干净。
- 原有和本次 CMake 重建的三处 `.gdbinit` 软链接分别移到本任务的 `scratch/debug-links-old/`、`scratch/debug-links-build/`。恢复时可按原相对路径移回，重新配置 CMake 也可生成。未移走或删除它们指向的文件。

## 附录 B · 构建证据与复现条件

- 本机为 macOS arm64，使用 Apple Clang 21、CMake 3.31.10 和 Ninja。构建目标仅为 `bitcoind`、`bitcoin-cli`，不带内置钱包。使用本机测试选项，未启用生产加固。
- 原样构建退出码 1。错误位于 `src/compat/glibc_sanity.cpp:16`、`src/net/fixed_len_multi_parser.cpp:74` 和 `src/net/tx_parser.cpp:47`。见[首次编译日志摘录](evidence/vanilla-build.txt)。
- 通过 [CMake 配置](../M2/evidence/core/compat/apple-clang.cmake) 分别加载 [系统函数声明适配](../M2/evidence/core/compat/darwin-memcpy.hpp) 和 [整数类型适配](../M2/evidence/core/compat/darwin-min.hpp)。只影响上述三个编译单元，核对符号仍调用系统 `_memcpy`。保留同一空白构建目录首跑成功的对象，复编失败单元并完成链接，退出码 0。见[适配日志摘录](evidence/darwin-build.txt)。构建系统复查无待编译目标。
- [节点版本](evidence/bitcoind-version.txt) 和 [命令行工具版本](evidence/bitcoin-cli-version.txt) 均为 `v1.2.3.0-unk-dev`。仅执行版本查询，未接入任何网络。

| 文件 | SHA-256 |
|---|---|
| `bitcoind` | `4ac90d16e63d4d1f38369bc17631f150789dff41f41f524ab700ef66ab4c0c58` |
| `bitcoin-cli` | `27d58807796dc7cf975db7587faf659c3939e4c84cebcc2ff7c78675ba5a306f` |

复现时从本报告所在目录运行，先设置独立原版源码目录 `XCHAIN_SOURCE` 和含 `deps/`、`toolenv/` 的 `XCHAIN_TOOLCHAIN`，使用本机已有依赖。保留 `scratch/compat/` 及构建日志。以下命令会重新生成调试软链接，不会启动节点。

```sh
set -eu
W="${XCHAIN_SOURCE:?}"
S=$(mktemp -d)
COMPAT="$PWD/../M2/evidence/core/compat"
V="${XCHAIN_TOOLCHAIN:?}"
DEPS="$V/deps"
export PATH="$V/toolenv/lib/python3.9/site-packages/cmake/data/bin:$V/toolenv/bin:$V/deps/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export TMPDIR="$S/tmp" CLANG_MODULE_CACHE_PATH="$S/modules" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR"
cmake -S "$W" -B "$S/build" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O0 -g0' -DCMAKE_C_FLAGS_RELEASE='-O0 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF -DUSE_HARDENING=OFF \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" \
  "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$COMPAT/apple-clang.cmake"
ninja -C "$S/build" -j3 bitcoind bitcoin-cli
"$S/build/src/bitcoind" --version
"$S/build/src/bitcoin-cli" --version
```

磁盘采样（本机留存）及已清理对象清单（本机留存）保存在本任务目录。清单相对于首轮任务的 `scratch/build-test/build/`，原配置、源文件和 Ninja 清单均保留。此次新生成的 `scratch/build/` 是后续复核用的本地构建缓存，未清除。
