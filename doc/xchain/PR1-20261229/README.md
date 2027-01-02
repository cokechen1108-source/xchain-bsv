# xChain BSV 极简抗量子版 · PR #1 第三轮验收

**私链未验收，禁止合并**　·　2026-12-29　·　[草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)

本轮七项代码及可在本机完成的检查已完成。**仍缺封闭网真实创世证明和正向启动验证。** 本机可复核起始难度、调难过程及无效证明拒绝结果。现场必须先求出一份真实创世证明，两台机器使用同一份。此次未接入矿机，未做跨机联调，不能据此批准上线、提高正式验签上限或合并。

1 块的目标间隔为 2 分钟，即 120 秒。1 测试币等于 100,000,000 最小单位。测试均用隔离环境及临时身份。共识、资金、密钥、签名、脚本和防堵设计均**需独立专家审查**。

| 项目 | 本轮结果 | 验收边界 |
|---|---|---|
| 1 起链难度 | 节点复算通过，四档各模拟 1,200 块 | 封闭网真实创世哈希和启动没有数据 |
| 2 正式构建 | 优化、加固及开关核验通过 | 仅本机 macOS arm64 |
| 3 验签上限 | 30 个满额块，两节点一致，105,300 笔正常交易入池，超限拒绝 | 8,336 仅限独立回环压测网 |
| 4 断线取回 | 直付、付款凭证、履约、好评、指控均取回原文 | 两笔本地订单，未重复付款 |
| 5 签字日志 | 连签 5,001 笔，完整导入后 5,001 次重复申请均被拒绝 | 合成来源，容量测试未广播 |
| 6 信用索引 | 27 项通过，包含 253 个以上输入和输出 | 大计数用构造字节验证 |
| 7 地址限制 | 网段首地址、广播地址及非法连接均被拒绝 | 未绑定真实局域网网卡 |

## 1　起链难度、网络隔离与调难

按一台 S21 Pro 的计划算力 234 TH/s，期望工作量为 234,000,000,000,000 × 120 = 28,080,000,000,000,000 次哈希。按节点目标值加一的计数方式，对 `(2^256 − 期望工作量) ÷ 期望工作量` 向下取整，再用节点的 `GetCompact` 压缩。结果为 **`0x1a0290ef`**。

- 解码目标为 `0000000000000290ef0000000000000000000000000000000000000000000000`。节点工作量为 28,080,074,225,477,301，折合 120.000317 秒。以比特币难度 1 为基准约为 6,537,801.9953。与最初估算的差异来自紧凑格式取整。
- 封闭网最宽目标为起始目标的 16 倍，给算力下降留出空间，最低难度仍远高于本机快测。前 147 块不会自动降难度。若设备严重不足，应重新定标并换网，不能指望第一块自行降难度。另用 [468 TH/s](evidence/sim/rate468.json) 验证计算器得到 `0x1a014877`，未应用到节点。
- 前 147 块固定按创世难度。新链早期缺少旧紧急调难逻辑所需的祖先，因此在启动入口直接返回创世值。第 148 块起沿用 BSV 原版 144 块滚动计算，未改工作量、时间窗钳制或中位端点算法。原始双 SHA-256 挖矿保留。

### 新网络标识与创世块

| 网络名 | 网络魔数 | 磁盘魔数 | 起始 nBits | 签名域标签 |
|---|---|---|---|---|
| `xchain-pq-v3` | `d7513ae6` | `b76d19f1` | `0x1a0290ef` | `xchain-pq-v3/v1` |
| `xchain-pq-fast-v3` | `91b44d63` | `4bfb8c37` | `0x201fffff` | `xchain-pq-fast-v3/v1` |
| `xchain-pq-load-v3` | `835cb1f3` | `8fc30274` | `0x201fffff` | `xchain-pq-load-v3/v1` |

每个交易签名域还包含终止零字节和本网络创世哈希的 32 字节小端值。三网的数据目录、创世内容和签名上下文分开。

| 网络 | 创世块哈希 |
|---|---|
| 封闭调难网 | **没有数据**。需现场求出真实工作量后补录 |
| 快测 A | `12c005dcf35279c1142671e6d71ea8401604b4891f470848478647ed33d47f58` |
| 压测 B | `1845a3b9de88546f9de0b5a4c91d906cba9782be2eaf68f81e34c37dbc9f828f` |

封闭网采用外部求解、节点重建校验的方式。创世奖励为零。启动须提供 `-pqgenesis`，共 96 个小写十六进制字符，含时间、随机数、额外随机数和哈希。缺失、伪造以及哈希匹配但工作量不足均在打开数据之前拒绝。[原始序列](evidence/sim/series.txt)的 flags 行末只用于比对未求解模板，不能用来启动或填报创世哈希。当前方案依靠负责人离线统一分发和锁定证明。若两组人员分别求解，会产生不同链，现场前须由专家确认固定创世身份的做法。[创世准备与核验](../../../xchain/round3/GENESIS.md)

[节点拒绝与网络隔离记录](evidence/chain/peers-v3.jsonl)显示，来自 v2 调难网、v2 快测网和 v3 压测 B 的真实握手包都被 v3 快测 A 断开。未测试已求解封闭网的握手。

### 节点函数离线模拟

| 算力倍数 | 前 147 块平均秒数 | 稳定起始高度 | 从第 147 块后计入的块数 | 对应模拟秒数 | 最后 144 块平均秒数 | 全程最大间隔秒数 | 触及未来上限 / 停滞 |
|---|---:|---:|---:|---:|---:|---:|---|
| 0.5 倍 | 240 | 148 | 1 | 120.000 | 120 | 240 | 否 / 否 |
| 1 倍 | 120 | 148 | 1 | 120.000 | 120 | 120 | 否 / 否 |
| 2 倍 | 60 | 148 | 1 | 120.001 | 120 | 121 | 否 / 否 |
| 10 倍 | 12 | 292 | 145 | 7,092.488 | 120 | 121 | 否 / 否 |

每档用期望工作量除以当档算力推进时钟。稳定指从该高度到第 1,200 块的每个间隔都在 96 至 144 秒内，尾段至少 144 块。调用正式构建同一套节点库中的 `GetNextWorkRequired`，再由轻客户端独立逐块复算，4,800 次一致。四档均检查时间中位数、目标范围、时钟上限及连续进度。合成时钟没有人为偏差，区块时间最多领先 0 秒。未模拟随机到达、两机时差、断电或重连。不能推断真机不会停块。[汇总](evidence/sim/summary.json) · [逐块复核](evidence/sim/compare.json)

[奖励回归](evidence/sim/rewards.json)覆盖原版 7,140,000 个高度及三个新网络各 35,700,000 个高度。频率系数 5，减半周期 1,050,000 块。名义总量同为 2,099,999,997,690,000 最小单位，从高度 1 起的可发行上界同为 2,099,994,997,690,000 最小单位，差额为 0。此项为补贴函数计算。

## 2　正式构建与交易池

本机 Apple M1 Max，10 个逻辑核心，32 GiB 内存，macOS 26.5 arm64。Apple Clang 21.0.0、CMake 3.31.10、OpenSSL 3.6.5。使用 Release、`-O2 -g0`、`USE_HARDENING=ON`。实际编译命令有 `-fstack-protector-all`、`-fwrapv`、`_FORTIFY_SOURCE=2` 和上游的 `-UNDEBUG`。苹果平台使用原生链接选项，检查可执行文件含 PIE 与栈保护符号。其他平台继续原链接设置，未在本轮构建。[构建及工具链证据](evidence/build.json)

- `bitcoind` SHA-256 为 `f5ca3975522afb08f160010dfb7963f79efa437578e67722abc14baaaaad5847`。
- `bitcoin-cli` SHA-256 为 `c2debe14724552c4ed441bf7c21422e262999c7cf59a0d9ca48a2bcdfe264913`。
- `fDefaultConsistencyChecks` 和 `fTestBlockCandidateValidity` 皆为假。保留 `fRequireStandard=false`，避免传统脚本模板过滤掉原生抗量子输出。交易池仍按本链白名单检查。快测 A 接受 37 字节单签、74 字节双签和零金额备注，随后两笔花费确认。传统、逆序、重复公钥、截断、非零备注、未知零额输出六例拒绝。[交易池证据](evidence/chain/peers-v3.jsonl) · [费率策略](evidence/chain/policy.jsonl)
- [上一轮报告](../PR1-20261228/README.md)的 `-O0` 数据原样保留。其单签和双签纯验签中位数为 76.7085 和 153.687 微秒。本轮统计整块处理，不能直接计算纯验签提速倍数。

## 3　每块 1,024 与 8,336 次验签对比

**仅为本机正式构建实测。** 封闭调难网和 A 组每块 1,024 次。B 组同时指定 `-pqfast=1 -pqbench8336=1`，只在回环运行。单笔上限都是 128 次。封闭模式或带 `-pqlan` 启动 B 均拒绝。单笔 128 通过、129 拒绝。A 和 B 分别拒绝 1,025 和 8,337 次的超限块。[启动负例](evidence/chain/isolation.jsonl) · [单笔边界](evidence/chain/accept.jsonl) · [模板边界](evidence/chain/budget.jsonl)

各行 5 块，均由节点实际收池、组模板并在另一节点确认，高度 123 至 137。交易数不含奖励交易，字节数为完整区块，各行 5 块大小一致。混合按单签、双签、附信用信封单签各占三分之一，A 各 256 笔，B 各 2,084 笔。每组按单签、双签、混合顺序连续运行，进程内存包含此前累计占用。

| 组别及组合 | 交易/块 | 字节/块 | 发块端整块 ms | 接收端整块 ms | 同步 ms | 入池拒绝/提交 | 笔/秒折算 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A 1,024 单签 | 1,024 | 3,931,351 | 22.81 / 29.16 | 25.80 / 29.36 | 133.20 / 233.28 | 0 / 5,120 | 8.53 |
| A 1,024 双签 | 512 | 3,880,664 | 22.82 / 27.73 | 22.87 / 25.03 | 144.32 / 231.70 | 0 / 2,560 | 4.27 |
| A 1,024 混合 | 768 | 5,873,368 | 27.91 / 40.66 | 27.04 / 31.56 | 162.71 / 273.72 | 0 / 3,840 | 6.40 |
| B 8,336 单签 | 8,336 | 32,002,119 | 150.79 / 180.85 | 146.70 / 161.19 | 725.57 / 786.23 | 0 / 41,680 | 69.47 |
| B 8,336 双签 | 4,168 | 31,589,488 | 150.87 / 171.56 | 150.18 / 188.28 | 730.93 / 830.93 | 0 / 20,840 | 34.73 |
| B 8,336 混合 | 6,252 | 47,811,344 | 161.59 / 190.32 | 185.06 / 195.15 | 855.32 / 911.52 | 0 / 31,260 | 52.10 |

| 组别及组合 | 发块端交易验证 ms | 接收端交易验证 ms | 提交至两端一致 ms | CPU 峰值 % 发/收 | RSS 峰值 MiB 发/收 | 采样次数 |
|---|---:|---:|---:|---:|---:|---:|
| A 1,024 单签 | 16.64 / 21.70 | 18.61 / 22.66 | 252.67 / 346.02 | 72.2 / 74.9 | 238.11 / 177.91 | 25 |
| A 1,024 双签 | 17.91 / 21.47 | 17.30 / 19.43 | 268.31 / 351.16 | 69.2 / 72.9 | 266.33 / 197.72 | 23 |
| A 1,024 混合 | 21.74 / 31.39 | 20.35 / 23.54 | 350.27 / 476.47 | 73.4 / 78.2 | 302.45 / 206.28 | 32 |
| B 8,336 单签 | 132.19 / 159.50 | 124.46 / 137.83 | 1659.22 / 1765.40 | 236.2 / 268.4 | 838.25 / 382.22 | 194 |
| B 8,336 双签 | 136.89 / 147.44 | 132.84 / 172.39 | 1656.45 / 1799.48 | 210.1 / 297.5 | 939.84 / 461.38 | 183 |
| B 8,336 混合 | 141.04 / 169.60 | 161.92 / 168.75 | 2159.48 / 2315.19 | 229.0 / 227.9 | 1266.28 / 335.14 | 239 |

- 每格毫秒数依次为中位数和 P95。P95 取向上取整的顺位，每行只有 5 块，即这 5 块的最大值。整块取节点 `Connect total`，交易验证取 `Validate N transactions`，都不是单个签名调用时间。
- 同步从发块端 `submitblock` 返回到观察到对端链尖相同，含本端核对和 5 毫秒轮询。对端可能已经开始处理。另列从发起提交开始的总耗时。回环时延不能代表物理网络传播。
- 资源为入池开始至两端确认期间两个节点的 `ps` 进程采样峰值，约每 120 毫秒采样一次，共 696 组。多核 CPU 可超过 100%，短峰可能漏采。正常入池拒绝率均为 0%，故意超限的区块另测。
- 笔/秒等于每块非奖励交易数除以 120。B 全单签折算约 69.47 笔/秒，混合约 52.10 笔/秒。没有据此调整正式网默认值。未计独立索引回放，也未测实际持续吞吐。

[A 逐块记录](evidence/bench/xchain-pq-fast-v3.jsonl) · [B 逐块记录](evidence/bench/xchain-pq-load-v3.jsonl) · [采样](evidence/bench/samples.jsonl) · [统计](evidence/bench/summary.json)

## 4　断线后统一取回已签原文

[浏览器事件](evidence/r8/browser.json)里有两笔本机隔离订单。付款、付款凭证、履约、好评、指控各模拟一次签完未送出。刷新或重开后页面统一显示「取回已签原文并提交」。钱包核对原来源、用途、账户和当前链状态，用户再次确认后才返回原文。每次恢复前后字节及交易号相同，每步只有一次签署和一次提交。两单共 2 次付款请求、24 次钱包确认、15 笔交易、13 条记录，两端一致。回退 3 块、接入 4 块后两端停止操作，重复付款为 0。

- 5 个步骤各验证 5 种篡改，25 次均无确认弹窗、无提交。[恢复逻辑](evidence/r8/recovery.json)另有 3 个正例和 19 个拒绝例，涵盖改收款人、费率、金额、交易原文和评价内容。[文件传输](evidence/r8/transfer.json)通过 10 项反例、6 项本地存储拒绝检查。
- 37,748,873 字节合成文件上架准备 25,190 毫秒，等待弹窗 32 毫秒。付款前验包 3,848 毫秒，付款准备 135 毫秒，弹窗 50 毫秒。断线取回准备 491 毫秒，弹窗 26 毫秒。损坏包触发 0 次付款。下载与原件 SHA-256 均为 `1e7afef22b22ac1da5934c44efc9e4c19f1ce944c3409cfee9aa6941dd67934e`。
- 数据仍在线下。平台不代签、不仲裁、不托管。收款不发货、共同签署一方拒签导致长期锁款及刷评风险仍然存在。

## 5　钱包容量与备份恢复

种子保存一份，每次签署新增一条独立加密记录，并更新认证记录数及末条摘要。完整备份带有序记录。仅恢复种子无法重建缺失的历史，过期的完整备份也不能反映后来签过的交易。请保留最新完整备份。跨设备并发签署、旧备份整体回放和密钥保存仍需独立专家审查。

| Chrome for Testing 148.0.7778.96，独立两轮 | 连签笔数 | 签署毫秒 | 恢复毫秒 | 恢复后逐笔核实 / 拦截重复 |
|---|---:|---:|---:|---:|
| [扩展本地存储签署，导出到独立内存恢复](evidence/wallet/capacity.json) | 5,001 | 15,994 | 1,210 | 5,001 / 5,001 |
| [独立记录经钱包文件控件导入扩展](evidence/wallet/full-import.json) | 5,001 | 7,411 | 5,054 | 5,001 / 5,001 |

两轮使用 ML-DSA-44 和合成来源，广播为 0。扩展本地占用 113,392,234 字节，备份 113,158,258 字节，最大单条 22,624 字节。仍有单条长度、条数和 384 MiB 导入上限，不能无限写入。现行完整备份为第 3 版。v2 旧网原件须独立保留，不跨网导入。

[模拟扩展](evidence/wallet/worker.json)记录 91 次拒绝，含 5 种备份损坏，存储失败不给出签名。[真实浏览器钱包](evidence/wallet/wallet.json)覆盖 5 个配置、17 个事件及高度 107 至 112 的链上确认。调试中出现扩展禁止动态求值以及对象属性顺序变化导致的断言失败。改用页面选择器，逐字段核对头部并逐条比较有序密文，复测通过。完整导入记录中属性顺序相同仍为假，字段内容和密文顺序一致。

## 6　信用索引读取变长计数

输入数、输出数和脚本长度统一按标准 CompactSize 解析，拒绝非最短编码、截断及多余字节。[27 项测试](evidence/tests/compactsize.txt)通过。构造交易覆盖 252、253、254、300 个输入及输出、四字节计数和脚本长度边界。大计数样本只用于解析，未上链，单笔验签上限不变。

## 7　局域网首地址和广播地址

节点只接受指定的有效接口和 /24 至 /30 的窄网段。绑定网段首地址或广播地址，及主动连接这些保留地址时均给出中文错误。实测 /24 和 /30 两端拒绝，数据目录未写入。[节点拒绝记录](evidence/chain/isolation.jsonl)与[矿池接口检查](evidence/chain/peers-v3.jsonl)均通过。正常私网地址只验证了解析。快测矿池限制在回环。

本机软件出块另做了[三节点回归](evidence/chain/check_pool.jsonl)。高度 5 奖励等待 100 个确认后花费，高度 106 确认，重组及重启后到高度 107。此项不计入矿机验收。

## 现场准备与没有数据的项目

[创世手册](../../../xchain/round3/GENESIS.md)与[两台物理机和矿机联调手册](../../../xchain/round3/field/README.md)给出安装、离线对时、独立目录、临时创世端口 3332、正式 Stratum 端口 3333、首块确认、停机、采集及核账命令。现场使用绑定实际创世哈希的 Python 钱包。演示浏览器扩展和 JS SDK 固定在快测 A。采集脚本记录实际块间隔、难度、两机观测时间、可见分支、份额和进程资源。成熟奖励由现场人员核对后明确签字，脚本不会自动代签。

| 仍须补验 | 本轮结论 | 现场判定 |
|---|---|---|
| 封闭网创世哈希、有效证明正向启动和第 1 块 | 没有数据 | 两机验证同一证明，创世与起始目标一致 |
| 物理跨机同步和传播 | 没有数据 | 两台物理机最终链尖一致，提供校时误差与传播样本 |
| S21 Pro 固件兼容、实际算力、有效及过期份额 | 没有数据 | 核对矿池原始记录及断档 |
| 至少 24 小时自然出块 | 没有数据 | 约 720 块，首末主链块覆盖至少 24 小时，平均 96 至 144 秒 |
| 孤块数、孤块率和两端 CPU、内存曲线 | 没有数据 | 如实报告观察范围、缺样和实际孤块率，无预设合格线 |
| 真实设备产出的奖励成熟及转账 | 没有数据 | 满 100 块成熟要求后用抗量子签名支出，两机核对确认交易及收款地址 |
| 独立专家签字 | 没有数据 | 复核下列项目，未签字前保持草稿 |

只有[创世离线 10 项](evidence/tests/genesis-offline.txt)和[现场工具 8 项](evidence/tests/field-offline.txt)的本机测试结果。使用内存协议、模拟 RPC、虚构网络值和本机回环，未启动现场服务。轮询到的主链时间有采样误差，先为侧链后转正的块不冒充传播样本。孤块统计仅覆盖观测到的有效分支。

独立专家重点复核以下内容。

1. 创世证明的单一来源、网络魔数与签名域隔离、启动前 147 块和第 148 块交界、最低难度及奖励取整。
2. ML-DSA-44 的签名原文、单签与双方共同签署脚本、交易池规则、按字节收费及单笔和整块验签预算。比较两档上限的资源消耗和拒绝服务风险。
3. 备份完整性和旧状态恢复、密钥生命周期、断线取回授权、付款前文件核对、链重组及重复付款防护。
4. 封闭环境隔离、明文矿机协议、矿池模板与奖励地址、份额去重、时间采集与停机流程。

## 附表 A　源码范围与红线

本轮起点 `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa`，目标分支 `dev/minimal-pq-bsv`。对照官方 BSV v1.2.3 的 `review/bsv-v1.2.3`，提交 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a`。[本轮 src 清单](evidence/round3-src.tsv)修改 11 个文件，新增 0 个。[相对官方的累计清单](evidence/upstream-src.tsv)共 18 个文件，含之前已有的两份 PQ 签名源码。

| 项目 | 本轮修改的 src 路径 | 相关实现与复验入口 |
|---|---|---|
| 1 网络、起链、签名域 | `chainparams.cpp`、`chainparamsbase.cpp`、`chainparamsbase.h`、`pow.cpp`、`util.cpp`、`script/pq_signature.cpp` | [难度计算与模拟](../../../xchain/round3/difficulty.cpp)、[创世工具](../../../xchain/round3/genesis.py)、`xchain/m2/pq_network.py`、`m2/mining/light.py`、`m2/sdk/`、`pr1/subsidy/` |
| 2 构建与开关 | `CMakeLists.txt`、`chainparams.cpp` | [隔离及交易池检查](../../../xchain/round3/isolation.py) |
| 3 单笔与整块上限 | `bitcoind.cpp`、`script/pq_signature.h`、`mining/journaling_block_assembler.cpp`、`validation.cpp` | [压测](../../../xchain/round3/bench.py)、[统计](../../../xchain/round3/summarize.py)、`xchain/m1/accept.py` |
| 4 断线取回 | 无 | [页面核对](../../../xchain/m4/r8/src/recovery.js)、`m4/r8/src/app.js`、`vault.js`、`index.html`、`browser_qa.py`、`pr1/wallet/signer.mjs`、`reorg.mjs` |
| 5 钱包容量 | 无 | [签字日志](../../../xchain/pr1/wallet/journal.mjs)、[分条存储](../../../xchain/pr1/wallet/storage.mjs)、`m2/wallet/`、`m4/wallet/`、`round3/wallet/` |
| 6 信用索引 | 无 | [解析](../../../xchain/m3/chain.py)、[边界样本](../../../xchain/m3/tests/test_compactsize.py) |
| 7 地址 | `bitcoind.cpp` | `xchain/m1/isolation.py`、`m2/mining/stratum.py`、[采集与核账](../../../xchain/round3/field/README.md) |

核对官方差异和本轮变化，未增加自定义时间锁、哈希锁、交易自省、P2SH32、到期高度、业务分账、强制退款、交易限额、三钥找回、仲裁钥匙或旧 16 项模板。保留上游已有字段及行为。原生签名中的公钥摘要校验不提供业务哈希锁。高度 127、128、129 模板上限均为 128,000,000 字节，无 128 高度自动扩块，无每 8 块自定义调难。按字节计费、共识不设最低费的做法未改。未修改 RC2、v6.2、旧归档或旧报告。

## 附表 B　本机复验

在仓库根目录用 Bash 执行，使用可信的离线依赖。`DEPS` 为本机依赖前缀，`BUILD` 和 `LAB` 为新的独立绝对目录。`OLD_DAEMON` 仅指上一轮已验证的 v2 节点文件。不要使用真实数据目录。下列命令不执行任何现场任务。仅复核随附数据可直接运行末尾的两条校验命令。

### 第 2 项构建，供 1 至 7 项使用

```bash
set -eu
umask 077
export W="$PWD" XCHAIN_DEPS="$DEPS"
export PATH="$DEPS/bin:$PATH"
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
mkdir -m 700 "$LAB" "$BUILD"
export DAEMON="$BUILD/src/bitcoind" TMPDIR="$LAB"
cmake -S "$W" -B "$BUILD" -G Ninja "-DCMAKE_PREFIX_PATH=$DEPS" "-DOPENSSL_ROOT_DIR=$DEPS" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O2 -g0' -DCMAKE_C_FLAGS_RELEASE='-O2 -g0' \
  -DBUILD_BITCOIN_ZMQ=OFF -DENABLE_TCMALLOC=OFF -DBUILD_BITCOIN_BENCH=OFF -DUSE_HARDENING=ON \
  -DHAVE_ARM64_CRC32C=OFF -DBUILD_BITCOIN_WALLET=OFF \
  "-DEVENT_LIBRARY:STRING=$DEPS/lib/libevent_core.dylib;$DEPS/lib/libevent_extra.dylib" \
  "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$W/doc/xchain/M2/evidence/core/compat/apple-clang.cmake"
ninja -C "$BUILD" -j7 bitcoind bitcoin-cli
shasum -a 256 "$DAEMON" "$BUILD/src/bitcoin-cli"
otool -hv "$DAEMON"
nm -u "$DAEMON" | grep stack_chk
```

### 第 1、2、7 项与原有节点回归

```bash
python3 -B xchain/round3/difficulty.py --build "$BUILD" --th 234 --out "$LAB/daa"
python3 -B xchain/round3/difficulty.py --build "$BUILD" --th 468 --out "$LAB/rate468"
python3 -B -m xchain.round3.check_series "$LAB/daa"
python3 -B xchain/pr1/subsidy/check.py --build "$BUILD" --scratch "$LAB"
python3 -B -m xchain.round3.isolation --daemon "$DAEMON" --v2 "$OLD_DAEMON"
for test in xchain/m1/{isolation,accept,authorization,policy,budget}.py xchain/m2/mining/check_pool.py; do
  python3 -B "$test" --daemon "$DAEMON" --scratch "$LAB"
done
```

`--th` 输入合计 TH/s。除 234 的四档模拟外，其他算力只计算目标值。硬件方案变更须重新核定参数并再次换网。原 v2 全链实测应查阅旧提交及其报告，当前分支不能用快测结果替代。另附[交易授权原始记录](evidence/chain/authorization.jsonl)。

### 第 3 项两组压测

```bash
mkdir -m 700 "$LAB/pair"
python3 -B xchain/round3/sample.py "$LAB/pair" &
sampler=$!
trap 'touch "$LAB/pair/stop"' EXIT
for flag in 0 1; do
  XCHAIN_BENCH8336="$flag" python3 -B -m xchain.round3.bench --daemon "$DAEMON" --lab "$LAB/pair" --blocks 5
done
touch "$LAB/pair/stop"
wait "$sampler"
trap - EXIT
python3 -B -m xchain.round3.summarize --lab "$LAB/pair" --out "$LAB/summary"
```

### 第 4、5 项

按 [R8 构建与浏览器回归命令](../../../xchain/m4/README.md)准备 `LAB/web`、`LAB/extension`、测试包和 `CHROME`。按[容量与钱包复验命令](../../../xchain/round3/wallet/README.md)准备 `NODE_MODULES`、`SCRATCH` 和两个独立钱包扩展。使用不同临时目录，按顺序运行。以下列出各自构建后的关键入口。

```bash
node "$LAB/test_recovery.mjs"
node "$LAB/test_transfer.mjs"
node "$LAB/test_worker.mjs" "$LAB/extension"
python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" \
  --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/evidence"
python3 -B xchain/round3/wallet/capacity.py --chrome "$CHROME" --scratch "$SCRATCH"
python3 -B xchain/round3/wallet/capacity.py --restore-form --chrome "$CHROME" --scratch "$SCRATCH"
```

### 第 6 项与联调材料自检

```bash
python3 -B -m unittest -v xchain.m3.tests.test_index xchain.m3.tests.test_credit \
  xchain.m3.tests.test_envelope xchain.m3.tests.test_incremental xchain.m3.tests.test_compactsize
python3 -B -m unittest -v xchain.round3.test_genesis
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v xchain.round3.field.test_field
```

上面最后一行的虚构标识只在测试进程有效，不是创世证明。正式联调用手册中的实物流程。公开材料仅含测试摘要、哈希、逐块结果及采样，不含钱包、种子、签名备份或本机认证文件。

### 只读核验证据

```bash
(cd doc/xchain/PR1-20261229 && shasum -a 256 -c SHA256SUMS)
python3 -B -m xchain.round3.verify
```
