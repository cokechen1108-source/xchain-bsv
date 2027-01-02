# xChain 草稿 PR #1 第七轮三网换标识与本机验收

2026-12-29 北京时间 · **私链未验收，禁止合并**

第六轮调整了脚本升级时间和挖矿奖励等待时间，但两代程序仍共用网络身份。本轮把三个网络统一换到 v4。**快测、压测可以分别与同版、同网节点互连。24 份旧版握手和 2 份新版跨网握手均被拒绝。** 封闭网没有真实创世证明，只能验证离线模板、启动拒绝和模拟目录隔离，不能宣布三网现场验收通过。

本机重跑第六轮 9 组专项和 13 项 Mac 回归。按先入池再出块的方式测量，两个档位的整块连接时间中位数均下降。现场重算事项已经列出，均未执行。Linux 回归待补，没有数据。

**现场最容易出错的地方是地址。** 同类网络的 v3 地址仍可被 v4 工具识别，但旧网交易签字和备份不能拿到新网用。旧资料原地封存。新链须使用新目录、新钱包、重新核对的收款地址和创世指纹。不要凭地址开头判断版本。

四项统一对应[代码提交 6249d3a129601121bb16153b4da0d475ec26291a](https://github.com/cokechen1108-source/xchain-bsv/commit/6249d3a129601121bb16153b4da0d475ec26291a)。下列各项链接指向原始证据，复验命令见附录。1 块按目标 2 分钟，即 120 秒计算。1 测试币等于 100,000,000 最小单位。**创世身份、资金、钥匙、签名域、脚本、防堵及性能需独立专家审查。**

## 1. 三个网络整套更换身份

按默认方案更换网络名、通信和磁盘识别值、创世内容、签名所用的网络身份及默认数据子目录。同步两种开发包、扩展、现场钱包、矿池、对时和双人核对工具、测试及现行手册。端口均保持不变。不同版本不能共用数据目录，也不能把已签原文转成新版继续发。

新取的 6 个四字节值互不相同，与官方 4 个网络以及此前 8 个实验或旧版网络均不重复。在旧 16 项实验分支中额外查到了两套值，已纳入比对。快测、压测分别用正式节点和独立脚本计算创世哈希，结果一致且都与旧版不同。封闭网用相同文案离线核对完整的 80 字节未求解区块头，节点、准备工具和独立脚本一致，未求解也未降低正式难度。

[正式构建参数与独立计算](evidence/identity.json) · [节点源码改动](evidence/round7-src.tsv) · [逐文件改前与改后](evidence/changes.json) · [保留旧值的逐行理由](evidence/legacy-audit.json)

### 地址开头是否一起更换

**保留第六轮的六个地址开头。** 它们区分网络用途和单签、共签。地址由公钥对应的收款信息生成，锁定脚本没有变化。隔离旧程序和旧签名依靠通信识别值、创世与签名域。改地址查表使用的网络名即可，不改变地址格式及用户资金锁。

实测旧快测地址能通过新快测付款计划检查，旧封闭地址在模拟环境也能通过同类检查。旧网签名未通过验证，旧备份也不能在新钱包启用。**这意味着粘贴同类旧地址时，不会自动提示版本不对。** 付款前应由双方核对新链名称、同一创世指纹及收款人对新地址的控制。仍拒绝三类网络之间的错用和更早期的通用地址新付款。若需要界面自动识别旧版同类地址，须单独设计，不能当成当前能力。

[跨网地址测试](evidence/sdk6/networks.json) · [旧网地址、签名和扩展备份](evidence/legacy7/domains.json) · [现场钱包](evidence/legacy7/field.json)

## 2. 到现场必须重新计算和核对的清单

本轮按默认方向只列清单。旧版证明、旧核对结果和旧目录不能直接沿用。下列动作都没有在现场执行。

| 顺序 | 现场动作和验收条件 | 状态 |
|---|---|---|
| 1 | 两人核对最终代码及正式构建指纹。节点、矿池、两种钱包、开发包和现场工具全部使用相同 v4 版本。各用独立全新目录 | 现场执行，本轮没有数据 |
| 2 | 核对并原地封存旧目录、备份、签字日志和已签交易原件，不导入、不改写、不重新广播。记录新旧资料归属 | 现场执行，本轮没有数据 |
| 3 | 两机使用新版对时认证，重新生成一次性认证材料。时差绝对值加误差界不超过 2 秒，保留双方读数和复核记录 | 现场执行，本轮没有数据 |
| 4 | 使用新版封闭网文案和原定难度，由一台指定矿机只求解一份唯一创世证明。另一台机器接收同一份原件并独立复核 | 现场执行，本轮没有数据 |
| 5 | 预检创世时间和工作量。两人分别核对新创世指纹及证明文件指纹，手录预期值到 `expected.txt`。两节点使用同一 `-pqexpected`，禁止脚本自动回填 | 现场执行，本轮没有数据 |
| 6 | 交接证明、身份记录前自然等待 4 秒。两端重新导出未过期记录，核对新身份前缀下的两人最终指纹并签字 | 现场执行，本轮没有数据 |
| 7 | 用新钱包重新核对收款和奖励地址，导出完整备份并保留独立签字序号。核对矿池所连网络及创世身份 | 现场执行，本轮没有数据 |
| 8 | 核实两机同链、同创世、区块同步与传播。创世满 24 小时仍无首块就停止。已有首块按既定重启规则处理 | 现场执行，本轮没有数据 |
| 9 | 记录真机兼容、24 小时自然出块、孤块率、起止时差及奖励满 500 块后的花费结果，并交独立专家复审 | 现场执行，本轮没有数据 |

[创世准备手册](../../../xchain/round3/GENESIS.md) · [双机现场手册](../../../xchain/round3/field/README.md) · [对时步骤](../../../xchain/round5/CLOCK.md)

## 3. 先入池，再由节点选交易出块

第六轮发现，直接提交一整块彼此独立的交易时，单次验证有变慢的情况。日常出块前，节点可能已经验过这些交易。为了分清两种情况，本轮按默认方案新增独立测量，**不改第六轮测量脚本，也没有为提速改节点**。

每个档位、每个版本各测 5 次。两版使用各自的创世和签名，同样的交易版本、输入输出结构、金额与手续费。逐笔送入交易池，核对完整交易号集合，再核对节点实际选入模板的原文，提交区块并确认两个节点一致。共 20 块，93,600 笔独立交易，均按预期入池、被选入并确认。

**单位均为毫秒。** 只读出块节点日志中连接整个区块的计时，包括等待验证完成。逐笔送入、组装、提交请求和对端传播的时间均不计入。第 95 百分位按最近秩取值，5 个样本时恰为最大值。

| 每块验签数 | 版本 | 5 次原始值 | 中位数 | 第 95 百分位 |
|---|---|---|---:|---:|
| 1,024 | [第五轮](evidence/pool7/0-fifth.jsonl) | 29.23、26.78、23.62、24.16、23.48 | 24.16 | 29.23 |
| 1,024 | [第七轮](evidence/pool7/0-v4.jsonl) | 12.52、13.18、12.59、16.73、12.94 | 12.94 | 16.73 |
| 8,336 | [第五轮](evidence/pool7/1-fifth.jsonl) | 155.11、134.49、142.44、158.73、145.44 | 145.44 | 158.73 |
| 8,336 | [第七轮](evidence/pool7/1-v4.jsonl) | 60.62、67.83、70.18、53.92、59.16 | 60.62 | 70.18 |

### 直接提交整块的另一路对照

下表每格仅一次。前两列为第六轮保留的历史测量，后两列是本轮重新构造的独立交易块。与先入池的 5 次中位数分开看。

| 验签数 | 第六轮测第五轮 | 第六轮测第六轮 | 本轮重测第五轮 | 本轮测 v4 |
|---|---:|---:|---:|---:|
| 1,024 | [21.31](../PR1-第六轮-20261229/evidence/verify6/fast.jsonl) | 25.38 | [32.75](evidence/verify6/0-before.jsonl) | [27.86](evidence/verify6/0-after.jsonl) |
| 8,336 | [131.47](../PR1-第六轮-20261229/evidence/verify6/load.jsonl) | 214.89 | [144.79](evidence/verify6/1-before.jsonl) | [170.85](evidence/verify6/1-after.jsonl) |

本机先入池的两个档位都更快。直接提交 8,336 笔独立交易的单次结果仍慢于第五轮。两组结果可以同时成立。第五轮与本轮还隔着第六轮并行和缓存等改动，无法只凭这些数字把差异归因于换标识，也不能推算真实吞吐量或宣布所有场景都已提速。

[统计复算结果](evidence/pool7/summary.json) · [测量方法、环境变量和命令](../../../xchain/round7/pool.md)

## 4. 新旧程序隔离与 Mac 正式构建回归

### 4.1 用旧程序的真实握手报文做隔离测试

采用真实旧构建发出的原始握手报文。每份报文使用全新的接收节点，先查没有既有禁令，再检查断开、零回复、对端数量和拒绝记录。每个目标各测 13 份，均拒绝。

| 报文来源 | v4 快测接收端 | v4 压测接收端 |
|---|---|---|
| M1、M2 | 各拒绝 1 份 | 各拒绝 1 份 |
| v2 封闭、快测 | 各拒绝 1 份 | 各拒绝 1 份 |
| 第三、四、五、六轮的快测和压测 | 每轮 2 份，共 8 份拒绝 | 每轮 2 份，共 8 份拒绝 |
| v4 另一条测试网 | 拒压测 1 份 | 拒快测 1 份 |
| v4 同网同创世 | 正常互连 | 正常互连 |

第三轮旧程序没有创世指纹，之后的旧程序已附带指纹，两类旧报文都被隔开。第四、五轮留存的程序文件指纹相同，因此上表统计的是报文份数。v2 封闭程序当时无需真实证明，可以采到报文。第三至六轮及 v4 的封闭正式程序各实测一次缺证明拒启，无法获得真实封闭网正向握手。**第六轮封闭程序与 v4 的真实握手，以及涉及 v4 封闭网的同网和跨网连接均没有数据。**

第六轮快测、压测节点正常停机后，将本轮专门生成的两个旧目录交给 v4。两次均拒绝，各 34 项相对路径、属性与内容的汇总指纹未变。封闭网用 2 项模拟旧目录验证，拒绝后未变。没有使用原有链目录。

旧版开发包对真实快测节点上深度 500 的合成奖励来源签字。新节点在交易池和第 505 块候选都拒绝，来源仍未花费。旧网页签名、业务记录签名和旧共签份额均被拒。扩展模拟测试允许暂存旧备份，但打开签字日志时拒绝，暂存已清除，未安装。现场旧完整备份在旧版可恢复，在新版拒绝且未创建钱包。另用同一 v4 网络、历史交易格式验证了两笔版本 2 和一笔版本 1 的原文取回与确认。不曾把已经签好的旧网交易改成新网交易。

[快测目标全部记录](evidence/peers7/target-0.jsonl) · [压测目标全部记录](evidence/peers7/target-1.jsonl) · [各版本程序和命令](../../../xchain/round7/peers.md) · [新旧签名与钱包复验方法](../../../xchain/round7/legacy.md) · [历史交易格式结果](evidence/legacy7/versions.json)

### 4.2 第六轮九组专项对照

| 专项 | v4 复测结果 | 证据 |
|---|---|---|
| 1 原有脚本升级 | 三网从第 1 块启用。普通脚本、数字上限、过渡和清理检查符合原预期。64 组抗量子判断与历史结果一致。普通脚本直接入块后仍不能花费 | [旧版](evidence/chronicle/before.json) · [新版](evidence/chronicle/after.json) · [双节点](evidence/chronicle/node.json) |
| 2 交易版本 | 自有 6 笔新交易均为版本 1，双节点确认。带原签名的同网历史格式逐字节取回，改费用、版本或原文被拒 | [新交易](evidence/chain/sdk_node.jsonl) · [历史格式](evidence/legacy7/versions.json) · [互验](evidence/sdk6/interop.json) |
| 3 并行验签和缓存 | 两档单笔从入池到进块实算 3 → 2 次，单签和共签各测 17 组缓存条件，末笔错签拒绝且链尖未动。依赖交易块本轮单次 100.73 → 23.57、752.76 → 150.41 毫秒 | [快测](evidence/verify6/0-after.jsonl) · [压测](evidence/verify6/1-after.jsonl) · [授权](evidence/chain/authorization.jsonl) |
| 4 防堵 | 超长交易、拆分备注、粉尘及超量输出拒收，正常和边界通过。130 笔只选 116 笔，交易合计 7,986,600 字节，仍接受有效的外来整块 | [旧版](evidence/policy6/before.jsonl) · [新版](evidence/policy6/after.jsonl) · [费率](evidence/chain/policy.jsonl) |
| 5 对时和启动 | 原对时 6 项、认证 5 项、取模板和交块 7 组通过。零容差、时差加误差界不超过 2 秒、自然等待 4 秒以及 24 小时规则保持 | [对时](evidence/tests/clock.txt) · [认证](evidence/tests/time_auth.txt) · [窗口](evidence/clock6/window.jsonl) |
| 6 完整备份防回退 | 两类钱包完成第 100 笔备份、签至第 101 笔不广播、拒旧、恢复新、拒重签。无本机历史默认只读 | [模拟扩展](evidence/legacy7/workers.json) · [现场工具离线](evidence/tests/backup6/field.txt) |
| 7 奖励成熟 | 三网 500，官方四网 100。深度 499 交易池和候选块拒绝，500 后付款在第 506 块确认。浏览器和现场工具均复查 | [节点](evidence/chain/check_pool.jsonl) · [现场模拟](evidence/tests/pool.txt) · [钱包](evidence/wallet/wallet.json) |
| 8 地址分网 | 六个前缀，54 个拒绝样例，另有网页端 4 个错网及 4 个旧通用前缀被拒，锁不变 | [多网](evidence/sdk6/networks.json) · [网页端](evidence/legacy7/versions.json) |
| 9 错误创世身份 | 同一网络识别值下，5 次错报后封禁 15 秒，约 15.85 秒后握手恢复。不同网络识别值另走原生处理 | [实测](evidence/node6/handshake.json) · [不同来源测试](evidence/chain/identity.jsonl) |

### 4.3 第六轮十三项 Mac 回归对照

| 项目 | 第六轮要求 | 第七轮实测 |
|---|---|---|
| 1 起步难度 | `0x1a0290ef`，234 TH/s | [相同，理论平均 120.000317 秒](evidence/sim/summary.json)，非实挖 |
| 2 调难 | 前 147 块固定，第 148 块起用原版 144 块窗口 | [4 组共 4,800 个模拟高度匹配](evidence/sim/compare.json)，[奖励差额零](evidence/sim/rewards.json) |
| 3 正式构建 | 开启优化，两项调试自检关闭 | [配置一致](evidence/build.json)，[自检值均为零](evidence/sim/summary.json) |
| 4 验签上限 | 单笔 128，封闭和快测 1,024，隔离压测 8,336 | [单笔](evidence/chain/accept.jsonl)、[共签](evidence/chain/joint_node.jsonl)、[整块](evidence/chain/budget.jsonl)及[禁止组合](evidence/chain/isolation.jsonl)通过。快测与压测 6 个满额块 21,060 笔，超 1 次拒绝。[统计](evidence/bench/summary.json) |
| 5 断线取回 | 不重签、不换收款方或费率 | [五步原文恢复](evidence/r8/browser.json)，[篡改拒绝](evidence/r8/recovery.json) |
| 6 签字日志 | 连签 5,001 笔，恢复后拒绝重签 | [独立存储](evidence/wallet/capacity.json)、[实际导入](evidence/wallet/full-import.json)分别核对 5,001 笔 |
| 7 信用索引 | 27 项 | [27 项通过](evidence/tests/compactsize.txt)，[独立联测完成](evidence/credit/acceptance.jsonl) |
| 8 局域网地址 | 首地址和广播地址拒绝，中文提示 | [保持](evidence/chain/isolation.jsonl) |
| 9 网络隔离 | 旧网与压测错误连接拒绝 | [原回归](evidence/chain/peers.jsonl)和两组独立报文测试均通过 |
| 10 创世时间 | 未来拒绝，首块时限边界不变 | [8 组时间条件](evidence/tests/time_identity.txt)、[11 项创世检查](evidence/tests/genesis.txt)通过 |
| 11 唯一创世 | 错误预期不写目录，错报或缺指纹断开，同身份互连 | [启动及握手](evidence/chain/identity.jsonl)和[双人核对](evidence/tests/identity.txt)通过 |
| 12 旧备份 | 拒绝仅含种子的备份，旧目录不改写 | [扩展](evidence/wallet/worker.json)、[现场工具](evidence/tests/backup.txt)、[四类旧目录](evidence/tests/directory.jsonl)通过 |
| 13 节点创世时间程序 | 未来 1 秒拒绝，等于当前和过去 300 秒可通过 | [独立程序通过](evidence/cpp/startup.json)，正式程序拒绝测试证明。未测真证明 |

**大文件与签字分开记录。** [全新浏览器订单](evidence/r8/browser.json)共 143 条事件，24 个签字弹窗，两次付款。37,748,873 字节合成文件上架准备 11,860 毫秒，等待弹窗 26 毫秒。损坏包核验失败，没有付款请求或弹窗。正确包付款前核验 1,590 毫秒。付款准备 133 毫秒，弹窗 14 毫秒。取回准备 449 毫秒，弹窗 29 毫秒。下载后与原件指纹相同。回滚 3 块并接上 4 块后双方暂停，刷新仍暂停，重复付款 0 次。[传输记录](evidence/r8/transfer.json)和[钱包 20 项](evidence/wallet/wallet.json)另存。

### 4.4 首次异常与复测

完整的异常摘要见[过程记录](evidence/attempts/log.json)。保留失败样本，不计入成功测量。

- 原握手回归将旧报文和正常节点共用接收端。换标识后，旧魔数导致回环地址被原生封禁，接着测正常连接时超时。独立测试已确认错误魔数会触发封禁。仅让旧版报文使用独立临时接收节点，保留原断言、生产握手和封禁逻辑，原命令重跑通过。[首轮](evidence/attempts/shared-target.jsonl) · [独立正例](evidence/attempts/fresh-target.jsonl) · [完整复测](evidence/chain/identity.jsonl)
- 首次预采样中，第三轮旧程序收到退出信号后未在 30 秒内结束。结束该次临时进程后，改为等旧节点就绪并正常关闭。正式采集逐份检查退出状态。
- 首次浏览器启动在沙箱内中止，使用获准的独立配置重跑。首组业务测试在受损文件被拦截后，页面暂停，等候下一步核验超时，确切原因未确定。[首次记录](evidence/attempts/r8-first.jsonl)显示零付款请求、零签字弹窗针对该次坏包核验。保留记录和截图，没有重试该订单。另建全新配置、合成账户和订单，保持业务逻辑和判断不变，整套复测通过。
- [附加信用联测](evidence/attempts/credit-partial.jsonl)在同步时出现本机端口分配错误。错开并行负载后，用全新测试目录和合成交易单独重跑通过。没有重发原付款。
- 最初整理魔数时误读了四字节扩展地址前缀。已把查重输入限定为源码中明确的网络和磁盘魔数赋值，逐项和正式参数交叉核对。

## 等负责人拍板的事项

本轮没有新增需要拍板的规则变更。没有改验收判断或放宽条件。原来要求同一域的测试，按用途分为两套。旧程序拒绝测试使用原始旧域。相同格式的正例在对应网络内生成签名，不改已签交易。不同网络的块头和签名本来就不同，不能要求跨网交易号、区块哈希相等。原第六轮测量程序保留，每个网络内部仍逐一核对同一块体。

普通脚本输出可能无法花费、部分开发接口不自行核对父交易确认数、整机快照回退和矿工直接塞入大块的风险仍存在，按范围未改。快测数据不足以批准现场使用。

## 单独列出的未测项目

| 项目 | 状态 |
|---|---|
| 封闭网真实创世证明和正向启动 | 没有数据 |
| 首次使用真实证明时，节点对创世时间的处理 | 没有数据 |
| 第六轮封闭网真实握手，v4 封闭网同网和跨网握手、真实旧封闭目录 | 没有数据 |
| 两台物理机同步与传播 | 没有数据 |
| 两台物理机对时与运行中漂移 | 没有数据 |
| S21 Pro 234 TH/s 真机兼容 | 没有数据 |
| 24 小时自然出块 | 没有数据 |
| 孤块率 | 没有数据 |
| 真实奖励满 500 块后的花费 | 没有数据 |
| 本轮独立专家签字 | 没有数据 |
| 本轮 Linux 正式构建与回归 | Linux 回归待补，没有数据。按分工由另一台 Mac 后续执行 |
| 现场吞吐、独立交易长期分位数和存量链迁移 | 没有数据 |

## 附录 A　三条网络改前与改后

[起点 f0a33d0613256e688f3005f8f5ed41aafcba2e51](https://github.com/cokechen1108-source/xchain-bsv/commit/f0a33d0613256e688f3005f8f5ed41aafcba2e51) 为拉取后核对的第六轮报告提交，代码 `21a9d37`。基准为官方 BSV v1.2.3 [0b0bc2e](https://github.com/cokechen1108-source/xchain-bsv/commit/0b0bc2eb0554f953aaade611cb7e0c1820b8785a)。只在 `dev/minimal-pq-bsv` 追加提交，对应[草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)。

| 项目 | 封闭 | 快测 | 压测 |
|---|---|---|---|
| 网络名及默认数据子目录 | `xchain-pq-v3` → `xchain-pq-v4` | `xchain-pq-fast-v3` → `xchain-pq-fast-v4` | `xchain-pq-load-v3` → `xchain-pq-load-v4` |
| 网络魔数 | `d7513ae6` → `2d99c4ad` | `91b44d63` → `87b28d6c` | `835cb1f3` → `f2f93b1d` |
| 磁盘魔数 | `b76d19f1` → `37fc152b` | `4bfb8c37` → `03906aac` | `8fc30274` → `1d235cde` |
| 点对点端口，保持 | 39663 | 39673 | 39683 |
| RPC 端口，保持 | 39662 | 39672 | 39682 |
| 创世文案中的用途 | closed | fast | load |
| 创世难度，保持 | `0x1a0290ef` | `0x201fffff` | `0x201fffff` |
| 时间与随机数 | 现场重新确定 | 1780272000，11 → 11 | 1780272000，12 → 2 |
| 签名域起始标签 | `xchain-pq-v3/v1` → `xchain-pq-v4/v1` | `xchain-pq-fast-v3/v1` → `xchain-pq-fast-v4/v1` | `xchain-pq-load-v3/v1` → `xchain-pq-load-v4/v1` |
| 单签、共签开头，保持 | `xccl1:`、`xccl2:` | `xcft1:`、`xcft2:` | `xcld1:`、`xcld2:` |

创世文案的完整变化如下。快测、压测沿用原时间，从随机数 0 开始按顺序取满足原目标的首个值，便于复现。封闭网不搜索随机数，未求解头中的零仅供离线模板对照。临时对时端口 39661、创世端口 3332、矿池端口 3333 保持。

```text
xChain PQ V3 | closed | 2026-12-29  →  xChain PQ V4 | closed | 2026-12-29
xChain PQ V3 | fast | 2026-12-29    →  xChain PQ V4 | fast | 2026-12-29
xChain PQ V3 | load | 2026-12-29    →  xChain PQ V4 | load | 2026-12-29
```

| 创世哈希 | 第六轮 | 第七轮 |
|---|---|---|
| 封闭 | 真实证明没有数据 | 真实证明没有数据，必须现场重算 |
| 快测 | `12c005dcf35279c1142671e6d71ea8401604b4891f470848478647ed33d47f58` | `071a2aca7be97cc7ac37533d3640a72d4acd9362d34a45cf5ce9a362d04b0908` |
| 压测 | `1845a3b9de88546f9de0b5a4c91d906cba9782be2eaf68f81e34c37dbc9f828f` | `069d1ee389cd4a120b49c675a45eec7d5f6bd250aa3ebc01392cca8cf11441bd` |

交易签名域保持网络名、`/v1`、结束零字节和创世哈希的原有组合。网页 `/web/v1`、钱包 `/wallet/v1`、业务信封 `/xcai/v1`、历史日志 `/signed/v3` 各自保持原编码和后缀。日志的 3 是备份格式版本。双人核对使用 `xchain-pq-v4/identity-pair/v1`，对时使用 `xchain-pq-v4/clock/hmac-sha256/v1`。现场进度记录和扩展存储键随网络与创世自然分离。

### 魔数查重

以完整新网络名分别拼接 `/net`、`/disk`，取 ASCII 字节的 SHA-256 前四字节，按原字节顺序显示。用[独立脚本](../../../xchain/round7/derive.py)生成，[构建读取程序](../../../xchain/round7/identity.cpp)读取正式库，[复核程序](../../../xchain/round7/identity.py)解析固定历史提交。上表六个新值逐个与下表两列合并查重，均未命中。官方 STN 自身两列相同，不影响新值检查。节点继续拒绝命令行覆盖。

| 对照网络 | 网络魔数 | 磁盘魔数 | 源码版本 |
|---|---|---|---|
| BSV main | e3e1f3e8 | f9beb4d9 | 0b0bc2e |
| BSV test | f4e5f3f4 | 0b110907 | 0b0bc2e |
| BSV regtest | dab5bffa | fabfb5da | 0b0bc2e |
| BSV STN | fbcec4f9 | fbcec4f9 | 0b0bc2e |
| xchain-lab-v1 | 152fc93a | 9874052b | 60ec8bf |
| xchain-local-v2 | 9f1d3a25 | 3ee1216b | 60ec8bf |
| xchain-pq-m1 | 58de9474 | 07e00a01 | 91d69a8 |
| xchain-pq-v2 | c3b8da62 | ca62ad29 | 9301b8b |
| xchain-pq-fast-v2 | b6c2a375 | bc95aa69 | 9301b8b |
| xchain-pq-v3 | d7513ae6 | b76d19f1 | f0a33d0 |
| xchain-pq-fast-v3 | 91b44d63 | 4bfb8c37 | f0a33d0 |
| xchain-pq-load-v3 | 835cb1f3 | 8fc30274 | f0a33d0 |

## 附录 B　全部改动位置和边界

[全部 63 个代码及说明文件](evidence/changes.json)按文件列出变动前后原文、行号与文件指纹，新增文件列用途。共修改 50 个，新增 13 个。[旧标识逐行检查](evidence/legacy-audit.json)覆盖仓库中除历史报告外的旧名、旧魔数和旧指纹，以及工具目录中所有大小写的 v3。12 行直接旧身份命中均用于第三轮历史数据、旧报文、旧签名、备份或查重样本。其他保留项包括历史文件名、备份格式、Linux 构建编号，逐条理由见清单。浏览器仍固定快测网。

相对第六轮，节点目录无新增，仅下列 3 个文件共替换 15 行。见[本轮](evidence/round7-src.tsv)及[相对官方的累计 22 个文件](evidence/upstream-src.tsv)。

- [chainparamsbase.cpp](../../../src/chainparamsbase.cpp) 更换网络名。目录沿用网络名，端口原样保留。
- [chainparams.cpp](../../../src/chainparams.cpp) 更换六个魔数、三段创世文案、压测随机数、两条测试链的预期哈希和两处提示。
- [bitcoind.cpp](../../../src/bitcoind.cpp) 只更新缺证明的提示文字。

本轮变更创世和独立网络身份。除此之外没有改动共识参数或新增共识规则。官方底座已有功能不作为自定义新增项。没有加回自定义 CLTV / CSV、哈希锁、交易自省、P2SH32、`nExpiryHeight`、业务分账、强制退款、交易限额共识、三钥找回、仲裁钥匙、旧 16 项模板、第 128 块自动扩块或每 8 块自造调难。未做代签、托管或平台仲裁。双 SHA-256、原版滚动调难、出块间隔、奖励、减半和总量、按字节计费且无共识最低费、ML-DSA-44 单签和 2-of-2、六字段 XCAI、锁定解锁格式、时间与握手逻辑均保持。正式程序没有低难度封闭网测试开关。

本机策略继续使用单笔 1,000,000 字节、备注累计 65,536 字节、可花费输出至少 10 最小单位。单笔最多 2,048 个输出，压测 9,000。矿工模板 8,000,000 字节，压测 48,000,000。外来块仍按原 128,000,000 字节上限处理。封闭网真实区块行为没有数据。

第六轮脚本里要求同一网络的部分以[分网入口](../../../xchain/round7/regress.py)调用。第五轮使用原 v3 样本生成环境，当前程序用 v4。各自独立签字，同网下正式程序和计数程序核对同一块体。`chronicle/after.json` 中 `library_version=round6` 是原测试入口对新版接口的固定标签，实际程序按 `daemon_sha256` 核对。旧格式正例在合成交易签字前仅替换临时构造器的网络和创世常量。旧签名拒绝测试使用未修改的旧程序或旧开发包。没有改历史报告、旧版实物或第六轮直接交块测量程序。

## 附录 C　复验命令

在本轮仓库根目录使用 Bash 和离线依赖。`DEPS` 为本机依赖前缀，`NODE_MODULES` 为既有网页依赖目录，`CHROME` 为独立测试浏览器。`BASELINE` 和 `SIX` 为第五轮及第六轮完整 Ninja 正式构建目录。`PREV`、`OLD_DAEMON` 为第三轮和 v2 原节点。其余历史程序版本与指纹见[快测记录开头](evidence/peers7/target-0.jsonl)。只在隔离回环和测试资料上执行，逐组完成后再开始下一组，避免临时端口不足。真实现场不得使用虚构指纹。

### 第 1 项及第 4 项构建

[构建核对](evidence/build.json)记录 Mac arm64、Apple M1 Max、10 逻辑核心、32 GiB 内存、macOS 26.5、Clang 21.0.0、OpenSSL 3.6.5。程序指纹 `2cd254f8bf681171d3590d788db1535995220fcac6f0849b38552a833e97ffd2`。这是本次实测产物，其他构建须独立核对来源。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_PATH="$NODE_MODULES"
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
python3 -B -m xchain.round7.derive
python3 -B -m xchain.round7.identity --build "$BUILD"
git diff f0a33d0 6249d3a -- src
git diff --name-status 0b0bc2e 6249d3a -- src
git diff --exit-code f0a33d0 6249d3a -- doc/xchain src/pow.cpp src/validation.cpp \
  src/script src/consensus src/net xchain/m3/envelope.py xchain/round6/verify_bench.py
```

### 第 2、3 项和第 4 项隔离

第 2 项只核对[创世步骤](../../../xchain/round3/GENESIS.md)和[现场手册](../../../xchain/round3/field/README.md)，本轮没有执行现场命令。第 3 项的 4 组命令见[逐笔入池复验](../../../xchain/round7/pool.md)。第 4 项分别执行[各版本真实握手与旧目录测试](../../../xchain/round7/peers.md)、[原签名、旧备份和同网历史格式测试](../../../xchain/round7/legacy.md)，两者都列出了完整参数。

### 第 4 项脚本、验签、钱包工具和本机策略

```bash
for side in before after; do
  build="$BUILD"
  if [ "$side" = before ]; then build="$BASELINE"; fi
  python3 -B -m xchain.round7.regress eras "$side" --build "$build"
  for mode in 0 1; do
    XCHAIN_BENCH8336="$mode" python3 -B -m xchain.round7.regress direct "$side" --build "$build"
  done
  python3 -B -m xchain.round7.regress policy "$side" --build "$build"
done
python3 -B -m xchain.round6.chronicle_node --daemon "$DAEMON" --scratch "$LAB"
python3 -B -m xchain.round6.handshake --daemon "$DAEMON"
python3 -B -m xchain.round6.sdk_networks
python3 -B xchain/m2/tests/joint_node.py --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/tests/sdk_node.py --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/m3.mjs"
node "$LAB/m3.mjs"
```

### 第 4 项时间、身份、备份、难度、索引与满额块

```bash
python3 -B -m unittest -v xchain.round5.clock_tests
python3 -B -m unittest -v xchain.round6.time_tests
python3 -B -m xchain.round6.pool_window
python3 -B -m unittest -v xchain.round3.test_genesis
for suite in xchain.round4.field_tests xchain.round5.identity_tests xchain.round3.field.test_field \
             xchain.round4.backup_test xchain.round5.wallet_directory xchain.round6.backup_test; do
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v "$suite"
done
```

```bash
python3 -B -m xchain.round4.identity --daemon "$DAEMON" --previous "$PREV"
python3 -B -m xchain.round3.isolation --daemon "$DAEMON" --v2 "$OLD_DAEMON"
```

```bash
python3 -B xchain/round3/difficulty.py --build "$BUILD" --th 234 --out "$LAB/daa"
python3 -B -m xchain.round3.check_series "$LAB/daa"
python3 -B xchain/pr1/subsidy/check.py --build "$BUILD" --scratch "$LAB"
python3 -B -m unittest -v xchain.m3.tests.test_index xchain.m3.tests.test_credit \
  xchain.m3.tests.test_envelope xchain.m3.tests.test_incremental xchain.m3.tests.test_compactsize
python3 -B -m xchain.m3.tests.acceptance --daemon "$DAEMON" --scratch "$LAB"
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

### 第 4 项浏览器

每次使用新配置、新测试钥匙和合成文件。失败时停止并保留当次记录，不自动重发付款，先人工核对。以下命令需要本地测试浏览器运行权限。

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
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/round3/wallet/capacity.py --restore-form --chrome "$CHROME" --scratch "$LAB"
/usr/bin/python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" \
  --daemon "$DAEMON" --scratch "$LAB" --out "$LAB/m2-check"
/usr/bin/python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" \
  --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/r8-check"
```

### 提交后的只读复核

[SHA256SUMS](SHA256SUMS)覆盖 74 份证据。校验程序从保留的记录重新计算计时和统计，不启动节点或浏览器。

```bash
(cd doc/xchain/PR1-第七轮-20261229 && shasum -a 256 -c SHA256SUMS)
python3 -B -m xchain.round7.verify
```

**私链未验收，禁止合并。**
