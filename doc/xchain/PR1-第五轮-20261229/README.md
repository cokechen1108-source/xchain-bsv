# xChain 草稿 PR #1 第五轮清理与本机验收报告

2026-12-29 北京时间 · **私链未验收，禁止合并**

**六项工作已按约定完成。** 四项问题在本机通过验收，Linux 构建说明已核对，macOS 正式构建的 12 项回归与第四轮一致。正式节点、命令行程序的文件指纹都与第四轮相同。**尚无真实封闭网创世证明，未验证封闭网正向启动。**

现场人员需要留意三处变化。启动节点前先测两机时差。两人各自记录身份指纹，启动矿池时要再次录入。发现第三轮格式的钱包目录就停下保留原件，不做迁移。详见[现场手册](../../../xchain/round3/field/README.md)。

本轮只在一台 Mac 上进行隔离测试，使用模拟数据、测试钱包和测试币，节点之间走本机回环。未连接公网节点、外部时间服务器、矿场或第二台机器。GitHub 仅用于本次指定仓库的版本管理。原 RC2、v6.2 及其他分支未动。

单位按目标出块间隔计算，1 块 = 2 分钟 = 120 秒。1 测试币 = 100,000,000 最小单位。实际出块时间有波动。

六项对应同一代码及手册提交 [`ad31ba2`](https://github.com/cokechen1108-source/xchain-bsv/commit/ad31ba262ad5fb703cbe565367b77b1c152d2b50)。原始记录和校验清单单独随本报告提交。各项复验命令见附录 B。若只读复核，可直接执行附录 C。

## 1　创世时间晚于本机时，程序能否拦住

**通过独立测试程序验收，提交 `ad31ba2`。** 原来没有机会实际跑到节点的这一步。采用默认方案，把正式节点的启动检查逐字取出，单独编译一个测试程序。它自己算出一份只满足测试难度的证明，只在该进程内模拟时间。没有修改系统时间、正式难度、启动参数或安装包。

| 创世时间与本机时间的关系 | 实际结果 |
|---|---|
| 晚 1 秒 | 拒绝，原文为“创世时间在未来，请等本机时钟自然追上，不要改系统时间或证明” |
| 完全相等 | 通过 |
| 早 300 秒 | 通过 |
| 故意让时间晚 1 秒，同时缺证明、证明格式错、哈希错、工作量不足，或预期指纹缺失、格式错、不一致 | 7 种情况都先报对应的前置错误 |

正式程序另外实测了两次拒绝。未知选项报 `Unsupported -xchainpq argument`，测试证明报 `Invalid PQ genesis hash or proof of work`。两次退出码都是 1，数据目录均保持空白。[10 个测试程序样例与 2 次正式程序拒绝原文](evidence/cpp/startup.json)

这项证据只覆盖启动检查。现场第一次用真实证明启动时，仍要在两机留存本机时间、创世时间、证明指纹、启动日志和实际处理结果。**创世身份与启动检查需独立专家审查。**

## 2　两机时钟偏差过大时先停下

**通过模拟和同机回环验收，提交 `ad31ba2`。** 原流程依靠人工对时。采用默认 2 秒阈值，选择隔离局域网短时交换，避免离线搬运时间影响读数。B 只在指定私网主机地址临时监听，限指定 A 机，最长 8 秒。收到首个连接就关闭监听，并检查端口确实拒绝新连接。双方各留一份记录，启动前双方复核。达到 30 分钟或重测失败都要重新测量。

判定用 **B 减 A 的时差绝对值 + 测量误差界**。合计恰好 2 秒允许继续，多 1 纳秒就停。误差界本身超过 2 秒，结果不可信。这个阈值只用于对时，节点、创世服务、现场预检和矿池仍拒绝未来时间，容差为 0 秒。

- 模拟误差界为 0 时，0、±1、±2 秒通过，±3 秒拒绝。时差 ±1 秒加 1 秒误差界通过，再加 1 纳秒拒绝。模拟往返耗时 6 秒时拒绝，退出码 1。
- 首测发现同端口立即重试可能报[地址仍被占用](evidence/clock/rebind-before.txt)。修正临时监听方式后，同机同端口连续两次成功。B 减 A 分别为 +44,500、−32,000 纳秒，误差界为 124,503、155,877 纳秒。两次正常退出及超时路径都确认端口关闭。以上读数仅用于验证逻辑。
- [6 项测试原始记录](evidence/tests/clock.txt) · [对时方法及失败处理](../../../xchain/round5/CLOCK.md)

## 3　身份记录在交接途中被改动能否发现

**通过本机验收，提交 `ad31ba2`。** 过去的记录只有有效期，不能发现交接中的改写。采用默认方案，不引入签名或长期密钥。两台机器分别显示记录指纹。两人各自从原始屏幕和独立记录抄录，按 A 记录、B 记录、证明文件、预期创世指纹的固定顺序计算最终指纹，分开保存。比对和启动矿池时均须两人手工录入。矿池在输入口令前后各重读一次记录，防止中途替换。

- 单改创世时间、高度或证明文件指纹，附带指纹未变，均拒绝。连同附带指纹一起重算，仍被独立留存的最终指纹拦住。缺少录入、两人不一致、格式错或口令输入期间文件被替换均拒绝。全部一致时通过。
- 角色、网络、本机节点、独立预期、创世时间、证明文件指纹、满 30 分钟或未来记录等原检查保留。旧记录缺少新指纹，须重新导出并独立抄录。
- [新增 6 项测试](evidence/tests/identity.txt) · [原 5 项检查及 8 组时间边界](evidence/tests/time_identity.txt) · [现场矿池等 8 项](evidence/tests/pool.txt)

**限制**　需要两人独立记录且保管可信。程序无法证明两人是否真正独立抄录，仍须核对启动预期指纹和节点握手身份。**创世身份需独立专家审查。**

## 4　打开旧钱包目录时说清应该怎么办

**通过本机验收，提交 `ad31ba2`。** 原提示把本机目录说成备份，容易误导操作员。按默认方案只改提示。旧目录不能打开或转成可签字的钱包。保留原件，不删除、不修改。确认现场尚未建钱包后才在新目录新建。单独导入只含种子的旧备份仍按原提示拒绝。

按第三轮写法创建四个测试目录，无痕迹、只有预留文件、只有签字文件、两者都有。**4 个均拒绝，4 个前后指纹都相同**，有痕迹的 3 个均追加人工核对提示，没有签字。新建钱包能打开并签字，完整备份恢复后保留原记录并拒绝重签。[四组原文及前后指纹](evidence/tests/directory.jsonl) · [目录测试](evidence/tests/directory.txt) · [现场备份 6 项](evidence/tests/backup.txt) · [浏览器钱包](evidence/wallet/worker.json)

**密钥与防重签存储需独立专家审查。**

## 5　补齐 Linux 正式构建说明

**文档验收通过，提交 `ad31ba2`。** 原手册未单独说明 Linux 的编译例外。采用默认方案，补充[可直接执行的 Linux 构建步骤](../../../xchain/round5/BUILD-LINUX.md)，保留 macOS 原命令。没有改构建文件或节点源码。

已检查脚本语法、8 个本地链接、两条构建命令逐参数一致、三个历史版本的警告参数顺序，并核对两个报错文件与官方原版相同。[手册核对结果](evidence/linux/document-check.json)

[此前 Linux 补测](../PR1-Linux补测-20261229/README.md)已编出第四轮、第三轮和 v2 节点，第四轮的 12 项回归与 macOS 已测范围一致。**第五轮未重跑 Linux，本轮新增脚本在 Linux 上没有实测数据。编译办法需独立专家审查。**

## 6　第四轮已经测过的能力是否保持

**macOS 正式构建 12 项逐项一致，提交 `ad31ba2`。** 采用默认回归范围，重新编译正式程序，与[第四轮 macOS 报告](../PR1-第四轮-20261229/README.md)及原始结果对照。未发现需要解释的行为偏差。时间读数、测试钱包和交易指纹随运行变化。

| 检查项 | 第四轮预期 | 第五轮实测与证据 |
|---|---|---|
| 起步难度 | `0x1a0290ef`，234 TH/s 约 120 秒 | [参数与计算值](evidence/sim/summary.json)一致，期望 120.000317 秒，属于估算 |
| 调难 | 前 147 块固定，第 148 块起用原版 144 块滚动调难 | 4 档各 1,200 块，[4,800 个高度](evidence/sim/compare.json)全部匹配，[模拟序列](evidence/sim/series.txt) |
| 正式构建 | 开启优化和加固，两项调试自检关闭 | [构建信息](evidence/build.json)一致，节点参数两项均为 0，两个程序指纹与第四轮相同 |
| 验签上限 | 单笔 128，封闭网和快测网每块 1,024，只有压测网为 8,336 | [128 通过、129 拒绝](evidence/chain/accept.jsonl)。[快测 1,025](evidence/bench/xchain-pq-fast-v3.jsonl)和[压测 8,337](evidence/bench/xchain-pq-load-v3.jsonl)拒绝。封闭网核对参数，封闭网或带局域网参数启用压测均遭拒 |
| 断线取回 | 只取原签字结果，收款人、费率不变 | [5 步逐一恢复](evidence/r8/browser.json)，原文和交易号逐字节相同，25 次改动均无弹窗、无提交。[独立正反例](evidence/r8/recovery.json) |
| 签字日志 | 连续 5,001 笔，完整恢复后不能重签 | [独立存储](evidence/wallet/capacity.json)、[浏览器实际导入](evidence/wallet/full-import.json)各 5,001 笔，全数复核并拒绝重签，两组广播数均为 0 |
| 信用索引 | 27 项 | [27 项通过](evidence/tests/compactsize.txt) |
| 局域网地址 | 禁止网段首地址和广播地址 | [两种网段边界及保留目标](evidence/chain/isolation.jsonl)均被拒，中文原因保留 |
| 网络隔离 | 旧版本和压测网不能混入快测网 | [旧 v2 两网、压测网](evidence/chain/peers.jsonl)共 3 次连接均断开 |
| 创世时间 | 8 组模拟边界 | [全部一致](evidence/tests/time_identity.txt)。超前 1 秒拒绝。高度 0 时，已过 0、300、86,399 秒通过，86,400、86,401 秒拒绝。已有首块时，86,401 和 172,800 秒通过。[创世服务 11 项](evidence/tests/genesis.txt) |
| 唯一创世身份 | 缺失、格式错、不符不写目录，异链断开，同身份连接 | [启动拒绝](evidence/chain/isolation.jsonl)及[回环握手](evidence/chain/identity.jsonl)一致。不同指纹、缺指纹和第三轮旧节点均断开 |
| 旧备份拒绝 | 两种钱包拒绝仅含种子的旧备份，新钱包能签字 | [扩展](evidence/wallet/worker.json)与[现场钱包](evidence/tests/backup.txt)一致。[第三轮完整记录](evidence/wallet/previous-v3.json)仍可恢复，重签被拒 |

**另外核对的结果**

- 两个测试网络各测全单签、全双签和混合签字各 1 块。[6 个满额块](evidence/bench/summary.json)共 21,060 笔正常交易全数入池，双端一致。另有[本机采样](evidence/bench/samples.jsonl)。样本用于核查上限，不外推现场吞吐量。
- [奖励总量](evidence/sim/rewards.json)从高度 1 起差额为 0 最小单位。[按字节计费](evidence/chain/policy.jsonl)、[签署授权](evidence/chain/authorization.jsonl)、[区块验签预算](evidence/chain/budget.jsonl)、[软件矿池重组](evidence/chain/check_pool.jsonl)、[钱包浏览器流程](evidence/wallet/wallet.json)及[文件传输](evidence/r8/transfer.json)通过。
- [R8 浏览器原始事件](evidence/r8/browser.json)共 143 条。两单共 2 次付款请求、24 次弹窗确认、15 笔交易和 13 条记录。损坏包在付款前被拒，付款请求和钱包弹窗均为 0。回退 3 块、接入 4 块后双方停止，重复付款为 0。
- 第一单使用 37,748,873 字节合成文件。上架准备 13,124 毫秒，弹窗等待 32 毫秒。正确包付款前验包 1,451 毫秒，付款准备 157 毫秒，弹窗等待 12 毫秒。断线取回付款原文准备 459 毫秒，弹窗等待 37 毫秒。下载与原件 SHA-256 均为 `abad40ac6c2862ad0731d9b3ee18d6dd2787cdbe9518f27789c5eaab5c4301be`。这些是本机自动化测试用时。

## 仍然没有数据的项目

| 项目 | 现状 |
|---|---|
| 封闭网真实创世证明和正向启动 | 没有数据 |
| 首次使用真实证明启动时，节点对创世时间的实际处理结果 | 没有数据 |
| 两台物理机同步与传播 | 没有数据 |
| 两台物理机对时 | 没有数据 |
| 蚂蚁 S21 Pro 234 TH/s 真机兼容 | 没有数据 |
| 24 小时自然出块 | 没有数据 |
| 孤块率 | 没有数据 |
| 真实奖励成熟后花费 | 没有数据 |
| 独立专家签字 | 没有数据 |

**资金、密钥、防重签存储、签名、脚本、防堵、创世身份、对时与启动检查、编译办法均需独立专家审查。** 本轮止于本机验收和草稿 PR 更新。未跨机、未接真矿机、未部署、未合并。

## 附录 A　提交与改动范围

- 目标为 [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1) 的 `dev/minimal-pq-bsv`。起点 `a17ead1c2d4d2a6870bdf8b22f7c6885149cb8e8`。第四轮代码 `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f`，之后至本轮起点的三个提交只增加报告。
- 第 1 至 6 项共用提交 `ad31ba262ad5fb703cbe565367b77b1c152d2b50`。[完整代码变更](https://github.com/cokechen1108-source/xchain-bsv/compare/a17ead1c2d4d2a6870bdf8b22f7c6885149cb8e8...ad31ba262ad5fb703cbe565367b77b1c152d2b50)只涉及现场工具、手册和测试。旧报告原样保留。
- [本轮 src 逐文件差异](evidence/round5-src.tsv)为空，新增 0、修改 0、删除 0。`src/bitcoind.cpp`、`src/chainparams.cpp`、`xchain/round3/genesis.py` 与第四轮逐字节相同。所有 `CMakeLists.txt` 均未改。[文件指纹和范围检查](evidence/source-check.json)
- 对照官方 BSV v1.2.3 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a`，[累计差异涉及 19 个 src 文件](evidence/upstream-src.tsv)。本轮与第四轮的节点源码树完全相同，未改变共识参数或区块有效性规则。保留独立起链、双 SHA-256、BSV 原版滚动调难、ML-DSA-44 原生单签及 2-of-2 共同签字、防堵验签上限。奖励与减半周期、按字节计费、共识层不设最低费及三套 v3 网络名称、魔数、创世块和签名域不变。
- 未加回自定义时间锁、哈希锁、交易自省、P2SH32、交易到期高度、业务分账、强制退款、交易限额、三钥找回、仲裁钥匙、旧 16 项模板、高度 128 自动扩块或每 8 块自定义调难。无新增平台托管、代签或仲裁。

| 项目 | 文件及实现细节 |
|---|---|
| 1 | [测试入口](../../../xchain/round5/startup.py)在临时目录逐字提取[正式启动段](../../../src/bitcoind.cpp#L161-L180)。[独立 C++ 程序](../../../xchain/round5/startup.cpp)取用[创世块构造](../../../src/chainparams.cpp#L1566-L1584)，只在临时副本把 `0x1a0290ef` 换成 `0x207fffff`。先查证明是否存在与预期指纹格式，再重建证明并验证哈希和工作量，随后比对预期值，最后检查时间。模拟时钟仅在测试进程生效，Python 另算一遍测试区块哈希。无正式开关、环境变量或安装目标 |
| 2 | [对时脚本](../../../xchain/round5/clock.py)使用 A 发出和收到响应的中点估计 B 减 A，误差界计入往返、时钟分辨率与计时差。现场只短时开放 B 的 TCP 39661，绑定范围沿用 `-pqlan` 规则。[测试](../../../xchain/round5/clock_tests.py)使用回环临时端口。现场 `check_time` 及矿池时间调用未变 |
| 3 | [固定编码和双人录入](../../../xchain/round5/identity.py)、[现场导出和比对](../../../xchain/round4/field.py)、[矿池口令前后复核](../../../xchain/round3/field/pool.py)、[新增测试](../../../xchain/round5/identity_tests.py)及[原有边界测试](../../../xchain/round4/field_tests.py)。记录包含七字段及附带的 `record_sha256`，最终指纹还覆盖证明文件 SHA-256 与独立预期 |
| 4 | [现场读取入口](../../../xchain/round4/backup.py)区分本机 `encrypted.json` 和备份导入。只看 `*.reserved`、`*.signed` 文件名决定是否追加人工核对提示。[第三轮格式样本](../../../xchain/round5/wallet_directory.py) |
| 5 | [Linux aarch64 正式构建](../../../xchain/round5/BUILD-LINUX.md)。GCC 13.3.0 将 crc32c 第 43 行函数地址警告当成错误。Clang 18.1.3 在 `src/sync.h:413` 不支持线程安全注解的参数包展开。沿用此前通过的 GCC 方案，在 C 和 C++ 的 Release 参数末尾均追加 `-Wno-error=address`，该类警告仍显示。禁止关闭 ARM64 CRC32C、移除 `-Werror` 或全局禁用警告 |
| 6 | [第五轮离线证据核验程序](../../../xchain/round5/verify.py)复核清单、前后版本、时间边界、身份、目录、构建、交易、浏览器事件与模拟序列。核验通过只表示本次随附记录内部一致 |

## 附录 B　复验命令

从本次提交的仓库根目录开始，使用 Bash、独立空目录和预先备齐的离线工具。`DEPS` 是依赖前缀，`NODE_MODULES` 是已安装依赖目录，`CHROME` 是本机测试浏览器。`PREV` 与 `OLD_DAEMON` 分别指向已核验的第三轮与 v2 本机节点。除本机隔离测试外不得使用以下命令。变量只指向测试目录，禁用真实身份、钱包和资金。失败时保留该次日志并停止，不自动重新发送付款。

### macOS 正式构建与第 1 项

Apple M1 Max、macOS 26.5 arm64、Apple Clang 21.0.0、CMake 3.31.10、OpenSSL 3.6.5、Python 3.9.6、Node v22.23.2。正式节点 SHA-256 为 `e49c5f91d05aa646325086c170f08ede6cf44deef09ef3afcd363589caef2267`，命令行程序为 `c2debe14724552c4ed441bf7c21422e262999c7cf59a0d9ca48a2bcdfe264913`。

```bash
set -eu
umask 077
export W="$PWD" XCHAIN_DEPS="$DEPS" PATH="$DEPS/bin:$PATH"
export LAB="$(mktemp -d)"
export BUILD="$LAB/build" DAEMON="$LAB/build/src/bitcoind"
cmake -S "$W" -B "$BUILD" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O2 -g0' -DCMAKE_C_FLAGS_RELEASE='-O2 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF \
  -DUSE_HARDENING=ON -Denable_debug=OFF -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF \
  "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" \
  "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$W/doc/xchain/M2/evidence/core/compat/apple-clang.cmake"
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
shasum -a 256 "$DAEMON" "$BUILD/src/bitcoin-cli"
otool -hv "$DAEMON"
nm -u "$DAEMON" | grep stack_chk
python3 -B -m xchain.round5.startup --build "$BUILD"
git diff a17ead1 ad31ba2 -- src/bitcoind.cpp src/chainparams.cpp xchain/round3/genesis.py
git diff --name-status a17ead1 ad31ba2 -- src CMakeLists.txt ':(glob)**/CMakeLists.txt'
git diff --name-status 0b0bc2e ad31ba2 -- src
```

### 第 2 至 5 项及第 6 项现场回归

虚构的创世指纹仅传给单次测试，不得填入现场记录。Linux 本轮只做文档核查，历史命令逐参数对照和三个版本例外顺序由附录 C 一并核对。

```bash
python3 -B -m unittest -v xchain.round5.clock_tests
python3 -B -m unittest -v xchain.round3.test_genesis
for suite in xchain.round4.field_tests xchain.round5.identity_tests xchain.round3.field.test_field \
             xchain.round4.backup_test xchain.round5.wallet_directory; do
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v "$suite"
done
sed -n '/^```bash$/,/^```$/p' xchain/round5/BUILD-LINUX.md | sed '/^```/d' | /bin/bash -n
python3 -B -m xchain.round4.identity --daemon "$DAEMON" --previous "$PREV"
python3 -B -m xchain.round3.isolation --daemon "$DAEMON" --v2 "$OLD_DAEMON"
```

### 第 6 项调难、上限和索引

```bash
python3 -B xchain/round3/difficulty.py --build "$BUILD" --th 234 --out "$LAB/daa"
python3 -B -m xchain.round3.check_series "$LAB/daa"
python3 -B xchain/pr1/subsidy/check.py --build "$BUILD" --scratch "$LAB"
python3 -B -m unittest -v xchain.m3.tests.test_index xchain.m3.tests.test_credit \
  xchain.m3.tests.test_envelope xchain.m3.tests.test_incremental xchain.m3.tests.test_compactsize
for test in xchain/m1/{isolation,accept,authorization,policy,budget}.py xchain/m2/mining/check_pool.py; do
  python3 -B "$test" --daemon "$DAEMON" --scratch "$LAB"
done
mkdir -m 700 "$LAB/limits"
python3 -B xchain/round3/sample.py "$LAB/limits" &
sampler=$!
trap 'touch "$LAB/limits/stop"' EXIT
for flag in 0 1; do
  XCHAIN_BENCH8336="$flag" python3 -B -m xchain.round3.bench \
    --daemon "$DAEMON" --lab "$LAB/limits" --blocks 1
done
touch "$LAB/limits/stop"
wait "$sampler"
trap - EXIT
python3 -B -m xchain.round3.summarize --lab "$LAB/limits" --out "$LAB/summary"
```

### 第 6 项钱包与 R8

测试浏览器使用全新独立配置，钱包和 R8 分时使用本机回环端口。两次容量测试分别走独立存储和导入页面。旧格式完整备份由第三轮代码生成。

```bash
export NODE_PATH="$NODE_MODULES"
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$LAB/m2"
node xchain/m4/r8/build.mjs "$NODE_MODULES" "$LAB/web"
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/extension"
esbuild="$NODE_MODULES/esbuild/bin/esbuild"
"$esbuild" xchain/m4/wallet/test_worker.mjs --platform=node --bundle --format=esm --outfile="$LAB/worker.mjs"
node "$LAB/worker.mjs" "$LAB/extension"
"$esbuild" xchain/m4/r8/test_transfer.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_transfer.mjs"
node "$LAB/test_transfer.mjs"
"$esbuild" xchain/round3/r8/test_recovery.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_recovery.mjs"
node "$LAB/test_recovery.mjs"
git show e7afdba:xchain/pr1/wallet/journal.mjs > "$LAB/third-journal.mjs"
(cd xchain/pr1/wallet && "$esbuild" --bundle --format=esm --platform=node \
  --outfile="$LAB/third-writer.mjs" < "$LAB/third-journal.mjs")
"$esbuild" xchain/pr1/wallet/test_previous.mjs --bundle --format=esm --platform=node --outfile="$LAB/test-previous.mjs"
node "$LAB/test-previous.mjs" "$LAB/third-writer.mjs"
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --restore-form --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" \
  --daemon "$DAEMON" --scratch "$LAB" --out "$LAB/m2-check"
/usr/bin/python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" \
  --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/r8-check"
```

## 附录 C　只读核验

在包含本报告的提交上，从仓库根目录执行。校验清单覆盖 [40 份证据](SHA256SUMS)。本机复核结果为 40 份通过、4,800 个模拟高度匹配、8 组时间边界通过、21,060 笔交易、5 个断线恢复步骤。Linux 本轮实测和真实创世均为空。

```bash
(cd doc/xchain/PR1-第五轮-20261229 && shasum -a 256 -c SHA256SUMS)
python3 -B -m xchain.round5.verify
```

**私链未验收，禁止合并。**
