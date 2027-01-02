# 第五轮本机隔离回归

**私链未验收，禁止合并。** 区块上限、压测交易池内存、资金、钥匙、签字、脚本、防拥堵和创世身份需独立专家审查。

## 准备

在仓库根目录使用本机已有的依赖。`XCHAIN_DEPS` 设为 OpenSSL 3.5 以上和本项目构建依赖的前缀，`TOOLENV` 提供 CMake 和 Ninja。`LAB` 为本次新建的 0700 空目录。`PREV` 为上一版已核准的本机快测程序，只供复核旧交易池计费。使用 Python 3.9 或以上并启用断言。本次在 macOS 实测，其他平台没有数据。下方每个案例都建立独立数据目录，不能复用真实钱包、账本或节点。不要把整个目录上传。没有独立核实的创世证明不得启动真实封闭网。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 XCHAIN_DEPS
export PATH="$TOOLENV/bin:$XCHAIN_DEPS/bin:$PATH"
export BUILD="$LAB/build" TMPDIR="$LAB/tmp"
mkdir "$TMPDIR" "$LAB/results"
export PKG_CONFIG_PATH="$XCHAIN_DEPS/lib/pkgconfig"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" \
  -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0" -DCMAKE_C_FLAGS_RELEASE="-O2 -g0" \
  -DCMAKE_PROJECT_BitcoinSV_INCLUDE="$PWD/doc/xchain/M2/evidence/core/compat/apple-clang.cmake" \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF \
  -DBUILD_BITCOIN_UPNP=OFF -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
  "-DEVENT_LIBRARY:STRING=$XCHAIN_DEPS/lib/libevent_core.dylib;$XCHAIN_DEPS/lib/libevent_extra.dylib"
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
ninja -C "$BUILD" -n bitcoind bitcoin-cli
export DAEMON="$BUILD/src/bitcoind"
shasum -a 256 "$PREV" "$DAEMON"
```

## 区块与传播

先查可用空间和内存。测试按顺序运行，单个区块最大 300,000,000 字节，避免同时运行多个大块任务。编译期间 CMake 会在工作区生成三处调试器软链接，均不属于提交。保留首次失败和复验，重复测试请另取输出目录。

```sh
df -k "$LAB"
XCHAIN_BENCH8336=1 python3 -B -m xchain.review5.blocks probe --daemon "$PREV" --scratch "$LAB" > "$LAB/results/before-pool.jsonl"
XCHAIN_BENCH8336=1 python3 -B -m xchain.review5.blocks load --daemon "$DAEMON" --scratch "$LAB" > "$LAB/results/load.jsonl"
for sample in joint manual single; do
  XCHAIN_BENCH8336=0 python3 -B -m xchain.review5.blocks "$sample" --daemon "$DAEMON" --scratch "$LAB" > "$LAB/results/$sample.jsonl"
done
```

- `probe` 用 24 笔交易核实内存计费。`load` 为压测网 1,478 笔单人收款。`joint` 为快测网 900 笔双人共签收款。`single` 为快测网 830 笔单人收款。后三者均从正常交易池取矿工模板，经实际 `Work.build` 生成同一份矿池工作和通知，在本机完成低难度出块。未接入真实矿机。
- 第八轮审查后，以上四组每笔均为 2,047 个收款输出加一份备注，合计 2,048 个输出。压测网仅保留每块 8,336 次验签的预算例外，旧的 9,000 输出记录属于特殊压力样本，不作为现行容量依据。节点原有入池策略的单独边界检查见[策略回归](regression/README.md)。
- `manual` 仅在快测网使用超出入池数据格式限制的输出，逐笔签字，直接拼块。未改变交易池、签字、难度和验签规则。
- 每笔只花一份已确认奖励，核对解锁期限、金额及所有者。A 先准备好交易，B 从空目录经回环连接追到同一父块，确认其交易池为空。只向 A 提交目标块。两端取回完整序列化内容，逐字节比较后记录指纹。所有测试币、临时签字和本地凭据均不外发。
- `receiverBench` 取 B 端基准日志中目标交易数对应的校验阶段。各时段有重叠。`observedSeconds` 为从提交开始到各次观察的秒数。传播差值按完整消息收齐计数减去首次观察 A 链头变化计算，采样间隔 20 毫秒外加本机调用等待。该记录不是网络抓包或真实机房性能。
- 进程峰值取每个子进程退出时的 `wait4` 高水位，macOS 返回字节。临时目录递归累计普通文件逻辑长度及 `st_blocks × 512`，分别在准备好父块、双端回读和正常关闭后测量。分卷预分配、索引和停机落盘均会影响磁盘增量。
- `manual` 和 `single` 另用现有 M3 本机接口读取目标块，核对交易编号和默克尔根。单块读取不等于整个信用索引已建成。

[矿池检查与回归](pool/README.md) · [交易、验签及新旧打包回归](regression/README.md)
