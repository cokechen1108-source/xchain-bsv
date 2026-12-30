# 第 3 项复验命令与证据位置

**私链未验收，禁止合并。对端准入、防拥堵、启动脚本和创世身份检查衔接需独立专家审查。**

在链仓库根目录执行，事先设置 `XCHAIN_DEPS` 为本机既有离线依赖目录，`PATH` 包含 CMake、Ninja 和 Python 3，`LAB` 为独立空目录。`BEFORE` 为第一轮原限速前对照程序的绝对路径，指纹见 `build.json`。本次构建从空目录开始，网络源文件和头文件清单更新后再次执行 Ninja，最后干跑确认无需重编译。CMake 创建的三个源码目录调试链接已移到本轮临时目录。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export PYTHONDONTWRITEBYTECODE=1
export PATH="$XCHAIN_DEPS/bin:$PATH"
export PKG_CONFIG_PATH="$XCHAIN_DEPS/lib/pkgconfig"
BUILD="$LAB/build"
mkdir -p "$LAB/tmp"
export TMPDIR="$LAB/tmp"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" \
  -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0" -DCMAKE_C_FLAGS_RELEASE="-O2 -g0" \
  -DCMAKE_PROJECT_BitcoinSV_INCLUDE="$PWD/doc/xchain/M2/evidence/core/compat/apple-clang.cmake" \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF \
  -DBUILD_BITCOIN_UPNP=OFF -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
  "-DEVENT_LIBRARY:STRING=$XCHAIN_DEPS/lib/libevent_core.dylib;$XCHAIN_DEPS/lib/libevent_extra.dylib"
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
ninja -C "$BUILD" -n bitcoind bitcoin-cli
AFTER="$BUILD/src/bitcoind"
D=xchain/review1/limit
python3 -B "$D/checks.py" --build "$BUILD" --scratch "$LAB"
for n in 0 1; do
  XCHAIN_BENCH8336="$n" python3 -B "$D/limits.py" --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
for sample in 1 2 3; do
  python3 -B "$D/pressure.py" --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
python3 -B xchain/m1/isolation.py --daemon "$AFTER" --scratch "$LAB"
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v xchain.review1.ops.test_start
python3 -B xchain/review2/peer/check_peer.py --build "$BUILD" --scratch "$LAB"
python3 -B xchain/review2/peer/joint_peer.py --build "$BUILD" --scratch "$LAB"
```

| 复验 | 关键证据 | 已验证范围 |
|---|---|---|
| 名单及启动 | peer.jsonl、start.txt | 20 组真实节点启动参数，合法名单停在创世证明检查。生产准入类对真实回环 TCP 连接放行名单内来源，拒绝同段未点名来源及空名单。两个私网地址在内存中可并列放行，改变端口不影响结果。9 项模拟启动器检查通过 |
| 点名准入与提交联合测试 | joint.jsonl | 本机真实回环连接上先执行原生准入类。同一来源未列入名单时握手前关闭，节点连接和交易池均为 0。列入名单后，测试程序把同一客户端连接的原始字节转给快测节点，核对创世、双向握手、原交易帧和交易号。1 笔测试币交易进池，惩罚分 0。后端使用完整快测节点，准入判断在测试程序中执行 |
| 网络隔离 | isolation.jsonl | 真实节点拒绝越界参数，默认不启用互联，禁止受限 RPC，回环重启成功 |
| 限速与隔离 | checks.jsonl、pressure-1.jsonl 至 pressure-3.jsonl | 原生单签、共签测试中第一个来源额度耗尽，第二来源验签成功。快测节点真实握手并接受正常交易。同 IP 的双连接共享额度，超额只拒当次，两个连接罚分为 0，封禁表空。补充额度后同笔可进池，区块仍可收入曾被限速的有效交易。本机 RPC 提交成功 |
| 共识上限 | limits-0.jsonl、limits-1.jsonl | 单笔 128 进池入块，129 拒绝。普通网 1,024 通过，1,025 拒绝，压测网 8,336 通过，8,337 拒绝。新旧节点对应有效区块、溢出候选块和后续区块指纹一致 |

首次增加的 B 机命令测试触发离线测试禁止建套接字的断言。仅在这个测试中模拟 B 机检查本地对时端口已关闭，并断言其参数，保持现场启动逻辑和禁止联网的断言。复测 9 项通过。首次记录与复测见 `build.json`、`start.txt`。未验证真实 B 机的端口状态。

没有可核验的封闭网创世证明，真实封闭网从名单准入到提交进池、同段拒绝的完整数据均为「没有数据」。本机无法绑定第二回环地址，两个真实来源并发进池没有数据。真实局域网冒充地址没有数据。地址名单无法证明机器身份，能占用名单内地址并完成双向连接的设备仍可能消耗他人额度。未修改真实网卡、路由或防火墙。
