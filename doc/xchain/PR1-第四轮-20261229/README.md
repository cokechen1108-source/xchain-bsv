# xChain BSV 极简抗量子版 · PR #1 第四轮验收报告

**私链未验收，禁止合并**　·　2026-12-29　·　[草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)

**结论**　创世时间、创世身份和旧备份三项修复已通过本机检查。macOS 正式构建的九项关键回归通过。**Linux 缺少本地离线运行环境，未构建、未回归，跨平台验收未完成。** 真实创世证明没有数据，封闭调难网尚未正向启动。本轮没有接矿机、没有跨机联调。

本轮代码为 [91e121b](https://github.com/cokechen1108-source/xchain-bsv/commit/91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f)。[第三轮基准和报告](../PR1-20261229/README.md)保留。目标 1 块 = 2 分钟 = 120 秒。1 测试币 = 100,000,000 最小单位。

| 项目 | 状态 | 证据及边界 |
|---|---|---|
| 1　创世时间 | 本机通过 | 8 组模拟时钟，覆盖临界秒以及出首块后的重启 |
| 2　唯一创世身份 | 本机通过 | 真实节点启动、回环握手、模拟现场文件比对。身份不同会断开 |
| 3　Linux 正式构建 | 没有数据 | 无可用的本机离线系统镜像或容器运行环境 |
| 4　旧格式备份 | 本机通过 | 浏览器扩展和现场命令行钱包均拒绝只含种子的旧备份 |
| 5　第三轮关键回归 | 部分完成 | macOS 通过，Linux 仍缺整组数据 |

## 1　创世时间不合格时停止起链

此前手册依靠人工核对，创世服务还允许超前 60 秒。现在**未来容差为 0 秒**。创世时间等于当前秒可以继续，超前 1 秒就停止。这能避免两台机器把同一个未来时间当成不同状态。若提示「模板未就绪」，先检查创世时间和两机对时，等时钟自然追上，禁止改系统时间或证明内容。

创世服务在处理提交和写文件前分别检查。节点启动时拒绝未来时间。首次启动前的现场脚本检查 24 小时窗口。原目录重启时，先允许读取已有链的高度，再由矿池据实判断。矿池在提示输入口令前后各检查一次，运行中每 5 秒复查。**满 86,400 秒仍是高度 0，就禁止启动或停止矿池。** 已经有第 1 块时，重启不受这一期限限制。此限制只管现场操作，不改变区块有效性。

| 距创世的秒数 | 当前高度 | 实际测试输出摘要 |
|---:|---:|---|
| −1 | 0 | 拒绝，提示超前 1 秒 |
| 0 | 0 | 通过 |
| 300 | 0 | 通过 |
| 86,399 | 0 | 通过 |
| 86,400 | 0 | 拒绝，满 24 小时仍无第 1 块 |
| 86,401 | 0 | 拒绝 |
| 86,401 | 1 | 通过 |
| 172,800 | 720 | 通过 |

[创世服务 11 项](evidence/tests/genesis.txt) · [时间与身份 5 项及逐秒输出](evidence/tests/time_identity.txt) · [现场脚本 8 项](evidence/tests/pool.txt)。测试使用模拟时钟、内存协议消息和本机回环，未生成有效创世证明。跨过 24 小时的测试最初误改了创世时间，修正为只移动模拟本机时钟后通过。**创世时间和启动边界需独立专家审查。**

## 2　同一条链固定一份创世证明

两台机器即使网络名称相同，也可能各自拿到不同证明。现场只允许一台矿机求解一份证明。A 机验证后通过离线介质原样交给 B 机，B 机不另行求解。两人核对完整创世指纹和证明文件指纹，独立记录最终身份。两台机器启动时都要录入这一预期值，不能各自从本机证明自动填入。

| 检查位置 | 验收结果 |
|---|---|
| 启动 | 不给预期指纹，或格式错误，拒绝启动。实际与预期不同，打印两项指纹并拒绝，数据目录未写入 |
| 握手 | 同一身份可连接。不同身份明确断开并记录双方指纹。缺失指纹也断开 |
| 启动后 | 两端从本机节点导出身份记录。A 用脚本自动核对两份记录、证明文件指纹、本机节点及独立预期。身份不同、记录过期或缺失会停止流程 |
| 矿池 | 启动前强制复核，不能仅凭节点显示已连接继续 |

[节点启动与握手原始记录](evidence/chain/identity.jsonl) · [参数拒绝记录](evidence/chain/isolation.jsonl) · [双机记录模拟比对](evidence/tests/time_identity.txt)

**现场两台节点必须同时升级。** 第三轮的同名 v3 节点不发送创世指纹，实际旧程序发出的握手已被新版拒绝。网络名称、魔数、创世目标和签名域保持不变。

本机启动不一致的测试使用快测网真实创世块与另一预期值。握手负例在同一回环网络中只替换测试消息里声明的创世指纹，保留原网络魔数。正例用两个真实快测节点，另有实际区块同步回归。现场记录用虚构指纹和模拟节点接口。没有使用两份真实封闭网证明。

**创世身份由现场文件决定、启动时再固定预期指纹的设计需独立专家审查。** 身份记录有效期 30 分钟，本身未签字，可信离线交接和两人核对仍有必要。握手声明不能代替对端身份认证。[创世操作手册](../../../xchain/round3/GENESIS.md) · [两机核对、启动与停机命令](../../../xchain/round3/field/README.md)

## 3　Linux 正式构建未能开始

[本机环境检查记录](evidence/linux-inventory.json)显示，检查时 Mac 可用约 20.88 GB。核对了 15 个运行工具、8 类应用、常见镜像和缓存位置。Docker 命令只是指向已不存在应用的链接，本机没有 Docker 套接字。系统有虚拟化框架，但在核查范围内没有找到可启动的离线 Linux 系统或镜像。已有单独的共享库不能提供完整系统及编译环境。

| 事项 | 实际状态 |
|---|---|
| 创建本地 Linux 容器或虚拟机 | 未创建。没有联网下载，未连接公网服务器，未借用远程机器 |
| Linux 系统、架构、编译器、优化与加固、调试开关、程序 SHA-256 | 没有数据 |
| Linux 回归、证据导出 | 没有数据 |
| 删除测试环境 | 未创建，无环境可删除 |

后续需在这台 Mac 上准备离线系统镜像、匹配架构的编译器与依赖、测试浏览器及旧节点对照程序。先隔离外网，再按[构建手册第 1 节](../../../xchain/round3/field/README.md)编译并逐项复验。核实证据已拷出且可读后，再删除当次新建环境。本轮 GitHub 操作仅用于核对与推送指定 PR，测试节点只使用回环。

## 4　拒绝缺少签字历史的旧备份

只用种子可以恢复账户，但无法知道以前签过哪些交易。此次同时核对了演示扩展和将来现场使用的 Python 钱包。两个钱包的完整备份格式各自独立，不能交换导入。

- **浏览器扩展**拒绝导入和解锁第 1 版。真实浏览器提示「第 1 版备份只含种子，缺少签字记录，已拒绝恢复和签字。请在空白配置中使用带签字记录的最新第 3 版完整备份。」新建钱包从第一刻就有经过认证的空记录，允许首次签字。[真实浏览器 5 个配置、18 个事件](evidence/wallet/wallet.json) · [模拟后台 95 次拒绝](evidence/wallet/worker.json)
- **既有完整备份**使用第三轮代码生成一笔真实测试签名，再用本轮代码恢复。地址、签名和交易原文相同，重复申请遭拒，没有广播。[旧版完整备份兼容性](evidence/wallet/previous-v3.json)
- **现场钱包**新建后可正常签字。导出时必须已有签字记录，旧种子文件和内部快照都不能当完整备份导入。恢复会重建每笔来源登记，已签过的来源在再次确认之前即被拒绝。来源登记缺失或多余时停止签署和导出。[现场钱包 6 项离线测试](evidence/tests/backup.txt)

| 容量路径 | 签字笔数 | 签字耗时 | 恢复耗时 | 逐笔核实 / 拦截重复 |
|---|---:|---:|---:|---:|
| [Chrome 本地签署，独立内存恢复](evidence/wallet/capacity.json) | 5,001 | 13,011 毫秒 | 1,151 毫秒 | 5,001 / 5,001 |
| [独立生成记录，经真实文件控件导入扩展](evidence/wallet/full-import.json) | 5,001 | 7,478 毫秒 | 5,023 毫秒 | 5,001 / 5,001 |

两次分别生成测试账户和合成来源，均未广播。每份完整备份 113,158,258 字节。文件导入核对了全部头字段和逐条有序密文，存储调整对象属性顺序不影响内容。

**剩余风险**　任何旧快照都无法得知它生成以后才发生的签署。只使用最新完整备份，不能把同一钱包恢复到多台机器并发签字。现场钱包首笔签字前没有可导入的完整历史，须妥善保护本机原件。密钥、资金和防重签存储需独立专家审查。

## 5　对照第三轮的关键回归

| 检查项 | macOS 正式构建实际结果 | Linux |
|---|---|---|
| 起步难度 | [0x1a0290ef](evidence/sim/summary.json)，按 234 TH/s 计算期望 120.000317 秒 | 没有数据 |
| 调难 | 前 147 块固定，第 148 块起按 BSV 原版 144 块滚动计算。四档各 1,200 块，[4,800 次一致](evidence/sim/compare.json) | 没有数据 |
| 正式构建 | [Release、优化与加固开启](evidence/build.json)，两项调试自检均为关 | 没有数据 |
| 验签上限 | [单笔 128 通过、129 拒绝](evidence/chain/accept.jsonl)。封闭网及快测 A 为 1,024，压测 B 独占 8,336。带局域网参数或在封闭网启用压测均拒绝 | 没有数据 |
| 断线取回 | [直付、付款凭证、履约、好评、指控](evidence/r8/browser.json)各一次恢复，原文和交易号相同，25 次篡改均无弹窗、无提交 | 没有数据 |
| 签字记录 | 两轮各 5,001 笔，完整恢复后逐笔拒绝重签 | 没有数据 |
| 信用索引 | [27 项通过](evidence/tests/compactsize.txt)，含大计数、非最短编码拒绝，保留共同签署付款索引 | 没有数据 |
| 局域网地址 | [网段首地址、广播地址及保留目标拒绝](evidence/chain/isolation.jsonl)，保留中文提示 | 没有数据 |
| 网络隔离 | [旧 v2 两网和压测 B 到快测 A 均断开](evidence/chain/peers.jsonl)，同网新版节点可同步 | 没有数据 |

**回归范围与差异**

- 此次复核上限，每档全单签、全双签、混合各 1 块。共 6 个满额块，21,060 笔正常交易全部入池，两端一致。A 拒绝 1,025 次，B 拒绝 8,337 次。封闭网默认值由节点参数复核，尚未实网出块。第三轮性能对比每种组合 5 块，本轮样本不重算性能结论。[A 原始结果](evidence/bench/xchain-pq-fast-v3.jsonl) · [B 原始结果](evidence/bench/xchain-pq-load-v3.jsonl) · [汇总](evidence/bench/summary.json)
- 第三轮旧版 v3 握手和仅含种子的第 1 版恢复由可用改为拒绝，均为本轮预期行为。其余上述 macOS 检查未发现与第三轮预期冲突。另对比[奖励总量差额为 0](evidence/sim/rewards.json)、[按字节计费](evidence/chain/policy.jsonl)、[区块预算](evidence/chain/budget.jsonl)、[签署授权](evidence/chain/authorization.jsonl)和[软件出块重组](evidence/chain/check_pool.jsonl)。
- R8 首次在[浏览器启动阶段退出](evidence/r8/launch-attempt.jsonl)，没有发起付款。经批准使用本机独立测试配置复测。两单共 2 次付款请求、24 次弹窗确认、15 笔交易和 13 条记录。回退 3 块、接入 4 块后双方停止，重复付款为 0。[恢复正反例](evidence/r8/recovery.json) · [文件传输](evidence/r8/transfer.json)
- 合成文件 37,748,873 字节。上架准备 11,806 毫秒、弹窗等待 28 毫秒。损坏包被拒，付款请求为 0。正确包付款前验包 1,582 毫秒，付款准备 136 毫秒、弹窗等待 11 毫秒。取回准备 445 毫秒、弹窗等待 13 毫秒。下载与原件 SHA-256 均为 `db160cd0b892d522c4a638ebf3162a1ab7f3ce4d65e879facaf7da9c67829950`。

## 现场仍没有数据

| 待验内容 | 状态 |
|---|---|
| 封闭网真实创世证明、真实指纹、正向启动和首块 | 没有数据 |
| 两台物理机同步、传播延迟及现场资源消耗 | 没有数据 |
| S21 Pro 真机兼容、有效与过期份额 | 没有数据 |
| 连续 24 小时自然出块、平均间隔 | 没有数据 |
| 真实孤块数和孤块率 | 没有数据 |
| 真机奖励满 100 块成熟后签字花费并确认 | 没有数据 |
| 独立专家签字 | 没有数据 |

共识、资金、密钥、签名、脚本、防堵上限和创世身份均**需独立专家审查**。本机结果不能批准合并、部署、提高正式验签预算或开始实机联调。

## 附录 A　提交与源码核对

本轮在 `dev/minimal-pq-bsv` 从 `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` 追加。第 1、2、4 项实现及第 5 项测试代码统一为 `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f`。第 3 项未产生 Linux 程序，环境核查和以上全部结果随本报告提交。

[本轮 src 清单](evidence/round4-src.tsv)只修改两个文件，新增 0 个。对照官方 BSV v1.2.3 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a`，[累计涉及 19 个文件](evidence/upstream-src.tsv)。

| 项目 | 位置与职责 |
|---|---|
| 1 | [src/bitcoind.cpp](../../../src/bitcoind.cpp) 启动检查、[创世服务](../../../xchain/round3/genesis.py)写前校验、[现场预检和身份工具](../../../xchain/round4/field.py)、[矿池](../../../xchain/round3/field/pool.py)按高度检查 |
| 2 | 同一启动文件校验 `-pqexpected` 和 `-pqgenesis`。[src/net/net_processing.cpp](../../../src/net/net_processing.cpp) 仅对三个 PQ 网络在 VERSION 末端附加 32 字节真实创世指纹，在 VERACK 前核对。其他网络沿用原格式。[回环测试](../../../xchain/round4/identity.py) |
| 3 | [本机工具和镜像清点](evidence/linux-inventory.json)。没有 Linux 二进制或 Linux 构建编号 |
| 4 | [扩展导入](../../../xchain/pr1/wallet/storage.mjs)、[记录认证](../../../xchain/pr1/wallet/journal.mjs)、[签署入口](../../../xchain/pr1/wallet/signer.mjs)、[现场钱包](../../../xchain/round3/field/wallet.py)、[加密备份](../../../xchain/round4/backup.py) |
| 5 | [本轮证据复核](../../../xchain/round4/verify.py)、[启动拒绝与隔离](../../../xchain/m1/isolation.py)、[旧网验证](../../../xchain/round3/isolation.py)及第三轮原有回归入口 |

本轮未改共识参数或区块有效性判断。核对与官方的累计差异，没有新增自定义时间锁、哈希锁、交易自省、P2SH32、交易到期高度、业务分账、强制退款、交易限额、三钥找回、仲裁钥匙、旧 16 项模板、每 8 块调难或高度 128 自动扩块。高度 127、128、129 的模板上限均为 128,000,000 字节。保留双 SHA-256、BSV 滚动调难、ML-DSA-44 单签及双方共同签字、奖励频率系数 5、减半周期 1,050,000 块和原费率规则。没有引入托管、仲裁或平台代签。RC2、v6.2、历史报告及其他分支未改动。

## 附录 B　构建与复验命令

从仓库根目录执行。仅复核随附数据时只执行末节。所有测试使用独立目录和临时身份，禁止复用现场钱包、真实节点目录或真实资金。以下是本机实际命令的可移植路径写法。`DEPS` 为离线依赖前缀，`LAB` 与 `BUILD` 为尚不存在的绝对路径。`V2` 和 `PREVIOUS` 分别指上一代 v2 与第三轮 v3 本地节点程序。`NODE_MODULES`、`CHROME` 指向现成离线依赖及 Chrome for Testing。实际使用 Python 3.9.6，浏览器脚本使用装有 Playwright 的 `/usr/bin/python3`。

### 第 3、5 项　macOS 对照构建

macOS 26.5 arm64、Apple M1 Max、32 GiB、Apple Clang 21.0.0、CMake 3.31.10、OpenSSL 3.6.5。编译命令及二进制核对了 `-O2`、栈保护、`_FORTIFY_SOURCE=2` 与 PIE。`enable_debug=OFF`，节点的 `fDefaultConsistencyChecks` 和 `fTestBlockCandidateValidity` 均为假。

- `bitcoind` SHA-256 为 `e49c5f91d05aa646325086c170f08ede6cf44deef09ef3afcd363589caef2267`。
- `bitcoin-cli` SHA-256 为 `c2debe14724552c4ed441bf7c21422e262999c7cf59a0d9ca48a2bcdfe264913`。

```bash
set -eu
umask 077
export W="$PWD" XCHAIN_DEPS="$DEPS" PATH="$DEPS/bin:$PATH"
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
mkdir -m 700 "$LAB" "$BUILD"
export DAEMON="$BUILD/src/bitcoind" TMPDIR="$LAB"
cmake -S "$W" -B "$BUILD" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O2 -g0' -DCMAKE_C_FLAGS_RELEASE='-O2 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF -DUSE_HARDENING=ON \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF \
  "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" \
  "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$W/doc/xchain/M2/evidence/core/compat/apple-clang.cmake"
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
shasum -a 256 "$DAEMON" "$BUILD/src/bitcoin-cli"
otool -hv "$DAEMON"
nm -u "$DAEMON" | grep stack_chk
```

Linux 只做了本机环境排查。核对本机命令和应用可用性、Docker 链接及本地套接字，并在下载目录、项目目录和常见镜像位置使用最多 7 层的文件名筛查。检查范围和命中数见第 3 项原始记录。以下为可复查的基础命令，不启动任何容器服务。

```bash
uname -sm
df -k .
for tool in docker colima limactl podman nerdctl orbctl vfkit tart qemu-system-aarch64 \
  qemu-system-x86_64 container multipass VBoxManage krun finch; do
  command -v "$tool" || printf '%s unavailable\n' "$tool"
done
ls -l /usr/local/bin/{docker,com.docker.cli,docker-compose}
test -S /var/run/docker.sock || echo 'Docker socket unavailable'
```

### 第 1、2、4 项　时间、身份和现场钱包

下列虚构指纹只传给单次测试进程，不能作为创世证明或实际预期值。

```bash
python3 -B -m unittest -v xchain.round3.test_genesis
for suite in xchain.round4.field_tests xchain.round3.field.test_field xchain.round4.backup_test; do
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v "$suite"
done
python3 -B -m xchain.round4.identity --daemon "$DAEMON" --previous "$PREVIOUS"
python3 -B -m xchain.round3.isolation --daemon "$DAEMON" --v2 "$V2"
```

### 第 4、5 项　浏览器、签字日志和 R8

按[钱包构建与容量命令](../../../xchain/round3/wallet/README.md)、[旧版备份兼容命令](../../../xchain/pr1/wallet/README.md)和 [R8 测试包构建命令](../../../xchain/m4/README.md)先生成各自独立的测试包。关键调用如下。M2 与 R8 分时独占回环端口，使用全新测试配置。若失败保留记录，不自动重发付款。

```bash
node "$LAB/test_worker.mjs" "$LAB/extension"
node "$LAB/test-previous.mjs" "$LAB/third-writer.mjs"
node "$LAB/test_transfer.mjs"
node "$LAB/test_recovery.mjs"
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --restore-form --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" \
  --extension "$LAB/m2" --daemon "$DAEMON" --scratch "$LAB" --out "$LAB/m2-check"
/usr/bin/python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" \
  --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/r8-check"
```

### 第 5 项　节点、调难、信用索引与验签边界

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

### 随附证据的只读核验

[SHA256SUMS](SHA256SUMS)覆盖 34 份证据。复核脚本还会检查节点二进制指纹、时间输出、握手、备份、交易数及恢复记录，并用原始采样重算统计值。随附的[模拟时间序列](evidence/sim/series.txt)含未求解模板的比对值，不得用于现场。

```bash
(cd 'doc/xchain/PR1-第四轮-20261229' && shasum -a 256 -c SHA256SUMS)
python3 -B -m xchain.round4.verify
```
