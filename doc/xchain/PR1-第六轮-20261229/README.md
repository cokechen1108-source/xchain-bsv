# xChain 草稿 PR #1 第六轮审查修复与本机验收

2026-12-29 北京时间 · **私链未验收，禁止合并**

前九项改动已在本机验证。第十项在 Mac 上逐项复查了第五轮的 13 项结果，均符合预期。**Linux 回归待补，没有数据。** 未使用真实资产、正式钥匙、跨机网络或真实矿机。这里只能判断本机隔离测试的结果。

**进入现场前必须先决定是否换整套网络标识。** 本轮按要求调整了两个会改变区块判定的参数，保留了原来的网络身份。新旧程序可能连得上，却对同一个区块得出不同结论。只允许在全新、隔离的测试目录运行同版程序，不要混用新旧程序或沿用旧链数据。

另有三处需要同事留意。

- 前后相连的交易验证加快了，彼此独立的交易在两档单次测量中都变慢了。不能据此承诺整体提速。
- 有的开发接口仍能使用尚未确认的交易。调用方必须先查确认数，不能把收到交易号当成可以交付的依据。
- 防止恢复旧备份的记录也可能随整机快照一起回退。每次签字后必须立即导出完整备份，独立核对签字序号并作废旧备份。

以下十项统一对应代码提交 [21a9d37ce53ff3860c332a8b961c8dbb8f19582c](https://github.com/cokechen1108-source/xchain-bsv/commit/21a9d37ce53ff3860c332a8b961c8dbb8f19582c)。原始记录随报告单独提交。命令按项目编号列在附录，文件指纹见[证据清单](SHA256SUMS)。1 块目标间隔为 2 分钟，即 120 秒。1 测试币等于 100,000,000 最小单位。**资金、钥匙、签名、脚本、共识参数、防堵、备份、创世身份、对时及启动检查均需独立专家审查。**

## 1. 三个网络都从第 1 块启用原有升级

按默认方案，把原本要到第 15,000 块才切换的规则提前到第 1 块，避免起链约三周后再切换。保留官方规则内容、其他升级高度和命令行限制。用两版程序分别检查三个网络的第 1、2、73 块，四种普通脚本操作、数字上限、新签名标记和交易版本差异都得到预期结果。封闭网仅检查参数和脚本，未用正式证明启动。

逐项核对抗量子签字的四个问题

1. 普通签名可用的新标记，抗量子单签和双方共签仍拒绝。两种签字都只接受原定标记。
2. 同时打开新旧规则下的签字检查和编码检查，正常签字通过，错签、错编码被拒。两版 64 组抗量子验证结果一致。
3. 分别按升级前和升级后的来源输出进行测试，签字结论一致。部分组合由测试程序构造。真实起链后没有可直接拿来花费的升级前正奖励。
4. 第 1 至 72 块仍在过渡期。复查不会把拒绝的抗量子签字放行。跨第 0 到第 1 块时，两项升级共用一次清理。独立计数程序记录到一次清理，真实双节点两端的交易池当时都为空。非空池的实际影响没有数据。

**资金提醒**　两种普通脚本输出在本机交易池被拒，但由矿工直接写进第 505 块后，双节点都接受了区块。再花费时，交易池和区块验证都拒绝。不要向这类输出付款。

[新旧两版结果](evidence/chronicle/eras.json) · [双节点结果](evidence/chronicle/node.json) · [启动参数](evidence/chain/isolation.jsonl) · [单签](evidence/chain/accept.jsonl) · [共签](evidence/chain/joint_node.jsonl) · [逐项源码和命令](../../../xchain/round6/chronicle.md)

## 2. 新交易统一用版本 1，等上一笔确认后再签字

共签一方重签时，即使收款人和金额不变，交易号也可能改变。按默认方案，所有自有付款和业务记录工具由版本 2 改为 1。创世和奖励原本就是版本 1。没有改变节点对交易号的计算或有效性判定。版本 1 仍不能阻止重签。依赖交易号的下一次签字和不可撤销交付都应等待主链确认。

双节点验证了 6 笔新交易。另用第五轮工具制造一笔付款和一笔业务记录，逐字节取回两笔版本 2 原文，与一笔新版本 1 交易一同验证，均确认成功。取回时没有重签、替换收款人或调整费用。旧版仍受版本大于 1 时较宽的检查约束。

**按要求只记录的缺口**　钱包和业务演示会核对已确认的来源。记录发布接口可能查到仍在交易池中的来源，未自行检查确认数，业务引用的交易号也需调用方确认。离线签字接口本身无法证明链上状态。没有改造这条流程。

[所有生成位置、版本和复验命令](../../../xchain/round6/sdk.md) · [新交易](evidence/sdk6/sdk-node.jsonl) · [旧交易与恢复](evidence/sdk6/versions.json) · [两种语言互验](evidence/sdk6/interop.json) · [业务记录测试](evidence/sdk6/m3-js.json) · [断线恢复](evidence/sdk6/r8-recovery.json)

## 3. 把签字验证交给现有并行队列，复用已经验过的结果

沿用默认方案。过去一整串依赖交易会集中到一个线程，同一笔交易从收下到进块还要验三次。现在复用节点已有队列和有容量限制的缓存。只有一个输入的全部检查成功后才保存结果。更换签名、输出、检查条件、网络或创世身份不能沿用旧结果。

| 满额块 | 验签数 | 第五轮整块连接耗时 | 本轮整块连接耗时 | 实际验签线程数，前 → 后 |
|---|---:|---:|---:|---:|
| 前后相连 | 1,024 | 93.25 毫秒 | 21.90 毫秒 | 1 → 9 |
| 互相独立 | 1,024 | 21.31 毫秒 | 25.38 毫秒 | 10 → 10 |
| 前后相连 | 8,336 | 734.20 毫秒 | 160.57 毫秒 | 1 → 9 |
| 互相独立 | 8,336 | 131.47 毫秒 | 214.89 毫秒 | 10 → 10 |

相同场景用相同块体，两版正式程序各测一次。耗时包括等待队列完成，线程和调用次数用另行构建的临时计数程序测量。独立交易原本就能分组并行，本轮没有增加它们使用的线程数。变慢的确切原因、稳定分位数和现场吞吐量没有数据。

单笔合法交易两档都是 **3 次 → 2 次**。收下时的两套检查条件不同，仍须各验一次。入块时命中相同检查条件，免去第三次。单签与共签分别检查了 17 种情况。区块末笔错签时，并行和顺序验证拒绝原因相同，原链尖不变。取消另行返回，不当作错签。缓存不能抵扣防堵预算。

[1,024 次原始记录](evidence/verify6/fast.jsonl) · [8,336 次原始记录](evidence/verify6/load.jsonl) · [缓存条件、取消和测量命令](../../../xchain/round6/verify.md) · [授权正反例](evidence/chain/authorization.jsonl)

## 4. 收紧本机收交易和矿工选交易的范围

单看签字次数，少量签字就可以塞进很多数据或零碎输出。先用第五轮节点测量，再选本机接收和打包的限制。费用单位为最小单位。两版使用相同尺寸、费用和构造方式的合成交易。下表耗时包括本机提交请求，不能单独解释为验签耗时。

| 负载 | 交易字节 | 费用 | 第五轮接收耗时，毫秒 | 本轮拒收耗时，毫秒 |
|---|---:|---:|---:|---:|
| 大交易，22,001 个输出 | 1,015,841 | 2,000 | 28.840 | 26.061 |
| 一条超长备注 | 69,389 | 100 | 2.543 | 2.309 |
| 拆成两条超长备注 | 69,398 | 100 | 2.703 | 2.862 |
| 2,000 笔各 1 最小单位的输出及找零 | 95,841 | 200 | 3.536 | 4.248 |
| 2,049 个输出 | 98,049 | 200 | 3.279 | 3.817 |

按默认方向，只调整本机策略。具体数值先满足已有业务和隔离压测，尚无长期运营数据证明这些是最佳数值。

- 本机单笔上限由 10,000,000 降至 1,000,000 字节。全部备注连同脚本头合计最多 65,536 字节，拆开也累计。现有六字段信封正文上限为 8,192 字节，整体推入数据上限为 16,384 字节，另有最多 5 字节外层封装。正常业务记录通过。
- 每个可花费输出至少 10 最小单位，零金额数据另算。封闭和快测网每笔最多 2,048 个输出。隔离压测网放至 9,000 个，以便一次准备 8,336 份输入。只设小额下限仍可能产生大量输出，因此同时限制个数。10 最小单位和数据总长 65,536 字节的边界样本通过，单签和共签均通过。
- 矿工本地模板上限选 8,000,000 字节，压测网为 48,000,000 字节。两档单签满额样本分别约 393 万和 3,200 万字节，给奖励及业务数据留余量。对外来块的原接收上限仍是 128,000,000 字节。沿用原按字节收费方式和挖矿费率，没有增加共识最低费。

合并负载共 130 笔，交易合计 8,950,500 字节，费用 26,000。第五轮全部入选，本轮选 116 笔共 7,986,600 字节。收交易耗时 245.55 → 251.37 毫秒，直接交整块耗时 235.19 → 223.36 毫秒。表中被拒收的交易单独组块、130 笔全部组块，两个节点都接受了有效块。**这仍挡不住出块方直接写入大数据**。接近原接收上限的大块、长期磁盘增长和跨机传播没有数据。

[调整前](evidence/policy6/before.jsonl) · [调整后](evidence/policy6/after.jsonl) · [输出策略](evidence/chain/policy.jsonl) · [正常业务记录](evidence/credit/acceptance.jsonl)

## 5. 统一时间要求，把首次出块检查放在矿池必经步骤

对时合格的两台机器仍可能相差 1.5 秒，较慢的一端立即读刚导出的文件会误判。按默认方向保留全部已定阈值。双方在证明核验完毕或身份记录导出后，先自然等待 4 秒，再交给对方。这个等待覆盖 2 秒上限和最多 2 秒测量误差，不延长有效期。异常、休眠或跳时须暂停重测。

| 规则 | 通过条件 | 谁在何处检查 |
|---|---|---|
| 创世时间 | 未来容差 0 秒 | 创世服务、封闭节点启动、现场预检和矿池 |
| 首块时限 | 高度为 0 时，创世后须未满 86,400 秒。已有首块不受此限 | 现场预检和矿池。原目录重启先核高度 |
| 两机对时 | 时差绝对值加误差界不超过 2 秒 | 两人分别测量，启动前复核双方未满 30 分钟的记录并签字 |
| 身份记录时间 | 未来容差 0 秒 | 接收方、矿池 |
| 身份记录有效期 | 各自导出后未满 1,800 秒 | 两人比对，矿池在输入口令前后复查 |

节点单独启动时既看不到另一台机器的时钟，也可能尚未读完已有区块，不能据此把旧链当作起链超时。继续由节点拒绝未来创世时间。矿池在口令前后、运行中每 5 秒、每次取模板和交块前按高度把关。直接绕过现场工具调用节点仍可跳过这层保护。现场必须两人核对，不准另行直连取模板。没有新增区块有效性条件。

每次对时在离线设备生成一次性共享密钥，两人当面交接、分别录入，结束即清除。只认证当次对时报文，不为身份记录加长期钥匙。启动前和测量结束时复测，避免长期打开端口和保留密钥。运行期间不连续测量两机漂移，期间短暂偏移可能漏过。旧对时记录须重测。

本机模拟双方快慢方向。相差 0、正负 1.5、正负 2 秒时按流程核验通过，正负 3 秒拒绝。实际单调时钟等待超过 4 秒。正常认证通过，错误密钥、篡改和重放被拒。原时间检查 6 项、新认证 5 项、矿池调用模拟 7 组通过。真实双机漂移没有数据。

[原对时测试](evidence/tests/clock.txt) · [等待和认证](evidence/tests/time_auth.txt) · [矿池边界](evidence/clock6/window.jsonl) · [规则与命令](../../../xchain/round6/time.md) · [操作手册](../../../xchain/round3/field/README.md)

## 6. 防止恢复旧备份后对同一笔钱再签字

采用默认方案。备份明确显示签字序号，钱包之外另存本机见过的签字进度和历史核对信息。恢复不能把进度退回，序号相同但记录不同也不能放行。没有可核对本机记录时默认只读，重新解锁仍只读。必须独立核实并记录人工确认后才能恢复签字，因为链上看不到未发出的交易。

| 钱包 | 签到第 100 笔导出，签完第 101 笔不广播 | 恢复第 101 笔完整备份 | 新环境 |
|---|---|---|---|
| 浏览器扩展 | 第 100 笔备份被拒 | 历史一致，重复签字被拒 | 默认只读 |
| 现场命令行 | 第 100 笔备份被拒 | 历史保留，重复签字被拒 | 默认只读 |

两组均在离线条件下完成。扩展的 100/101 用模拟浏览器接口执行，另在实际浏览器验证空白环境、解锁、导入和签字。两种钱包继续拒绝只含种子的备份。断线时只能取回原文。**每次签字后立即导出完整备份，核对回执，作废旧备份。** 换机前核对最后序号、已签未发记录和链上状态。整机快照连同本机记录一起回退、设备被控制或人工误确认时仍可能失效。

[扩展实测范围](evidence/backup6/worker-legacy.json) · [现场钱包](evidence/backup6/field.txt) · [浏览器](evidence/wallet/wallet.json) · [旧版完整备份](evidence/wallet/previous-v3.json) · [操作制度与命令](../../../xchain/round6/backup.md)

## 7. 奖励等待从 100 块改为 500 块

出块变快后，原来的等待时间缩短了。按默认方案只对三个新网络把成熟深度乘 5，恢复到目标约 16 小时 40 分钟。官方四个网络逐个读取，仍为 100 块。奖励金额、发放周期和减半规则不变。

以第 6 块的奖励为例。链尖在第 504 块时深度 499，交易池和候选第 505 块都拒绝花费。链尖到 505 时深度 500，相同付款在第 506 块确认。节点按候选花费高度减奖励高度判断。浏览器在 499 拒绝，500 能进入确认页，测试主动取消。现场钱包的边界另有测试。已验证本机分叉替换和重启，未接真矿机。

[节点和矿池](evidence/chain/check_pool.jsonl) · [现场测试](evidence/tests/pool.txt) · [钱包确认页](evidence/wallet/wallet.json) · [七网参数](evidence/chronicle/eras.json)

## 8. 付款地址按网络区分

按默认方案区分六个地址开头。钱包、开发工具、现场钱包和矿池按当前网络校验，跨网及旧开头的新请求给出中文提示。矿池只接收本网络单签地址。支付脚本未变，旧曲线地址不用于抗量子支付，故保留其原有配置。

| 使用环境 | 单签 | 双方共签 |
|---|---|---|
| 封闭网 | `xccl1:` | `xccl2:` |
| 快测网 | `xcft1:` | `xcft2:` |
| 压测网 | `xcld1:` | `xcld2:` |

本网络解析正常，54 个拒绝样例通过。扩展固定使用快测网，另测 4 个错网和 4 个旧开头。旧 `xcpq1:`、`xcpq2:` 仅用于核对已签历史原文，不能直接拿来新付款。不得手改前缀，应向收款人重新核对。

[多网络结果](evidence/sdk6/networks.json) · [扩展侧地址核验](evidence/sdk6/versions.json) · [地址与流程说明](../../../xchain/round6/sdk.md)

## 9. 反复报错创世身份的来源短时停连

原有不良分跟随单次连接，断开重连后不足以限制反复报错。采用原生打分和封禁，额外按来源地址保留最多 512 条、每轮 60 秒的短期记录。默认每次 20 分，累计 100 分后对该地址封禁 15 秒。每轮只记录一次缺失或长度错误、一次不一致，触发封禁后结束这一轮。保留上游豁免处理，不向整个子网扩大。

同一来源发送缺失、错误长度和三次指纹不一致，共 5 次，记录两条原因和一条封禁日志。封禁期间正确握手也被拒，实等约 15.27 秒后恢复。正常来源和同一创世身份可连接。**共用同一出口的正常机器也可能短暂受影响。** 现场宜用能区分来源的独立内网地址。预期指纹仍须两人手工录入，连接处罚不参与区块判定。

[短时封禁与日志](evidence/node6/handshake.json) · [原身份测试](evidence/chain/identity.jsonl) · [隔离测试](evidence/chain/peers.jsonl)

## 10. 与第五轮逐条比对

使用与第五轮相同配置的 Mac 正式构建重新执行。表中“保持”指对应检查结论一致，时间、随机测试身份和交易号不会逐字相同。第 1 至 9 项的预期变化另列在表后。

| 检查 | 第五轮基线 | 第六轮结果及原始证据 |
|---|---|---|
| 1 起步难度 | `0x1a0290ef`，单台 234 TH/s | [保持](evidence/sim/summary.json)，理论均值 120.000317 秒，非实挖 |
| 2 调难 | 前 147 块固定，第 148 块起按原版 144 块窗口 | [4 组模拟，共 4,800 个高度匹配](evidence/sim/compare.json)，[奖励差额为零](evidence/sim/rewards.json) |
| 3 正式构建 | 开优化，两项调试自检关闭 | [配置保持](evidence/build.json)，[两个自检值均为零](evidence/sim/summary.json) |
| 4 验签上限 | 单笔 128，封闭和快测每块 1,024，隔离压测 8,336 | [单笔边界](evidence/chain/accept.jsonl)、[整块边界](evidence/chain/budget.jsonl)、[禁用组合](evidence/chain/isolation.jsonl)、[六个满额块](evidence/bench/summary.json)通过，21,060 笔，超额 1 次拒绝 |
| 5 断线取回 | 仅取原文，不换收款方或费率 | [五步取回](evidence/r8/recovery.json)和[浏览器复验](evidence/r8/browser.json)通过 |
| 6 签字日志 | 连签 5,001 笔，恢复后拒绝重签 | [独立存储](evidence/wallet/capacity.json)及[实际导入](evidence/wallet/full-import.json)均通过 |
| 7 信用索引 | 27 项 | [27 项通过](evidence/tests/compactsize.txt)，[节点联验](evidence/credit/acceptance.jsonl)通过 |
| 8 局域网地址 | 拒网段首地址和广播地址 | [中文提示及拒绝保持](evidence/chain/isolation.jsonl) |
| 9 网络隔离 | 拒绝旧网和压测网互连 | [原隔离测试保持](evidence/chain/peers.jsonl) |
| 10 创世时间 | 零容差及满 24 小时首块边界 | [8 组模拟保持](evidence/tests/time_identity.txt)，[创世工具 11 项](evidence/tests/genesis.txt)通过 |
| 11 创世身份 | 错误预期拒绝且不写目录，不同或缺失身份断开 | [启动和握手](evidence/chain/identity.jsonl)及[双人核对](evidence/tests/identity.txt)通过 |
| 12 旧备份和旧目录 | 两钱包拒绝仅种子，旧目录只读提示 | [现场备份](evidence/tests/backup.txt)、[扩展](evidence/wallet/worker.json)、[四种目录前后指纹](evidence/tests/directory.jsonl)通过 |
| 13 节点时间程序 | 未来 1 秒拒绝，等于当前及过去 300 秒放行 | [独立程序结果保持](evidence/cpp/startup.json)。正式程序只验证了拒绝，未使用真实证明 |

**预期变化汇总**　升级高度 15,000 → 1，新付款和记录版本 2 → 1，重复验签 3 → 2，接收与模板限额见第 4 项，明文对时 → 临时认证和交接等待，恢复完整备份 → 加验本机历史和只读状态，成熟 100 → 500，通用地址 → 三网分开，仅断开 → 短期累计和限流。独立交易块耗时变慢见第 3 项。上述 13 项回归未发现其他不符合预期的结果。

**浏览器与大文件**　钱包新环境通过 20 项。业务演示共 143 条事件、两笔订单、两次付款、24 次签字弹窗、15 笔交易、13 条记录。五步恢复原文，25 次异常恢复未唤起签字或提交。回退 3 块接上 4 块后双方暂停，刷新后仍暂停，重复付款 0 次。合成文件 37,748,873 字节，上架准备 11,603 毫秒，弹窗等待 26 毫秒。付款前正确包验包 1,652 毫秒，坏包未触发付款请求。付款准备及弹窗分别为 142 和 21 毫秒，取回分别为 465 和 13 毫秒。下载文件与原件指纹相同。见[浏览器逐步事件](evidence/r8/browser.json)和[文件传输](evidence/r8/transfer.json)。

**首次失败与复测**　[首次编译、节点和输入样本记录](evidence/attempts.json)包括命名冲突、本机节点未连接或尚在同步、端口暂时不可用、长度编码和第四个临时节点缺少快测选项。分别修正引用、连接和模拟时间、等待端口、修正样本编码及显式选择快测后通过。[计数测试](evidence/verify6/attempts.json)两次遇到本机端口分配失败，减少预热请求后通过。[钱包首次超时](evidence/backup6/m2-attempt.json)出现在上一步取消后、首次提交前，确切原因未知。已保留记录，未重复提交付款。调整等待关窗、页面焦点与表单检查，另用全新合成账户[复测通过](evidence/wallet/wallet.json)。

**Linux 回归待补，没有数据。** [本机检查记录](evidence/linux6/inventory.json)显示没有可用的本地容器或虚拟机运行程序，找到的四个候选文件均非可启动镜像。没有联网下载、没有创建或删除 Linux 环境，未沿用历史结果。补测需要本地离线系统镜像、可运行的隔离工具和依赖。按[既定构建说明](../../../xchain/round5/BUILD-LINUX.md)执行后须拷出记录再删除该临时环境。

## 网络标识是否更换和影响范围

**按已有规则必须更换，本轮按指示未换。** 第 1 项会改变某些脚本在早期高度的判断，第 7 项会改变奖励何时可花。任一项都足以触发换标识。第 8 项只改变人看到的地址，不能把采用不同有效性规则的程序隔开。过去已拒绝缺失指纹的旧程序，但这不保证拒绝使用同一创世指纹的第五轮程序。

若批准更换，封闭、快测、压测三个网络均应一次更新网络名、点对点通信魔数、磁盘魔数、创世块和签名域标签。新建数据目录，重算测试创世，重新准备封闭网证明并由两人独立核对预期指纹。核对范围见附录 A。原件和旧记录须保留在原网络，不能把旧签字改成新链签字。恢复测试须证明跨链误用被拒绝。

## 等负责人拍板的事项

只剩网络标识决策。**建议保留第 1、7 项，批准三网一并换标识，重跑两种系统的回归，再安排现场联调。** 如果继续保留旧网络身份，应暂停现场使用，并另行决定是否撤回这两项参数调整，再按原规则验收。没有执行换标识、撤回、迁移、合并或现场联调。时间阈值、防堵策略无需放宽共识。

## 仍然没有数据

| 验收对象 | 状态 |
|---|---|
| 封闭网真实创世证明及正向启动 | 没有数据 |
| 第一次用真实证明启动时，节点实际如何处理创世时间 | 没有数据 |
| 两台物理机同步与传播 | 没有数据 |
| 两台物理机对时及运行期间漂移 | 没有数据 |
| 蚂蚁 S21 Pro 234 TH/s 真机兼容性 | 没有数据 |
| 连续 24 小时自然出块 | 没有数据 |
| 孤块率 | 没有数据 |
| 真实奖励成熟后花费 | 没有数据 |
| 本轮独立专家签字 | 没有数据 |
| 本轮 Linux 正式构建和回归 | Linux 回归待补，没有数据 |
| 非空交易池跨启用高度、早期成熟资金触发过渡复查、存量链滚动升级 | 没有数据 |
| 接近 128,000,000 字节的实块、长期存储增长、并行耗时分布和真实吞吐 | 没有数据 |
| 旧曲线内置钱包运行、硬件防回退、整机快照恢复后的独立保证 | 没有数据 |

## 附录 A　代码范围、规则核验和专家复查点

[本轮起点](https://github.com/cokechen1108-source/xchain-bsv/commit/b7127c0c26a95a27e66507fe192cf816dad37983) 为第五轮报告，前一次代码是 `ad31ba262ad5fb703cbe565367b77b1c152d2b50`。[官方 BSV v1.2.3 对照](https://github.com/cokechen1108-source/xchain-bsv/commit/0b0bc2eb0554f953aaade611cb7e0c1820b8785a) 为 `review/bsv-v1.2.3`。[本轮代码](https://github.com/cokechen1108-source/xchain-bsv/commit/21a9d37ce53ff3860c332a8b961c8dbb8f19582c) 在 `dev/minimal-pq-bsv` 上追加，对应[草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)。原报告目录不变。

[本轮节点差异](evidence/round6-src.tsv)共修改 10 个文件，无新增、删除。[相对官方累计差异](evidence/upstream-src.tsv)覆盖 22 个文件，包含此前轮次的独立起链、原生抗量子和验签预算。

| 本轮文件，均相对于 `src/` | 项号与核对范围 |
|---|---|
| [bitcoind.cpp](../../../src/bitcoind.cpp) | 4，强制本地模板大小和交易接收策略，未改外来区块上限 |
| [chainparams.cpp](../../../src/chainparams.cpp) | 1、7，三网 `chronicleHeight=1`，成熟深度乘 5 |
| [consensus/params.h](../../../src/consensus/params.h) | 7，按网络取成熟深度，默认保留官方值 |
| [net/net_processing.cpp](../../../src/net/net_processing.cpp) | 9，握手错报计分、按地址短期累计、原生封禁及日志限频 |
| [script/pq_signature.cpp](../../../src/script/pq_signature.cpp) | 3、4，验签缓存、重复检查编码、本机备注和最小可花费金额策略 |
| [script/pq_signature.h](../../../src/script/pq_signature.h) | 3，输入格式及验签接口 |
| [validation.cpp](../../../src/validation.cpp) | 3、4、7，队列、拒绝原因、交易池入口、奖励深度 |
| [validation.h](../../../src/validation.h) | 3，队列项的网络、来源时代及错误信息 |
| [txmempool.cpp](../../../src/txmempool.cpp) | 7，区块回滚后按本网络成熟深度复核 |
| [wallet/merkle_tx.cpp](../../../src/wallet/merkle_tx.cpp) | 7，内置钱包按网络读取成熟深度。正式构建关闭旧钱包，未运行此路径 |

- **脚本和共识参数需独立专家审查。** [逐条对照](../../../xchain/round6/chronicle.md)列出源码位置。`OP_SUBSTR`、`OP_VER`、`OP_2MUL`、`OP_2DIV` 通过。`OP_BIN2NUM` 共识上限 750,000 → 32,000,000 字节，多 1 字节拒绝，默认策略仍为 10,000。普通 `0x61` 签名通过，非最短压栈在版本 1 拒绝、版本 2 放行。`ML-DSA-44` 单签及 2-of-2 只收 `0x41`，`0x61` 返回 `pq-encoding`。64 组中 16 通过、24 编码错误、24 错签。Genesis 宽限为零，Chronicle 宽限 72 块，复查仅可能减轻处罚。
- **签名和防堵需独立专家审查。** `CScriptCheck` 复用原队列。关闭传统脚本检查时抗量子仍就地验证。旧式整笔脚本缓存不能直接放行。成功缓存单独命名，绑定带进程盐的签名后交易哈希、输入索引、检查标志、来源时代、网络、创世、含金额和锁的摘要、公钥、签名。二人共签仅第一人成功不写缓存。入池标志 4016127 与 4015663 各真验一次，入块 4015663 命中。失败保持 `REJECT_INVALID / pq-signature`，取消返回空结果。第 4 项节点范围仅 `bitcoind.cpp`、`validation.cpp`、`script/pq_signature.cpp`。即使开启接收非标准交易也显式检查 `-maxtxsizepolicy` 和输出，`-blockmaxsize` 只控制组装，`-excessiveblocksize` 不变。样本见[负载程序](../../../xchain/round6/policy.py)。
- **资金、钥匙、身份和时间需独立专家审查。** [交易生成清单](../../../xchain/round6/sdk.md)包括 `M1 signed_tx`、M2 两种 SDK、M3 两种 SDK、矿池与创世。`M3 publish` 仍使用包含交易池的 `gettxout`。评估离线调用者的确认责任、[扩展历史校验](../../../xchain/pr1/wallet/checkpoint.mjs)与[现场备份](../../../xchain/round6/backup.py)的断电和并发边界。对时用 32 字节临时密钥做双向 `HMAC-SHA256`，绑定双方挑战、地址顺序、端口和会话。不能抵抗已持有共享密钥的内部冒用，也不能证明本地记录始终可信。见[对时流程](../../../xchain/round5/CLOCK.md)。
- **规则范围核对。** 保留双 SHA-256，前 147 块与后续原版调难衔接未改，快测和隔离压测仍使用测试参数。没有新增自定义 CLTV / CSV、哈希锁、交易自省、P2SH32、`nExpiryHeight`、业务分账、强制退款、交易金额限额共识、三钥找回、仲裁钥匙、平台托管或代签、旧 16 项模板、第 128 块自动扩块、每 8 块调难或其他自造调难。官方内置指令及既有启用配置与自定义规则分开判断。本轮没有新增共识规则类型，**两项已有参数会改变有效性判定**。`src/pow.cpp`、六字段 `xchain/m3/envelope.py`、构建配置与第五轮一致。签名格式、域格式、密码库对象生命周期、紧急降难、模板提前停装均未扩改。
- **换标识时的文件和复验。** 核对 `src/chainparamsbase.{cpp,h}`、`src/chainparams.cpp`、`src/bitcoind.cpp`、`src/net/net_processing.cpp`、`src/script/pq_signature.cpp`，以及 `xchain/m2/pq_network.py`、两端 SDK、钱包、R8、矿池、创世和现场工具的网络常量及固定向量。测试必须覆盖新旧节点握手、磁盘目录拒绝混用、封印和预期指纹、难度与首块、跨域重放拒绝、地址、单签与共签、奖励成熟、历史备份与已签原文隔离，再做 Mac 和 Linux 正式构建与回归。
- **编译办法需独立专家审查。** Linux GCC 的 C、C++ Release 参数末尾都加 `-Wno-error=address`，保留 ARM64 CRC32C 和其余警告。只在 Mac 构建使用 `-DHAVE_ARM64_CRC32C=OFF`。启动测试程序使用单独的低难度样本，正式节点仍拒绝该证明。[下载核对](evidence/r8/browser.json)的原件与下载件 SHA-256 同为 `d4bd36124d8f06245cfaeb3189dc508ffbd05eb58e7c78806a3a195cd0db393f`。

## 附录 B　复验命令

从本次提交的仓库根目录开始，使用 Bash、独立空目录和预先备齐的离线工具。`DEPS` 是依赖前缀，`NODE_MODULES` 是已安装依赖目录，`CHROME` 是本机测试浏览器。`PREV` 与 `OLD_DAEMON` 分别指向已核验的第三轮与 v2 本机节点。除本机隔离测试外不得使用以下命令。变量只指向测试目录，禁用真实身份、钱包和资金。失败时保留该次日志并停止，不自动重新发送付款。

### macOS 正式构建与第 10 项

Apple M1 Max、macOS 26.5 arm64、Apple Clang 21.0.0、CMake 3.31.10、OpenSSL 3.6.5、Python 3.9.6、Node v22.23.2。正式节点 SHA-256 为 `6b122318793ba9c809636930c685d368e55551ff79e949210dfe8d99a32d898d`，命令行程序为 `c2debe14724552c4ed441bf7c21422e262999c7cf59a0d9ca48a2bcdfe264913`。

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
git diff b7127c0 21a9d37 -- src/pow.cpp xchain/m3/envelope.py
git diff --name-status b7127c0 21a9d37 -- src CMakeLists.txt ':(glob)**/CMakeLists.txt'
git diff --name-status 0b0bc2e 21a9d37 -- src
```

### 第 1 至 4、8、9 项

`BASELINE` 指向本机已核对的第五轮完整正式构建目录，保留 Ninja 对象、静态库和本地 Git 历史。计数程序只在临时目录链接，测试完成后不随节点安装。每项仅用本机回环地址。下面将前后两版复验放在一起，实际第 4 项先跑第五轮采样，说明方案后才实现新策略。

```bash
python3 -B -m xchain.round6.chronicle --build "$BUILD" --previous "$BASELINE"
python3 -B -m xchain.round6.chronicle_node --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/tests/joint_node.py --daemon "$DAEMON" --scratch "$LAB"
python3 -B -m xchain.round6.sdk_networks
python3 -B -m xchain.round6.sdk_versions --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/tests/sdk_node.py --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/m3.mjs"
node "$LAB/m3.mjs"
for mode in 0 1; do
  XCHAIN_BENCH8336="$mode" python3 -B -m xchain.round6.verify_bench \
    --before "$BASELINE" --after "$BUILD" --scratch "$LAB" > "$LAB/check-$mode.jsonl"
done
python3 -B -m xchain.round6.policy --daemon "$BASELINE/src/bitcoind" --baseline
python3 -B -m xchain.round6.policy --daemon "$DAEMON"
python3 -B -m xchain.round6.handshake --daemon "$DAEMON"
```

### 第 5 至 7、9、10 项的现场规则模拟和回归

虚构的创世指纹仅传给单次测试，不得填入现场记录。第 6 项扩展的第五轮历史样本另按[备份复验命令](../../../xchain/round6/backup.md)运行。

```bash
python3 -B -m unittest -v xchain.round5.clock_tests
python3 -B -m unittest -v xchain.round6.time_tests
python3 -B -m xchain.round6.pool_window
python3 -B -m unittest -v xchain.round3.test_genesis
for suite in xchain.round4.field_tests xchain.round5.identity_tests xchain.round3.field.test_field \
             xchain.round4.backup_test xchain.round5.wallet_directory xchain.round6.backup_test; do
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v "$suite"
done
sed -n '/^```bash$/,/^```$/p' xchain/round5/BUILD-LINUX.md | sed '/^```/d' | /bin/bash -n
python3 -B -m xchain.round4.identity --daemon "$DAEMON" --previous "$PREV"
python3 -B -m xchain.round3.isolation --daemon "$DAEMON" --v2 "$OLD_DAEMON"
```

### 第 3、4、7、10 项的调难、上限和索引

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

### 第 2、6、7、8、10 项的钱包与 R8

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

## 附录 C　只读复核

在含本报告的提交上，于仓库根目录运行。校验表仅覆盖全部证据文件。本机复核输出为 60 份证据、4,800 个模拟高度、8 组原时间边界、21,060 笔交易和 5 个恢复步骤。Linux 与真实创世结果均为空。

```bash
(cd doc/xchain/PR1-第六轮-20261229 && shasum -a 256 -c SHA256SUMS)
python3 -B -m xchain.round6.verify
```

**私链未验收，禁止合并。**
