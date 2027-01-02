# 第 1 项　按来源限制交易池验签

**本机隔离测试通过，需独立专家审查。私链未验收，禁止合并。**

## 改动和边界

节点收到其他节点的交易时，同一 IP 的连接共用额度，换端口不会刷新。只有签名缓存未命中、准备实际验签时才扣一次，失败的验签也扣。共签分别计两次。额度用尽，拒收这次提交并返回 `pq-peer-rate`，不扣对端信誉分，不封禁，不写全局拒绝缓存，也不强制转发。补足后可以重新提交。未触发限速但签名实际无效，仍走原有无效交易规则。

| 项目 | 本轮设置 |
|---|---|
| 启动选项 | `-pqpeercheckspersecond=512`，正整数 1 至 1,000,000，仅用于 `-xchainpq=1` |
| 默认速度 | 每个 IP 每秒补 512 次，按单调时钟连续补充 |
| 突发额度 | 256 次，最多可覆盖一笔 128 签交易在两套检查标志下的冷验签。默认速度相当于每秒补两份突发额度，属于试用参数。真实矿机最佳值没有数据 |
| 本机调用 | 仅绑定回环的 RPC、钱包、本地重放和区块路径不共用远端额度。RPC 本地滥用风险需另行评估 |
| 资源边界 | 最多 512 个地址条目。允许的最大封闭网段为 /24，地址表满时回收至少 256 秒未用的条目，仍满则临时拒收新地址。排队时连接已消失、取不到来源的交易共用一个单独受限的桶 |
| 不变项 | 单笔上限 128，单块普通网 1,024，压测网 8,336。区块验签和队列不持有交易池额度指针。创世、网络标识、签名格式及共识上限未改 |

代码入口位于 `src/bitcoind.cpp`、`src/policy/pq_peer_checks.h`、`src/validation.{h,cpp}`、`src/script/pq_signature.{h,cpp}`。文件清单同步到 `src/CMakeLists.txt`、`src/Makefile.am`。共享验签函数只有在交易池显式传入来源时才会扣额度。

## 实测

基准为 `75ed493a89b57b1266d96af2cadf7027b590e618`。沿用第七轮本机二进制，`git diff 6249d3a..75ed493 -- src` 为空。新程序独立进行 Ninja 全量构建。每轮重新生成内存测试身份，两版使用逐字节相同的 64 笔有效交易，每笔 16 个输入，共 1,024 份签名。每轮计时从发出队列到全部进池或收到明确拒收答复，含本地网络和查询间隔。每列为「进池 / 限速 / 毫秒」。

| 次数 | 基准 | 默认 512 次/秒 | 配置 16 次/秒 |
|---|---|---|---|
| 1 | 64 / 0 / 99.892 | 7 / 57 / 76.002 | 7 / 57 / 63.862 |
| 2 | 64 / 0 / 103.235 | 7 / 57 / 71.023 | 4 / 60 / 66.094 |
| 3 | 64 / 0 / 100.051 | 3 / 61 / 71.315 | 5 / 59 / 66.134 |
| 总处理耗时中位数 | 100.051 ms | 71.315 ms | 66.094 ms |

并行验证会在多笔未完成的交易上消耗额度，进池笔数随调度变化。新程序提前拒收了部分请求，不能据此推断有效吞吐提升。真实跨机延迟、持续峰值和真实矿机数据均没有数据。

- 每轮正常速度的单笔交易都通过节点互连进池并入块。配置组中第二条同 IP 连接发送末签有误的交易时收到限速答复，两个连接的惩罚分都为 0，封禁表为空。本机 RPC 复核确认为签名错误，正常提交分别耗时 0.867、1.060、0.857 毫秒。等待 2.5 秒后，原先被拒收的同一笔交易重发成功，另一笔仍被拒收的有效交易随区块验证通过。
- 快测网只允许 `127.0.0.1/32`。双 IP 验证单独使用链接同一构建静态库的 C++ 程序，在内存中分别传入两个来源地址，不改变监听范围。单签、共签分别验证 8 个输入，前 7 个输入有效，最后一次故意错误也消耗额度。第一来源耗尽时，第二来源完成相同有效交易验签分别耗时 1,267 和 1,749 微秒。第一来源以零余额命中缓存通过，有误的尾签未缓存。8 个线程竞争同一额度，800 次尝试均只放行 256 次。此项覆盖原生验签函数，未实测两个独立 IP 同时通过网络进池。
- 新旧版本都接受 128 签交易进池并入块，129 签在池和块均以 `pq-tx-budget` 拒绝。普通网和压测网分别接受 1,024 和 8,336，超 1 份拒绝并返回 `pq-block-budget`，溢出交易下一块可入。两版各自对应的拒收候选块、有效块及后续块哈希相同。
- 首次全量构建自动选中合并版 libevent，回环 RPC 启动读超时，两个测试进程均已退出。按既有 macOS 构建说明显式指定 libevent_core 和 libevent_extra 重链后通过。首次失败与复测分开存证，发布材料不包含日志、数据目录、认证文件、测试私钥或二进制。

## 本机复验

从仓库根目录运行。准备已有的离线依赖、CMake、Ninja、Python 3、Apple Clang 和可信基准节点。设置 `XCHAIN_DEPS` 为本地依赖前缀，`BEFORE` 为基准 bitcoind 绝对路径，`LAB` 为独立本轮临时目录。macOS 构建示例如下。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export PYTHONDONTWRITEBYTECODE=1
export PATH="$XCHAIN_DEPS/bin:$PATH"
export PKG_CONFIG_PATH="$XCHAIN_DEPS/lib/pkgconfig"
BUILD="$LAB/full"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" \
  -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0" -DCMAKE_C_FLAGS_RELEASE="-O2 -g0" \
  -DCMAKE_PROJECT_BitcoinSV_INCLUDE="$PWD/doc/xchain/M2/evidence/core/compat/apple-clang.cmake" \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF \
  -DBUILD_BITCOIN_UPNP=OFF -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
  "-DEVENT_LIBRARY:STRING=$XCHAIN_DEPS/lib/libevent_core.dylib;$XCHAIN_DEPS/lib/libevent_extra.dylib"
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
AFTER="$BUILD/src/bitcoind"
D=xchain/review1/limit
python3 -B "$D/checks.py" --build "$BUILD" --scratch "$LAB"
for n in 0 1; do
  XCHAIN_BENCH8336="$n" python3 -B "$D/limits.py" --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
for sample in 1 2 3; do
  python3 -B "$D/pressure.py" --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
```

证据文件分别为 `build.json`、`checks.jsonl`、`limits-0.jsonl`、`limits-1.jsonl`、`pressure-1.jsonl` 至 `pressure-3.jsonl`。验签额度、不同地址的公平性、缓存及拒绝处理、交易池与区块路径隔离均需独立专家审查。限速只覆盖实际验签工作，不能替代网络字节流、队列或多来源聚合资源限制。
