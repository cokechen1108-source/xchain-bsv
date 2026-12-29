# xChain PR #1 · 第七轮后的 Linux 正式构建与回归

**私链未验收，禁止合并。**　2026 年 12 月 29 日（北京时间） · [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)

**Linux 正式构建成功。回归已全部执行，部分项目缺少完整数据。** 五个指定版本和三个额外对照版本均编出节点及命令行工具。13 项主回归中，12 项一致，第 9 项网络隔离部分一致。奖励与费用等附项一致，真实封闭网未来时间检查 P2 没有数据。第六轮九组专项中 7 组一致、2 组部分一致。第七轮四组中 2 组一致、2 组部分一致。

共 28 行，22 行一致、5 行部分一致、1 行没有数据。同一原因可能影响多行。执行记录共 76 条命令，其中 71 条正常结束，5 条退出码为 1，已逐一保留。另按用例计，10 组单元测试共 76 项通过。

**需要负责人留意的缺口**是三网参数和规则升级的临时核对程序未能链接，以及两组扩展握手测试要求与 Mac 留档程序逐字节相同。下表把有实测依据的部分和没有数据的部分分开。**共识、资金、密钥、签名、脚本、防堵、创世身份与本次编译办法均需独立专家审查。**

## 1　主回归与附项

表中检查项可直接打开证据。另附[三张表的完整数据](evidence/comparison.tsv)。判为“一致”限本轮与第七轮 Mac 共同测试的范围。已有结果相符、仍缺必要复核的项目列为“部分一致”。

| 编号 | 检查项 | 第七轮 macOS | Linux 实测 | 是否一致 |
| --- | --- | --- | --- | --- |
| 1 | [起步难度](evidence/sim/summary.json) | 0x1a0290ef，234 TH/s 下期望 120.000317 秒 | 同一难度值，理论 120.000317 秒，未实挖 | 一致 |
| 2 | [滚动调难](evidence/sim/compare.json) | 前 147 块固定，第 148 块开始滚动 144 块，4 档共 4,800 个高度相符 | 4 组各 1,200 个高度吻合，完整序列与 Mac 逐字节相同 | 一致 |
| 3 | [正式构建](evidence/build.json) | 开启优化和加固，主版本两项调试自检均关闭 | 8 版共 16 个程序编出。最新节点库两项均为 0 | 一致 |
| 4 | [验签上限](evidence/bench/summary.json) | 单笔 128，封闭和快测每块 1,024，压测 8,336。6 个满额块 21,060 笔，各超 1 次拒绝 | 单笔 128 通过、129 拒。快测和压测 6 块共 21,060 笔，1,025 和 8,337 次被拒，封闭网只核对参数 | 一致 |
| 5 | [断线取回](evidence/r8/browser.json) | 五种操作取回原文，无重签，篡改被拒 | 五种操作原文和交易号相同，25 次篡改无弹窗、无提交 | 一致 |
| 6 | [签字日志](evidence/wallet/full-import.json) | 两种恢复方式各 5,001 笔，恢复后防重签 | 独立存储与实际导入各复验 5,001 笔，分别拦截重签 5,001 笔，两路均未广播 | 一致 |
| 7 | [信用索引](evidence/credit/acceptance.jsonl) | 27 项、节点联验均通过 | 同名 27 项通过，独立节点联验完成 | 一致 |
| 8 | [局域网地址](evidence/chain/isolation.jsonl) | 首地址、广播地址和保留目标被拒，有中文提示 | 两种网段的首地址、广播地址及保留目标均拒绝，保留中文提示 | 一致 |
| 9 | [网络隔离](evidence/chain/peers.jsonl) | 基本隔离通过，另有两组各 13 份独立报文 | v2 两网、压测网连快测均断开，同网可同步。两组独立报文未通过脚本指纹预检 | 部分一致 |
| 10 | [创世时间](evidence/tests/time_identity.txt) | 8 组时限、11 项创世工具检查通过 | 8 组模拟条件与 Mac 相同，11 项创世工具检查通过 | 一致 |
| 11 | [唯一创世身份](evidence/chain/identity.jsonl) | 错误预期不落盘，错误或缺失指纹断开，相同身份可连，双人核对通过 | 错误预期不写目录，身份不同、缺失、旧版均断开，同网同身份连接，双人核对 6 项通过 | 一致 |
| 12 | [旧备份与钱包目录](evidence/tests/directory.jsonl) | 拒绝仅含种子的旧备份，4 类旧钱包目录只读、指纹不变 | 扩展与现场钱包拒绝旧备份。4 类旧钱包目录均未签字、指纹不变 | 一致 |
| 附 | [奖励、费用及重组](evidence/chain/check_pool.jsonl) | 奖励差额 0，按字节计费，区块预算、签署授权和重组通过 | 奖励差额 0，按字节计费、预算、签署授权和软件重组通过 | 一致 |
| P2 | [真实封闭节点拒绝未来时间](evidence/cpp/startup.json) | 没有数据，缺真实创世证明 | 没有真实封闭网创世证明，正式程序无法进入对应的时间判断 | 没有数据 |
| 13 | [独立启动检查程序](evidence/cpp/startup.json) | 未来 1 秒拒绝，当前和过去 300 秒通过 | 独立程序 10 组符合预期，包括 +1、0、−300 秒。正式节点拒绝测试证明和未知参数，未写目录 | 一致 |

- **难度与奖励。** [起步难度模拟](evidence/sim/summary.json)用 234 TH/s 作理论计算，未实际挖矿。[完整调难序列](evidence/sim/series.txt)与 Mac 一致，[奖励总量差额](evidence/sim/rewards.json)为 0。目标间隔 120 秒，1 测试币等于 100,000,000 最小单位。
- **交易与费用。** [3,839 字节交易](evidence/chain/policy.jsonl)在两种本机打包费率下分别入选和未入选，两个节点最终接受同一区块。[签署授权](evidence/chain/authorization.jsonl)拒绝四种错误输入，正确的双输入可通过。另有[单签上限](evidence/chain/accept.jsonl)、[双人共签](evidence/chain/joint_node.jsonl)和[区块预算](evidence/chain/budget.jsonl)的原始结果。封闭网的 1,024 次只核对参数，未测封闭网实块。
- **签字与备份。** [独立存储恢复](evidence/wallet/capacity.json)和[真实表单导入](evidence/wallet/full-import.json)分别检查 5,001 笔。另见[钱包后台](evidence/wallet/worker.json)、[现场钱包](evidence/tests/backup.txt)、[双人核对](evidence/tests/identity.txt)及[信用索引 27 项](evidence/tests/compactsize.txt)。
- **节点和脚本的时间检查。** [11 项创世工具](evidence/tests/genesis.txt)和[8 组时限模拟](evidence/tests/time_identity.txt)通过。第 13 项从正式节点启动逻辑逐字提取判断，在独立程序中使用低难度测试样本。正式节点直接拒绝了这一样本，无法凭此证明 P2。

### 大文件处理和签字分开计时

[浏览器双节点原始记录](evidence/r8/browser.json)共 143 条事件、24 个签字弹窗、2 次付款请求、15 笔交易与 13 条记录。37,748,873 字节合成文件上架准备 10,353 毫秒，等待弹窗 13 毫秒。损坏文件被拦截，付款请求与弹窗均为 0。正确文件付款前核验 337 毫秒，首次付款准备 146 毫秒、弹窗 13 毫秒，断线取回准备 341 毫秒、弹窗 11 毫秒。下载后与原件指纹相同。旧链回退 3 块、接上 4 块后双方暂停，刷新后仍暂停，重复付款 0 次。[传输检查](evidence/r8/transfer.json)与[恢复单测](evidence/r8/recovery.json)另列。

## 2　第六轮九组专项在 v4 的复验

| 编号 | 检查项 | 第七轮 macOS | Linux 实测 | 是否一致 |
| --- | --- | --- | --- | --- |
| 六-1 | [第 1 块启用 Chronicle](evidence/chronicle/node.json) | 三网从第 1 块启用，64 组抗量子判断保持一致，普通输出仍不能花费 | 源码为第 1 块。双节点验证普通输出不能花费。两版临时程序链接失败，64 组对照没有数据 | 部分一致 |
| 六-2 | [交易版本](evidence/legacy7/versions.json) | 自有 6 笔版本 1，同网历史原文可恢复，改费、版本、原文被拒 | 6 笔版本 1 获确认。历史格式 2、2、1 的原文相同，更改被拒。双语言互验通过 | 一致 |
| 六-3 | [并行验签与缓存](evidence/verify6/1-after.jsonl) | 两档实算次数 3 → 2，单签与共签各 17 类缓存条件，错签不改变链尖 | 两档均 3 → 2，各 17 组缓存条件，拒绝末笔错签，链尖未变 | 一致 |
| 六-4 | [本机接收与打包策略](evidence/policy6/after.jsonl) | 130 笔选 116 笔，共 7,986,600 字节，接受有效外来整块 | 超大交易、拆分备注、过小金额和超量输出按策略拒收。130 选 116，7,986,600 字节。外来有效整块通过 | 一致 |
| 六-5 | [对时与窗口](evidence/clock6/window.jsonl) | 6 项对时、5 项认证、7 组窗口。误差界 2 秒，交接等 4 秒，首块 24 小时 | 6、5、7 组通过，零容差、2 秒和 24 小时规则保持。自然等待 4.005913 秒 | 一致 |
| 六-6 | [防备份回退](evidence/legacy7/workers.json) | 第 100 笔备份，签到第 101 笔后拒旧、可恢复最新备份，无历史默认只读 | 两类钱包均拒绝第 100 笔时的旧副本、恢复第 101 笔并拒重签。无记录默认只读 | 一致 |
| 六-7 | [奖励成熟](evidence/chain/check_pool.jsonl) | 三网 500，官方四网 100。深度 499 拒绝，达 500 后在第 506 块确认 | 快测 499 拒绝，500 后付款在第 506 块确认。浏览器与现场工具通过。七网参数只核对源码 | 部分一致 |
| 六-8 | [网络地址前缀](evidence/sdk6/networks.json) | 6 个前缀，拒绝 54 个样例，网页另拒 4 个错网与 4 个旧通用前缀 | 6 个前缀、54 个拒绝样例，网页 4 + 4 项拒绝，锁定脚本不变 | 一致 |
| 六-9 | [错报创世指纹](evidence/node6/handshake.json) | 同网络识别码错报 5 次封禁 15 秒，约 15.85 秒恢复 | 5 次错误后封禁 15 秒，封禁期间正确连接也被拒，约 15.56 秒恢复 | 一致 |

[两种语言互验](evidence/sdk6/interop.json)、[网页端业务记录](evidence/sdk6/m3-js.json)、[自有交易双节点验证](evidence/chain/sdk_node.jsonl)和[现场钱包第 100、101 笔测试](evidence/tests/backup6/field.txt)均有独立记录。历史格式测试只在生成样本前由原脚本准备同一网络的生成器，没有修改已签的交易或备份。

[时钟校验](evidence/tests/clock.txt)、[对时认证](evidence/tests/time_auth.txt)和[自然等待](evidence/clock6/wait.txt)均为本机测试。错报创世身份的 5 次包括 2 次长度异常和 3 次指纹不符。网络识别码本身不同的旧报文走另一条处理路径。

## 3　第七轮专项与地址使用

| 编号 | 检查项 | 第七轮 macOS | Linux 实测 | 是否一致 |
| --- | --- | --- | --- | --- |
| 七-1 | [三网新身份](evidence/derive.json) | 6 个新识别码不重复，端口不变。相对第六轮仅 3 个底层文件 15 行 | 推导及源码核对相符，正式库参数核对程序链接失败 | 部分一致 |
| 七-2 | [旧程序和旧节点目录](evidence/logs/status.tsv) | 快测和压测各拒 13 份异网报文，两个第六轮目录各 34 项未变，封闭网用模拟目录 | 第三、第六轮与 v2 隔离用例通过。扩展脚本在 M1 指纹核对时停止，报文和旧节点目录没有数据 | 部分一致 |
| 七-3 | [先入池再出块](evidence/pool7/summary.json) | 两档两版各 5 块，共 93,600 笔。中位数 24.16 → 12.94 和 145.44 → 60.62 毫秒 | 20 块 93,600 笔选入并获确认。两档中位数分别为 11.14 → 4.31 和 61.60 → 28.92 毫秒 | 一致 |
| 七-4 | [旧签名、备份和地址](evidence/legacy7/domains.json) | 拒绝旧签名、旧共签份额和旧备份，同类旧地址仍被接受 | 拒绝旧签名、旧份额与旧备份。旧快测与封闭网同类地址通过检查，符合已定 B 方案 | 一致 |

**三网已换到 v4。** [第六轮旧节点](evidence/chain/identity.jsonl)、[第三轮旧节点](evidence/chain/identity-third.jsonl)以及 [v2 与跨网连接](evidence/chain/peers.jsonl)在已测组合中均与新版隔离。新版快测同身份可以握手，缺少或报错创世指纹会断开。没有把基础用例推及未执行的全部异网报文。

**已定 B 方案为不改代码，现场封存第 3 版测试钱包。** 第 3 版和第 4 版同类网络的地址开头相同，封闭网为 `xccl1:` 和 `xccl2:`，快测网为 `xcft1:` 和 `xcft2:`，压测网为 `xcld1:` 和 `xcld2:`。旧快测地址可以通过[新快测付款计划检查](evidence/legacy7/domains.json)，[旧封闭网地址](evidence/legacy7/field.json)也会被新版现场工具接受。粘贴这类地址没有版本错误提示，符合本次约定。现场只认新钱包现场导出的地址。本轮没有实际封存钱包。对外上线后再换版本时，按已定安排同步更换地址开头。

旧网络签名在新版交易池和候选块均因 `pq-signature` 被拒，原来源未花费。旧网页签名、业务记录签名和共签份额均被拒。旧扩展备份虽能暂存，但打开日志时被拒且清空暂存。现场完整备份在旧版可恢复、在新版拒绝并且未创建钱包。这些检查使用合成测试资料。

### 两种计时分开看

正式节点日志的整块连接耗时，单位为毫秒。箭头左边为第五轮，右边为第七轮。只比较验证行为，**耗时受机器影响，只作参考**。下表中每个“先入池”数字是 5 块的中位数，另两种直接交块的数字各只有 1 次测量。

| 交易流程 | 每块验签次数 | Mac 第五轮 → 第七轮 | Linux 第五轮 → 第七轮 |
| --- | --- | --- | --- |
| 先入池再出块 | 1,024 | 24.16 → 12.94 | 11.14 → 4.31 |
| 直接交块，交易有依赖 | 1,024 | 100.73 → 23.57 | 77.93 → 11.74 |
| 直接交块，交易相互独立 | 1,024 | 32.75 → 27.86 | 8.57 → 8.73 |
| 先入池再出块 | 8,336 | 145.44 → 60.62 | 61.60 → 28.92 |
| 直接交块，交易有依赖 | 8,336 | 752.76 → 150.41 | 645.01 → 94.60 |
| 直接交块，交易相互独立 | 8,336 | 144.79 → 170.85 | 59.81 → 66.22 |

其中，直接提交独立交易整块时，Linux 第七轮两档单次耗时均高于第五轮。先入池再出块与直接交块的缓存条件不同，不能合成一个提速比例。这里的计时不含签字、逐笔提交、组装、请求往返和对端同步。未据此推算持续吞吐、跨机或矿机表现。

- 逐笔入池使用各自的网络和创世身份。按顺序取样[快测第五轮](evidence/pool7/0-fifth.jsonl)、[快测第七轮](evidence/pool7/0-v4.jsonl)、[压测第七轮](evidence/pool7/1-v4.jsonl)、[压测第五轮](evidence/pool7/1-fifth.jsonl)。每块发送、入池和选入的交易集合一致，两端确认。原始值和中位数见[汇总](evidence/pool7/summary.json)。汇总内另列的历史参考值不作为本次 Linux 直接交块数据。
- 直接交块计数见[快测旧版](evidence/verify6/0-before.jsonl)、[快测新版](evidence/verify6/0-after.jsonl)、[压测旧版](evidence/verify6/1-before.jsonl)、[压测新版](evidence/verify6/1-after.jsonl)。两档依赖交易计数时使用的线程从 1 增至 9，独立交易两版均为 16。正式程序仅用于计时，额外计数使用临时链接的程序。

## 4　失败记录和数据缺口

本次失败集中在三个测试入口，未修改代码、构建文件、测试脚本或预设指纹。具体原文和位置见附录 C。

### 仍没有数据的现场项目

- 尚无封闭网真实创世证明、成功启动和首块，首次真实启动对未来时间的处理（P2）没有数据。[正式启动代码](evidence/host/11-static-check.txt)先核对实际证明和预期指纹，再检查时间。快测和压测不执行这条封闭网判断。第 13 项只覆盖独立测试程序及正式节点拒绝测试输入，未改系统时间或正式节点的难度。
- 第六轮和 v4 封闭网间真实握手、v4 封闭网同网及跨网握手、真实旧封闭数据目录均没有数据。
- 两台物理机同步、传播、对时和运行期间漂移，S21 Pro 真机兼容及份额，24 小时自然出块、孤块数和孤块率，真实奖励等满 500 块后的花费均没有数据。
- 未取得独立专家签字。没有更换地址前缀或网络标识，没有进行现场操作，未部署、未合并。

## 5　环境清理

**本轮环境已删除。** 已按原始清单核实导出内容并打开报告，随后删除本次虚拟机、虚拟磁盘、专用临时管理密钥和 Ubuntu 镜像，保留 Lima 及其他环境。[删除与复查记录](evidence/host/cleanup.txt)

## 附录 A　运行环境、版本和构建

### 版本范围

本轮检出 `dev/minimal-pq-bsv` 的实际顶端 `f21204d9ad874a394ab69a3426192ab6ace32ad6`。相对第七轮代码 `6249d3a129601121bb16153b4da0d475ec26291a`，只多了第七轮 macOS 报告目录。[分支历史](evidence/host/01-repo.txt)和[差异核对](evidence/host/01-code.txt)记录了实测版本。第五轮使用报告提交 `b7127c0`，已核对其节点及测试目录和代码提交 `ad31ba2` 相同。

以 [第七轮 macOS 报告](https://github.com/cokechen1108-source/xchain-bsv/blob/f21204d9ad874a394ab69a3426192ab6ace32ad6/doc/xchain/PR1-第七轮-20261229/README.md)为对照。准备阶段在 Mac 核验了[第七轮 74 份](evidence/host/check-第七轮.txt)、[第六轮 60 份](evidence/host/check-第六轮.txt)与[上次 Linux 129 份](evidence/host/check-Linux补测.txt)证据。旧记录只用于对照。

### 机器与隔离

- [Mac 原始检查](evidence/host/00-mac.txt)显示 Apple M3 Ultra、32 核、512 GiB 内存、约 5.95 TB 可用空间，macOS 26.3.1 (a)，Lima 2.2.0。初查没有其他实例。
- [本轮配置](evidence/host/ubuntu.yaml)为独立实例 `xchain-r7-linux-20261229`，16 核、48 GiB 内存、54 GiB 虚拟盘。没有挂载 Mac 目录、转发代理或开放测试端口。[虚拟机启动](evidence/host/03-vm.log)与[工具链清单](evidence/build/environment.txt)保留原始版本信息。
- 准备阶段在 Mac 取得指定仓库、Ubuntu 官方镜像、OpenSSL 和 Node.js，校验下载指纹。在虚拟机内安装[系统依赖](evidence/host/04-apt.log)、[Python 和 Chromium](evidence/host/05-python.log)、[网页依赖](evidence/host/06-js.log)。准备完成后，防火墙只允许回环与本机管理连接所需流量。编译和测试另在只有回环网卡、无外网路由的网络空间执行。未连接公网节点或 `67.21.76.232`，未接矿机，未使用真实资产和密钥。
- [断网过程和源码核对](evidence/host/07-isolation-and-source.log)记录了外网请求被拒、完整 Git 历史包的校验、旧提交的检出和 OpenSSL 离线编译。各版本使用独立源码、构建目录和新建测试数据，未沿用旧链数据。仅在规定的拒绝测试里交入合成样本。另附[测试前检查](evidence/host/09-before-tests.log)和[测试后检查](evidence/host/13-final-net.log)。

### 编译参数的实际影响

虚拟机为 Ubuntu 24.04.5 LTS aarch64，内核 6.8.0-155-generic。使用 GCC 和 G++ 13.3.0、CMake 3.31.10、Ninja 1.11.1、OpenSSL 3.6.5、Python 3.12.3、Node.js v22.23.2、Playwright 1.60.0 和 Chromium 148.0.7778.0。C 和 C++ 的 Release 参数都在 `-O2 -g0` 后加 `-Wno-error=address`。这会保留地址判断警告，只有这类诊断不再被升级为编译错误，影响范围不限于某一行。未改写函数判断、签名或网络规则。未尝试 Clang，未关闭 ARM64 CRC32C 或全部警告。

上次 GCC 报错所涉 `src/leveldb/crc32c/src/crc32c_arm64_check.h` 与该库的 `CMakeLists.txt` 均与官方 BSV v1.2.3 相同。本次用实际参数在编译前检查警告是否仍显示。[最新版本的作用范围](evidence/build/r7/scope.log)、[关键命令](evidence/build/r7/scope-commands.json)、[构建参数](evidence/build/r7/configure.log)、[构建日志](evidence/build/r7/build.log)可分别核对。八版各保留 4 条编译警告，涉及两个未使用的参数、一个未使用的函数以及 `getauxval` 地址判空，均见[编译汇总](evidence/build.json)。**编译办法及其影响需独立专家审查。**

| 版本 | 检出提交 | bitcoind SHA-256 | bitcoin-cli SHA-256 |
| --- | --- | --- | --- |
| [第七轮顶端](evidence/build/r7/programs.sha256) | `f21204d9ad874a394ab69a3426192ab6ace32ad6` | `968c1fc37b8ac337c34b25a8c59791c1c069ecbadd0ddaa7cd0164caa283d71c` | `208d693179fe8655e2f84148fb95ffa6f7bcf3c9df347df2c6592dd210f94593` |
| [第六轮](evidence/build/sixth/programs.sha256) | `21a9d37ce53ff3860c332a8b961c8dbb8f19582c` | `9e04fbf2e8d6f0bbd50968a0e6c0cf97107b40f29b0a01bea1326e944ace610c` | `9c657b7dcac58151ad84bfd23ac370c9123733d801238aee6879221169709c24` |
| [第五轮](evidence/build/fifth/programs.sha256) | `b7127c0c26a95a27e66507fe192cf816dad37983` | `1574573053d5e41721214dc28325df3fe1b309020c22d4cde5ae12cb694ba65e` | `eda89daffe5860e4e5ea0d23331f1e3028f88335a14cce5b922a0ea5fd03c20a` |
| [第三轮](evidence/build/third/programs.sha256) | `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` | `9897eb0bfe7e9dbb6349992b02b3ee44c9abf944bfbc57d9edb3d5895e7ca3c7` | `c5c898385f15d3de079b0be417dd491cbbd485c25de9414f10ab8972b9fff5d5` |
| [v2](evidence/build/v2/programs.sha256) | `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa` | `0425f628bb38ca21197d8375e155829d7bbf630d1c1d4bd37550516a2231fac7` | `8f721c0871c0e1b812aff6504c4bd747140f37ed9fcb3923cd087f2679c40173` |
| [M1 额外对照](evidence/build/m1/programs.sha256) | `91d69a8eded55805dd82f173aeeb2d5f4bc71b68` | `998e362ba550c56bb092dd9085943f62ad68404026609c5e4a260498342ec3df` | `8ccf14dee0cb004695f0c7c7d443967a770a4db28aba90e0500af3918f753824` |
| [M2 额外对照](evidence/build/m2/programs.sha256) | `9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043` | `99c6289910dacd52fb4c3e0be59e0939b5809eacad34e36188bc0adb098f70d8` | `b662f09adffafafd4fb1e829730ba7eb5832b8861005de01b01f1901f301e3dc` |
| [第四轮额外对照](evidence/build/fourth/programs.sha256) | `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f` | `d5098b1ccb65aa6f3a6fa4a64c1b89104888eb4bb975c19c60ec72aa203108f9` | `24568cf001528377c8c1907ded610b48dff7c0ef67702a816431b79ec8301d43` |

| 版本 | 生成的编译命令 | 保留严格检查且地址警告例外的命令 | 两项自检的源码值 |
| --- | --- | --- | --- |
| [第七轮顶端](evidence/build/r7/source-flags.txt) | 440 | 4 | 关、关 |
| [第六轮](evidence/build/sixth/source-flags.txt) | 440 | 4 | 关、关 |
| [第五轮](evidence/build/fifth/source-flags.txt) | 440 | 4 | 关、关 |
| [第三轮](evidence/build/third/source-flags.txt) | 440 | 4 | 关、关 |
| [v2](evidence/build/v2/source-flags.txt) | 440 | 4 | 开、开 |
| [M1 额外对照](evidence/build/m1/source-flags.txt) | 440 | 4 | 开、开 |
| [M2 额外对照](evidence/build/m2/source-flags.txt) | 440 | 4 | 开、开 |
| [第四轮额外对照](evidence/build/fourth/source-flags.txt) | 440 | 4 | 关、关 |

命令总数按 CMake 生成的编译数据库统计，本次只编译两个指定目标及依赖。每版同时使用严格警告检查和例外的 4 条命令均属于 CRC32C，包含 ARM64，例外都在 `-Werror` 后面。16 个程序均有优化、栈保护、`_FORTIFY_SOURCE=3` 和 PIE。可复核[预处理结果](evidence/build/r7/preprocess.txt)、[节点](evidence/build/r7/bitcoind-elf.txt)和[命令行工具](evidence/build/r7/bitcoin-cli-elf.txt)。[测试前](evidence/host/08b-pretest-programs.log)与[测试后](evidence/host/12-final-source.log)再次检查源码及程序指纹。

自检顺序为 `fDefaultConsistencyChecks`、`fTestBlockCandidateValidity`。上表是源码取值，与编译开关 `enable_debug=OFF` 分开。最新版本通过[节点库运行探针](evidence/sim/summary.json)读取两项自检。未直接读取进程内部变量，其余版本未测值标为没有数据。

## 附录 B　如何复核

- [准备与断网命令](evidence/commands/setup.txt)、[编译与检查命令](evidence/commands/build.txt)、[回归与导出命令](evidence/commands/regression.txt)保留环境变量、路径和命令顺序。脚本只编排现有入口。第七轮分网测试的旧侧从 Git 读取第六轮测试代码，配合第五轮构建，分别在各自网络生成测试交易。计数用的临时程序与正式程序分开。
- [逐项执行命令](evidence/logs/commands.tsv)和[退出码](evidence/logs/status.tsv)按输出路径关联。时间使用 UTC。网页阅读版省略空文件，清除终端控制字符和行尾空白，将本机工作路径前缀替换为 `<RUN>`。完整 Linux 输出保存在[原始压缩包](evidence/raw/linux-outputs.tar.gz)里，包含空输出、Ninja 命令、完整编译数据库和浏览器事件，均按[虚拟机内清单](evidence/raw/guest.sha256)导出并在 [Mac 上逐项校验](evidence/host/14-export-check.txt)。不包含程序二进制、节点数据、浏览器用户配置、钱包备份或私钥。
- [跨平台核对结果](evidence/behavior-comparison.json)只比较已取得的行为和边界。程序指纹、随机交易号、耗时不要求跨平台相同。第七轮 Mac 历史证据另有 [Linux 内只读校验](evidence/logs/mac-74.txt)和[统计复核](evidence/logs/mac-verify.txt)，不计入本轮实测。
- [交付范围核对](evidence/host/repository-scope.txt)记录相对检出提交的差异。该快照采集于加入范围记录、最终清单和清理记录之前。只有新报告目录进入提交。虚拟机的独立工作副本内由构建生成的未跟踪 `.gdbinit` 随虚拟机删除。未改源码、构建文件、测试脚本、手册或旧报告。

在解压后的报告目录运行以下命令，先验证全部证据，再在新的临时目录内验证 Linux 原始输出。

```bash
shasum -a 256 -c SHA256SUMS
checkdir="$(mktemp -d)"
tar -xzf evidence/raw/linux-outputs.tar.gz -C "$checkdir"
(cd "$checkdir" && shasum -a 256 -c -) < evidence/raw/guest.sha256
```

## 附录 C　未通过的命令、错误原文及原因

### 三网身份核对只完成了一部分

[独立推导](evidence/derive.json)得到的三条网络标识与第七轮 Mac 记录相符。[源码复核](evidence/host/11-static-check.txt)确认端口和默认目录规则。6 个通信与磁盘识别码彼此不同，与对照登记的官方 4 网、历史 8 网均不重复。封闭网只取得未求解的模板头。

| 网络及默认目录 | 通信 / 磁盘识别码 | 点对点 / RPC 端口 | 创世结果 |
| --- | --- | --- | --- |
| xchain-pq-v4 | `2d99c4ad` / `37fc152b` | 39663 / 39662 | 真实证明没有数据 |
| xchain-pq-fast-v4 | `87b28d6c` / `03906aac` | 39673 / 39672 | `071a2aca…0908` |
| xchain-pq-load-v4 | `f2f93b1d` / `1d235cde` | 39683 / 39682 | `069d1ee3…41bd` |

`xchain.round7.identity` 在生成临时核对程序时链接失败，退出码 1。错误原文节选如下。

```text
undefined reference to `CMutableTransaction::CMutableTransaction()'
```

[错误全文](evidence/stderr/identity.json.stderr)和[符号核查](evidence/host/11-static-check.txt)显示，替换入口对象后，后面的 `libcommon.a` 引用了前面 `libbitcoinconsensus.a` 提供的构造函数。现象符合静态库链接顺序引起的符号解析问题。正式节点及命令行工具均已编出。临时程序未能逐网读回正式库的全部参数，未改链接参数或测试代码。

### 两组扩展握手测试停在历史程序指纹校验

[快测接收端](evidence/stderr/peers7_target-0.jsonl.stderr)和[压测接收端](evidence/stderr/peers7_target-1.jsonl.stderr)都在发送报文前退出，退出码各为 1。

```text
AssertionError: old binary m1
```

脚本第一项要求 Mac 历史 M1 指纹 `361099d0…20f8c`，本次[Linux M1 实编指纹](evidence/build/m1/programs.sha256)为 `998e362b…ec3df`。保留原检查和全部预期指纹。两组各 13 份报文、两个第六轮旧节点目录各 34 项、模拟旧封闭目录及该脚本的其他检查**没有数据**。第 12 项实际检查了四类旧钱包目录，与这里的节点数据目录分开统计。

### 第五轮和第七轮的 Chronicle 临时程序均未链接成功

[第五轮对照](evidence/stderr/chronicle_before.json.stderr)和[第七轮](evidence/stderr/chronicle_after.json.stderr)执行 `xchain.round7.regress eras` 时，临时测试入口均在 Linux 链接阶段退出，退出码各为 1。其中一条原始错误如下。

```text
undefined reference to `arith_uint256::SetCompact(unsigned int, bool*, bool*)'
```

两次均由 `libcommon.a` 中链参数对象引用的整数运算符号未解析引起，原脚本未改。没有取得这两次的规则切换、数字上限、过渡清理、64 组抗量子对照和三条测试网及四条官方网的成熟深度运行输出。单独的[双节点测试](evidence/chronicle/node.json)中，两种普通输出写进块后，尝试花费均因 `pq-key-lock` 失败，链尖未变。

[源码参数](evidence/host/11-maturity.txt)显示默认奖励成熟深度 100，三条测试网为 500。快测网[正式节点记录](evidence/chain/check_pool.jsonl)显示深度 499 时交易池和候选块均拒绝，达到 500 后在第 506 块确认。[钱包确认页](evidence/wallet/wallet.json)也在 499 拦截，500 时允许进入确认页并由测试取消。没有把源码检查当成七网的运行结果。

另有[节点启动提示](evidence/stderr/chain_isolation.jsonl.stderr)记录外连上限从 8 降至 0，发生在禁用外连的隔离用例。对应检查正常退出。

**私链未验收，禁止合并。**
