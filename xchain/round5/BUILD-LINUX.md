# Linux aarch64 正式构建

**私链未验收，禁止合并。编译办法需独立专家审查。**

本文供 Linux aarch64 机器执行，替代[现场手册](../round3/field/README.md)第 1 节的构建命令。先完成该节的离线隔离和环境准备。两机必须使用同一份经核验的源码。所有依赖须事先离线备齐，构建期间不联网。本文只编译和核对程序，不启动节点。

## 为什么要加一项参数

[Linux 补测报告附录 A](../../doc/xchain/PR1-Linux补测-20261229/README.md)记录了在 Ubuntu 24.04.5 LTS、aarch64 上的三次尝试。

- GCC 13.3.0 按原参数编译时，[BSV 原版 crc32c 的第 43 行](../../src/leveldb/crc32c/src/crc32c_arm64_check.h#L43)检查系统函数 `getauxval` 的地址。编译器提示函数地址永不为空，`-Werror` 将它当成错误。
- 改用 Clang 18.1.3 时，[src/sync.h 第 413 行](../../src/sync.h#L413)的线程安全注解不支持参数包展开，编译中止。
- 补测通过的方法是使用 GCC 13.3.0，在 `CMAKE_C_FLAGS_RELEASE` 和 `CMAKE_CXX_FLAGS_RELEASE` **末尾都加** `-Wno-error=address`，保留 `-O2 -g0`、构建加固与关闭调试的配置。这项例外覆盖整类地址警告，不限于报错的那一行。警告仍会显示，其他警告的处理不变。

**禁止将 HAVE_ARM64_CRC32C 设为 OFF 来规避编译错误，禁止移除原有的 `-Werror`、加入 `-w` 或全局关闭警告。** 不改源码和构建文件。出现其他编译错误时保留日志、停止并单独核查。

## 编译、安装与验收

在每台 Linux 机器的仓库根目录用 Bash 执行下列命令。源码目录和构建目录必须分开。使用全新的运行目录和构建目录，不沿用失败的编译产物。

补测使用 CMake 3.31.10、Ninja 1.11.1、GCC 和 G++ 13.3.0、OpenSSL 3.6.5、Boost 1.83 与 libevent 2.1.12。下例沿用现场手册的依赖位置，要求 `$HOME/xc-offline/deps/lib/libcrypto.so.3` 可用、配套 OpenSSL 支持 ML-DSA-44，且本机已离线准备好编译器和编译工具。原补测使用的源码、依赖、构建目录分别为 `$HOME/v4`、`$HOME/xc-deps`、`$HOME/xc-B-v4`。以下命令仅调整目录、明确选择 GCC 13 并补充检查。补测使用 16 个并行任务，资源有限时先调低并行数。

```bash
set -eu
umask 077
test "$(uname -s)" = Linux
test "$(uname -m)" = aarch64
test -f src/bitcoind.cpp
git rev-parse HEAD
changes="$(git status --porcelain)"
test -z "$changes" || { printf "源码目录有本地改动，停止编译。\n" >&2; exit 1; }
export XCHAIN_DEPS="$HOME/xc-offline/deps"
export CPATH="$XCHAIN_DEPS/include"
export PATH="$XCHAIN_DEPS/bin:$HOME/py/bin:$HOME/node-v22.23.2-linux-arm64/bin:$PATH"
export CC=gcc-13 CXX=g++-13
test "$("$CC" -dumpversion | cut -d. -f1)" = 13
test "$("$CXX" -dumpversion | cut -d. -f1)" = 13
test -f "$XCHAIN_DEPS/lib/libcrypto.so.3"
openssl list -signature-algorithms | grep -i 'ML-DSA-44'
export RUN="$HOME/xc-field-01" BUILD="$HOME/xc-release-01"
df -k "$HOME"
mkdir -m 700 "$RUN" "$BUILD"
mkdir -m 700 "$RUN/data" "$RUN/log" "$RUN/bin"
{
  uname -sm
  cat /etc/os-release
  "$CC" --version
  "$CXX" --version
  cmake --version
  ninja --version
  openssl version
} > "$RUN/log/toolchain.txt"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" \
  -DCMAKE_C_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF -DBUILD_BITCOIN_UPNP=OFF \
  -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF -DUSE_HARDENING=ON -Denable_debug=OFF \
  > "$RUN/log/configure.log" 2>&1
cmake --build "$BUILD" --target bitcoind --target bitcoin-cli --parallel 16 \
  > "$RUN/log/build.log" 2>&1
ninja -C "$BUILD" -t commands bitcoind bitcoin-cli > "$RUN/log/commands.txt"
grep -F 'crc32c_arm64' "$RUN/log/commands.txt" | grep -F -- '-Werror' | grep -F -- '-Wno-error=address'
grep -E '^(CMAKE_(BUILD_TYPE|C_FLAGS_RELEASE|CXX_FLAGS_RELEASE)|USE_HARDENING|enable_debug):' "$BUILD/CMakeCache.txt"
install -m 700 "$BUILD/src/bitcoind" "$RUN/bin/bitcoind"
cmp "$BUILD/src/bitcoind" "$RUN/bin/bitcoind"
sha256sum "$BUILD/src/bitcoind" "$BUILD/src/bitcoin-cli" "$RUN/bin/bitcoind" > "$RUN/log/programs.sha256"
cat "$RUN/log/programs.sha256"
```

核对两机的源码版本、工具链、编译命令和安装件指纹。确认 ARM64 编译命令保留 `-Werror`，其后有地址警告例外，构建为 Release，使用 `-O2 -g0`、`USE_HARDENING=ON`、`enable_debug=OFF`。查看 `$RUN/log/build.log` 中的警告。失败时不要复用该目录。核对通过后回到[现场手册](../round3/field/README.md)第 2 节，现场钱包和矿池所在终端也使用相同的 `XCHAIN_DEPS`。

## 证据边界

另一台 Mac 的隔离 Linux 补测已编出[第四轮](../../doc/xchain/PR1-Linux补测-20261229/evidence/build/B-v4/programs.sha256)、[第三轮](../../doc/xchain/PR1-Linux补测-20261229/evidence/build/B-v3/programs.sha256)和 [v2](../../doc/xchain/PR1-Linux补测-20261229/evidence/build/B-v2/programs.sha256) 节点，第四轮 12 项主回归在已测范围内与 macOS 一致。旧版本仅用于隔离对照。第五轮仅核对命令与已有记录，未重新执行 Linux 构建或回归。不能据此推断真实创世已启动、两机已同步或真实矿机已接入。
