# xChain BSV 第三轮修复与 63 条验收报告

**私链未验收，禁止合并。** 15 项代码、测试及说明已完成。按约定的本机范围，63 条中 61 条通过，2 条没有数据，最终失败 0 条。通过数包括明确要求的模拟和离线检查。首次异常与后续复测分开记录。

- **两个缺口**为 2.2 真实封闭网买家全流程、8.4 新机器实际加入封闭网。没有独立核实的创世证明，未启动真实封闭网。第 15.7 项核对的是测试范围标注，未把它计成现场成功。
- **主订单**只用本机测试币。买家先签累计 20,000，再签累计 50,000，卖家只收 50,000 一次。锁款 10,000,000 扣除费用 7,625，买家收回 9,942,375。卖家花掉这笔钱再出 129 块，重启仍能证明曾经收款。两个独立账库与新进程从头重建一致，买家换浏览器资料后找到了同一笔订单。[逐步记录](evidence/root/order.jsonl)
- **仍需追查**第一轮卖家回归中一次重启漏报。原节点显示交易在第 538 块已经到账，后续四次复测都过。首次漏报原因没有数据。这一现象不能当作已消除。
- **恢复限制**为最新块年龄默认 24 小时。现行隔离节点会拒绝调整该值的启动参数。全网停机 23、25、72 小时的恢复结果均没有数据。没有修改节点代码、允许参数、默认值或共识上限。
- **分支**为 `dev/minimal-pq-bsv`，目标为[草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)。开工核对本地、远端和草稿头一致，均为 `2a96d0265015d8bc528112499d58ca158d581244`。最后一笔代码和操作说明提交为 `0039cb4c7374486e9e903c4e5e934bf91606ddcd`。归档提交的查询方法见附录。

## 具体做了什么

金额均为链上最小单位。下表最后一列对应附录文件分组。涉及资金、钥匙、签字、脚本、防拥堵或创世身份的部分，**全部需独立专家审查**。

| 项 | 原因与处理 | 文件组 |
| --- | --- | --- |
| 1 | 原先一单缺原文会锁住整个钱包。恢复先只读，核准独立回执后只限制缺原文的那笔和原资金来源。下载仍不带未封存锁款的原文或签字。 | 买家、恢复 |
| 2 | 两版浏览器钱包曾只认快测网。现在构建时固定网络和创世指纹，查账、签单、导入备份均核对身份。 | 买家、选网 |
| 3 | 第一轮卖家账本不能直接使用。停签后检查旧文件、身份、签字和结账锁，人工核对清单指纹，再在新目录建账和账外回执。旧原件保留。 | 卖家、迁移 |
| 4 | 锁款晚进块可能没有签付款单的时间。买家、卖家、提交工具都先估算六次确认后的剩余时间，按本单固定暂停线处理。已发出的原单继续跟踪，保留原退款。 | 买家、卖家、时间 |
| 5 | 部分结算带找零，旧索引漏计。按同一锁款的实际去向记实收，声明不符另标记。锁款本身不计收款信用。 | 信用 |
| 6 | 已收到的钱再次花出后不能丢失历史。保存结算交易和所在块，再查是否还在当前链上。撤块后撤回结论。 | 卖家、历史 |
| 7 | 有些累计金额付不了。签锁款前给出带找零范围、全额和中间不可签金额，用户自己选，程序不改价。 | 买家、报价 |
| 8 | 空目录无法证明链上没有首块。新增显式加入入口，只同步核对，不发矿池就绪凭据。首次起链超时和身份核对都保留。 | 启动 |
| 9 | 从未签字也要能备份。新增带认证的初始备份与独立回执，恢复先只读。已有历史不得用初始备份清空。 | 现场 |
| 10 | 售价过低无法支付。页面与服务端均在上架签字前拦截低于 10 的价格。 | 直付 |
| 11 | 无找零时不再读取不存在的第二笔输出。买家可另选本人已确认可用资金，没有就先不签。 | 直付、信用 |
| 12 | 找零不一定够记账。提前显示付款和后续费用，每步再核对。付款成功后写凭证中断，保留成功状态和原交易。 | 直付 |
| 13 | 正常增长时核实本批末块仍有效，下一批补新块。两节点短暂落后就等待，旧块被替换或链变短就暂停并核账。 | 信用、直付 |
| 14 | 不再用全链拒收总数决定本单结果。逐笔核对本单和依赖，无关记录保留在统计中。 | 信用、直付 |
| 15 | 过去各段分测，难以证明同一笔资金的去向。新增同单贯通、两笔对照、权限拒绝和新环境恢复。 | 联测 |

使用前阅读[十条操作规则](../../../xchain/review3/README.md)。账户持有人负责保留原设备、逐单备份、分开保管最新回执，卖家只运行一个能签字的实例。提前发出不等于保证到账。

## 验收逐条核对

下表每行链接到该次关键输出。按编号查附录的复测命令及其运行条件。“真实”仅指本机隔离快测程序或真实浏览器。模拟封闭网只核对软件分支。

| 编号 | 结果 | 做了什么、看到什么 | 证据 |
| --- | --- | --- | --- |
| 1.1 | 通过 | 解密逐条比对，两版新备份都省去未封存锁款的原文和签字。 | [m2-mixed-projection](evidence/wallet/m2-mixed-projection.json) · [m4-mixed-projection](evidence/wallet/m4-mixed-projection.json) |
| 1.2 | 通过 | 新配置先只读。核准回执后能签普通付款，取出另一笔完整订单包、提交并确认，已上链那笔的退款单逐字节一致。 | [m4-mixed-projection](evidence/wallet/m4-mixed-projection.json) · [m2-mixed-projection](evidence/wallet/m2-mixed-projection.json) |
| 1.3 | 通过 | 缺原文的锁款无法提取，原资金来源不能再签，未生成新锁款编号。再次导出仍省略原文。 | [m4-mixed-projection](evidence/wallet/m4-mixed-projection.json) · [interruption](evidence/wallet/interruption.json) |
| 1.4 | 通过 | 原设备刷新及重启后能继续，封存后原文和签字均与原始记录一致。 | [m2-mixed-projection](evidence/wallet/m2-mixed-projection.json) · [m4-mixed-projection](evidence/wallet/m4-mixed-projection.json) |
| 1.5 | 通过 | 重跑跨页备份、故障中断和两版旧订单流程。仅更新缺原文的限制和请求新增暂停线的预期。 | [README](evidence/wallet/README.md) · [orders-chrome](evidence/root/orders-chrome.json) · [orders-m4](evidence/root/orders-m4.json) |
| 2.1 | 通过 | 两版快测扩展重跑。第一轮每版 12 个步骤，第二轮混合恢复与中断通过。 | [orders-chrome](evidence/root/orders-chrome.json) · [orders-m4](evidence/root/orders-m4.json) · [README](evidence/wallet/README.md) |
| 2.2 | 没有数据 | 真实封闭网没有独立核实的创世证明。两版均用真实扩展加模拟节点跑完一起签、请求与回填、取包、提交、累计 20,000、提前退款拦截及到期退款。 | [m2-field-check](evidence/wallet/m2-field-check.json) · [m4-field-check](evidence/wallet/m4-field-check.json) |
| 2.3 | 通过 | 错误网络名、错误创世指纹以及身份不符的备份均拒绝。错误构建参数也被拦截。 | [network](evidence/wallet/network.json) · [m4-field-check](evidence/wallet/m4-field-check.json) |
| 2.4 | 通过 | 两版快测与模拟封闭网双向导入均拒绝。 | [m2-field-check](evidence/wallet/m2-field-check.json) · [m4-field-check](evidence/wallet/m4-field-check.json) |
| 3.1 | 通过 | 用第一轮程序建立 4 单，迁移 2 把旧结账锁，迁移签字 0 次。已结账只重放原文，未结束的可结账，重复结账拒绝。 | [migration-final](evidence/seller/verified/migration-final.jsonl) |
| 3.2 | 通过 | 保留记录 4 把锁的最新独立回执，将账本退回 2 把锁时拒绝启动，未签字。 | [migration-final](evidence/seller/verified/migration-final.jsonl) |
| 3.3 | 通过 | 文件损坏、缺锁、摘要或签字不符均停止。外置回执已可见但落盘确认异常时，新账本保持只读。 | [migration-final](evidence/seller/verified/migration-final.jsonl) |
| 3.4 | 通过 | 重跑第二轮账本与回执 4.1–4.5，含中断和回退。 | [receipt-final](evidence/seller/verified/receipt-final.jsonl) |
| 4.1 | 通过 | 预计 508，最早退款 551。逐块对照两版钱包、卖家和提交工具，508–516 放行，517–522 拒绝。 | [m2-fast-check](evidence/wallet/m2-fast-check.json) · [m4-fast-check](evidence/wallet/m4-fast-check.json) · [history-latest](evidence/seller/verified/history-latest.jsonl) |
| 4.2 | 通过 | 508、514、516 入块分别在 513、519、521 满六次确认，均可签第一张累计单。 | [history-latest](evidence/seller/verified/history-latest.jsonl) · [m4-fast-check](evidence/wallet/m4-fast-check.json) |
| 4.3 | 通过 | 已提交的原锁款迟至 517 入块，无新付款单，原编号不变，原退款单在 551 确认。 | [m2-fast-check](evidence/wallet/m2-fast-check.json) · [history-latest](evidence/seller/verified/history-latest.jsonl) |
| 4.4 | 通过 | 卖家启动值 20、本单 30，按 30 判断。双方在 522 暂停，同单换值被拒。 | [history-latest](evidence/seller/verified/history-latest.jsonl) · [m4-fast-check](evidence/wallet/m4-fast-check.json) |
| 4.5 | 通过 | 两轮订单、卖家控制台和网络回归最终通过。首次重启漏报及复核单列在下文。 | [node-latest](evidence/seller/verified/node-latest.jsonl) · [regression-console](evidence/seller/verified/regression-console.jsonl) · [regression-field](evidence/seller/verified/regression-field.jsonl) · [commands](evidence/seller/verified/commands.txt) |
| 5.1 | 通过 | 模拟分支用真实签字，分别识别部分、全额、平分、退款。主单及平分、退款另有快测节点，全额另见原信用联测。 | [projection](evidence/index/projection.log) · [order](evidence/root/order.jsonl) · [pr1-credit](evidence/index/pr1-credit.json) |
| 5.2 | 通过 | 模拟部分结算实收 6,000,000，退 3,992,375。记一笔，承诺不同另标记。真实主单实收 50,000。 | [projection](evidence/index/projection.log) · [order](evidence/root/order.jsonl) |
| 5.3 | 通过 | 卖家再次花掉收款后仍保留原结算分类与唯一信用记录。 | [order](evidence/root/order.jsonl) · [projection](evidence/index/projection.log) |
| 5.4 | 通过 | 模拟同笔锁款改走四条分支，逐次重建相同，拒重复声明。实机撤块和替代链重放另测。 | [projection](evidence/index/projection.log) · [m3-node](evidence/index/m3-node.log) · [pr1-credit](evidence/index/pr1-credit.json) |
| 5.5 | 通过 | 原 27 个单元用例、浏览器工具、三节点联测和双节点信用回归均通过。 | [m3-unit-final](evidence/index/m3-unit-final.log) · [m3-js](evidence/index/m3-js.log) · [m3-node](evidence/index/m3-node.log) · [pr1-credit](evidence/index/pr1-credit.json) |
| 6.1 | 通过 | 已领款再花出，经过 127、128、129 块都保留已收款与再次花出标记。 | [history-latest](evidence/seller/verified/history-latest.jsonl) |
| 6.2 | 通过 | 退款再花出，同样三个高度保留已退款。离线错过首次到账也能回查。 | [history-latest](evidence/seller/verified/history-latest.jsonl) |
| 6.3 | 通过 | 分别撤掉收款块与退款块，同高替换后撤回原结论并提示人工核对，未新签或重发。 | [history-latest](evidence/seller/verified/history-latest.jsonl) |
| 6.4 | 通过 | 历史专项重开账本后结果一致。主单另在新进程验证，首次旧回归异常见下文。 | [history-latest](evidence/seller/verified/history-latest.jsonl) · [order](evidence/root/order.jsonl) · [recheck](evidence/seller/verified/recheck.jsonl) |
| 7.1 | 通过 | 锁 10,000,000、费率 1,000 时，9,992,366–9,992,420 共 55 个整数全部不可签。 | [quotes](evidence/wallet/quotes.json) |
| 7.2 | 通过 | 9 组本金和费率，每套工具 418 次离线试签，成功 43、拒绝 375，两端与报价一致。 | [quotes](evidence/wallet/quotes.json) |
| 7.3 | 通过 | 锁款前展示间隙。输入两端不可签金额时提示 9,992,365 与 9,992,421，未改价、未生成交易。 | [m2-fast-check](evidence/wallet/m2-fast-check.json) · [m4-fast-check](evidence/wallet/m4-fast-check.json) |
| 8.1 | 通过 | 模拟超时空目录显式加入，预检允许同步，未签发矿池就绪凭据。 | [field-final](evidence/root/field-final.txt) |
| 8.2 | 通过 | 模拟首次起链，满 86,400 秒仍无首块，拒绝启动矿池，不转发模板请求。 | [windows](evidence/root/windows.jsonl) · [field-final](evidence/root/field-final.txt) |
| 8.3 | 通过 | 模拟两种启动方式，创世证明不可信或指纹不匹配都拒绝，未来时间仍拒绝。 | [field-final](evidence/root/field-final.txt) |
| 8.4 | 没有数据 | 缺少独立核实的创世证明，未运行真实封闭网加入。模拟同步不证明现场可用。 | [field-final](evidence/root/field-final.txt) · [regression-field](evidence/seller/verified/regression-field.jsonl) |
| 9.1 | 通过 | 新建现场钱包，无签字也能导出有认证的完整初始备份。离线用临时测试身份。 | [field-final](evidence/root/field-final.txt) |
| 9.2 | 通过 | 另一目录恢复地址相同，原机另建副本也先只读，地址或回执错误无法启用。 | [field-final](evidence/root/field-final.txt) |
| 9.3 | 通过 | 核对回执后签第一笔，再导入初始备份拒绝回退。旧的 101 笔恢复回归也通过。 | [field-final](evidence/root/field-final.txt) · [field-regression](evidence/root/field-regression.txt) |
| 9.4 | 通过 | 旧版只有种子的备份仍拒绝。 | [field-final](evidence/root/field-final.txt) · [field-regression](evidence/root/field-regression.txt) |
| 10.1 | 通过 | 售价 9，页面及服务端在签字前拒绝，无弹窗、无上架费。 | [r8-boundary](evidence/index/r8-boundary.json) · [direct](evidence/index/direct.log) |
| 10.2 | 通过 | 售价 10，实机上架、付款、确认与异议流程通过。 | [r8-boundary](evidence/index/r8-boundary.json) · [direct](evidence/index/direct.log) |
| 10.3 | 通过 | 原正常价格两单和大文件案例通过。 | [r8-final](evidence/index/r8-final.json) |
| 11.1 | 通过 | 本金 900,527，付 900,001，费用 526，无找零。选本人另一笔已确认资金写记录。 | [direct](evidence/index/direct.log) · [r8-boundary](evidence/index/r8-boundary.json) |
| 11.2 | 通过 | 无找零且未另选资金时，签字前提示、阻止发单。 | [r8-boundary](evidence/index/r8-boundary.json) · [direct](evidence/index/direct.log) |
| 11.3 | 通过 | 拒绝他人、未确认、未成熟及重复使用付款来源，后两类边界由服务端核对。 | [direct](evidence/index/direct.log) · [r8-boundary](evidence/index/r8-boundary.json) · [说明](evidence/index/说明.md) |
| 11.4 | 通过 | 有正常找零的原订单仍可完成。 | [r8-final](evidence/index/r8-final.json) |
| 12.1 | 通过 | 902,123、902,124、902,132 分别找回 1,589、1,590、1,598。均低于所需 1,599，付款前提示。 | [direct](evidence/index/direct.log) |
| 12.2 | 通过 | 三种不足情形另选本人已确认资金，均完成确认与后续记录。 | [direct](evidence/index/direct.log) |
| 12.3 | 通过 | 902,133 找回 1,599，原流程写完确认后留 10。下一条记录仍要检查资金。 | [direct](evidence/index/direct.log) |
| 12.4 | 通过 | 付款凭证提交中断仍显示已付款，恢复取回原文。两个样例各只付一次。 | [r8-boundary](evidence/index/r8-boundary.json) |
| 13.1 | 通过 | 真实双节点从 110 长到 111，短暂不同步时等待，追平后继续。 | [heads-real](evidence/index/heads-real.log) |
| 13.2 | 通过 | 同步 111 时链长到 112，先保存 111，下一次补 112，与空库相同。 | [heads-real](evidence/index/heads-real.log) |
| 13.3 | 通过 | 同高换块和变短时暂停，索引与重建一致。浏览器另验撤 3 接 4，刷新仍停。 | [heads-real](evidence/index/heads-real.log) · [r8-final](evidence/index/r8-final.json) |
| 13.4 | 通过 | 双节点空订单会话付款尝试为零。真实浏览器两单共两笔付款，回退后重复付款为零。 | [heads-real](evidence/index/heads-real.log) · [r8-final](evidence/index/r8-final.json) |
| 14.1 | 通过 | 先放入一条无关的无效记录，六单仍分别只付一次，拒收总数保留为 1。 | [direct](evidence/index/direct.log) |
| 14.2 | 通过 | 故障注入把本单依赖指向真实被拒记录，暂停，未重发。 | [direct](evidence/index/direct.log) |
| 14.3 | 通过 | 发生回退仍暂停。 | [r8-final](evidence/index/r8-final.json) · [heads-real](evidence/index/heads-real.log) |
| 15.1 | 通过 | 同单先签 20,000 再签 50,000，卖家只收 50,000，费用 7,625，退买家 9,942,375。拒绝再次结账。 | [order](evidence/root/order.jsonl) |
| 15.2 | 通过 | 同一快测节点上两个独立库一致。只有锁款时无收款信用，结算后部分付款只记一笔。 | [order](evidence/root/order.jsonl) |
| 15.3 | 通过 | 花掉收款再出 129 块。新进程重开卖家程序仍已收款。原索引关闭后从空库重建相同。 | [order](evidence/root/order.jsonl) |
| 15.4 | 通过 | 新浏览器配置用完整备份和回执恢复，核对同地址、同锁款编号和同笔订单。 | [order](evidence/root/order.jsonl) |
| 15.5 | 通过 | 两笔对照在快测链用本地工具签字。平分后卖家 4,996,188、买家 4,996,187。退款单买家收 9,992,421，卖家 0。各自只结一次。 | [order](evidence/root/order.jsonl) |
| 15.6 | 通过 | 网页六类受限请求被拒，取不到锁款原文，取消付款不签字。仅覆盖已测入口。 | [order](evidence/root/order.jsonl) |
| 15.7 | 通过 | 已区分真实快测节点、离线、模拟与故障注入。主单用真实扩展和快测节点，真实封闭网没有数据。 | [order](evidence/root/order.jsonl) · [m4-field-check](evidence/wallet/m4-field-check.json) |

## 首次异常、回归与未覆盖范围

1. **卖家重启漏报仍待定位。** 第一轮订单回归第 273 行已核对到账金额和脚本，第 274 行的新进程未返回已收款。当时没有记录实际返回值。原账本停在第 537 块的排队状态，原节点只读复核显示第 538 块已收，未写账、未重发。原样三轮和带诊断一轮均通过。遇此情况应保留现场，核对原交易编号、所在块和接收方，禁止补签或再付。另一个离线错过退款回查的集合类型错误已经修复并复测。[首次输出](evidence/seller/verified/regression-node.jsonl) · [同目录复核](evidence/seller/verified/recheck.jsonl) · [异常、命令与各次复验](evidence/seller/verified/commands.txt) · [回查首次记录](evidence/seller/history.jsonl)
2. **浏览器等待。** M4 首次导入退款等待 12 秒超时，具体原因没有数据。排查发现诊断用的字符串轮询被扩展安全策略拦截，改为等待页面出现明确结果，保留原安全策略。两次独立复验通过。两次直付附加样本在连接阶段停止，分别出现等待超时和浏览器地址错误，都还未付款。调整合成块时间、待本机回环端口压力缓解后，用新配置复测通过。端口情况与地址错误的因果关系没有数据。[钱包记录](evidence/wallet/README.md) · [首次连接](evidence/index/r8-failed-connect.jsonl) · [再次连接](evidence/index/r8-failed-navigation.jsonl) · [复验说明](evidence/index/说明.md)
3. **命令准备。** 信用测试首次从错误目录发现用例，包相对导入失败，改从仓库根目录执行后 27 项通过。原生检查首次环境缺少构建工具搜索路径，补入本机已有工具路径后通过。未下载依赖、未改节点。[首次日志](evidence/index/m3-python.log) · [最终日志](evidence/index/m3-unit-final.log) · [原生检查](evidence/peer/checks.jsonl)
4. **其他前两轮回归。** 两套签单工具核对 5 组一致订单，每端拒绝 24 个无效计划和 63 个过小输出。第二轮接受 3、拒绝 21。启动、对时和身份 43 项，现场旧备份 7 项、通道配置 1 项、启动窗口 7 例、真实本机网关关闭检查均通过。[一轮工具](evidence/root/sdk1.json) · [二轮工具](evidence/root/sdk2.json) · [启动](evidence/root/ops-regression.txt) · [备份](evidence/root/field-regression.txt) · [通道](evidence/root/channel.txt) · [网关](evidence/root/exercise.jsonl)
5. **节点原规则回归。** 复用既有快测程序，分开验证普通 1,024 和压力链 8,336 次上限、三轮压力样本、网络隔离和第二轮接入检查。本机适配器不能证明现场网络能防地址冒用。原有真实封闭网和实际局域网地址冒用两项仍没有数据。[两版限制、三次样本及接入证据](evidence/peer)
6. **大文件。** 最终首单合成文件 37,748,873 字节，上架弹窗前处理 10,626 毫秒，弹窗等待 19 毫秒。付款前验包 1,177 毫秒，付款请求前 135 毫秒，弹窗等待 11 毫秒。篡改样本没有付款，正确文件下载指纹相符。两单共两次付款，五次签字后中断均按原文恢复。时长只代表本次观察。[浏览器事件](evidence/index/r8-final.json) · [传输核对](evidence/index/transfer.log) · [中断负例](evidence/index/recovery.log)

## 仍然需要人工把关的风险

以下每组**需独立专家审查**，本次自测没有替代外部审查。

- **1、2、9** 核查未封存原文隔离、密钥和历史保护、回执独立性、旧备份兼容及网络与创世绑定。全新设备无法自行证明所持回执是最新一份。原设备一旦丢失，缺原文订单必须人工核账。
- **3、4、6、7** 复核账本迁移、结账唯一性、收款撤回、手续费和暂停线。第一轮旧账本无可靠结账先后，按锁款交易号排序编号，不恢复真实时间顺序。卖家账本与外置回执一起回退无法自动识别。旧请求缺暂停线按 30。该值随单传递、落账后固定，未写入链上签名，首次交接须另核对。默认余量 6、暂停线 30 仍可配置。
- **5、13、14** 复核锁款来源、收款脚本、实际净额、重复声明、身份和回退。保留旧索引，另建空库从完整节点重建。累计付款若与平分的输出顺序、金额完全一样，链上无法区分意图，按平分处理，不计付款信用。
- **8** 复核创世独立证明、对时、首块时限、加入后禁挖与对端限制。同步检查完成后仍须与既有节点独立核对。地址名单无法证明设备身份。
- **10、11、12、15** 复核价格和费用边界、资金归属、签字授权、结账、退款及中断后原文恢复。另选资金只保证当前所需的下一条记录，之后仍须逐次检查。直付演示的取回能力依赖当前本地服务与浏览器资料。主单两索引共用一个节点，独立双节点另测。对照分账仅测现有平分规则，其他比例没有数据。
- **前两轮相关回归** 验签、防拥堵与接入上限仍需独立专家审查。跨机器、真实矿机、独立万条性能基准和现场全网重启没有数据。本轮没有执行部署或现场演练。

## 技术附录

### 恢复参数与环境边界

[通用参数注册和读取](../../../src/init.cpp) 第 1042、3209 行使用 `-maxtipage=<秒数>`，[默认值](../../../src/validation.h) 第 188 行为 86,400 秒。在允许该参数的模式下，运维可在恢复时临时放宽，追上后还原。但[隔离启动检查](../../../src/bitcoind.cpp) 第 58–68 行的 `ConfigureIsolatedPQ` 没有允许这个参数。**当前 `-xchainpq=1` 模式会拒绝它，不能当作可用恢复办法。** 全网长停后可能仍处于初始同步、无法取模板，属于推断。提示词第八节仅在[重启说明](../../../xchain/review1/ops/README.md)补充参数、局限和演练清单，没有改变节点代码和默认值。第 8 项的 `--join-existing` 仅用于加入已有链，不能解决全网停机。

本轮测试限本机回环和隔离测试币，未连公网业务服务器、公共链、主网或 `67.21.76.232`。除授权的 GitHub 仓库操作外，不涉及对外联调、发布或部署。未用真实钥匙和资金，未更改 `src/`、节点底层、共识上限、原 RC2、旧钱包仓库或其他分支。未运行 `gen.py`、`gen_l2.py`、`update_index.py`。自启测试进程已退出，核查临时目录没有节点凭据和进程号文件，39566、39567、39568、39672、39673、39772、39100 均无监听。测试浏览器资料、账本、节点目录和临时构建未纳入提交。

- 原程序 SHA-256 为 `2cd254f8bf681171d3590d788db1535995220fcac6f0849b38552a833e97ffd2`，快测程序为 `d4e67092f01f56296a6ee8f8ed47aede19aa367c9edfad4329ad4de6d276313d`。回归复用已核对的本机编译产物。
- 快测网为 `xchain-pq-fast-v4`。涉及 `xchain-pq-v4` 的模拟环境使用合成指纹和本地响应，禁止把合成指纹用于现场。

### 复测命令索引

| 编号 | 命令、输入和证据 |
| --- | --- |
| 1、2、4、7 | [两版扩展与报价完整命令](../../../xchain/review3/wallet/README.md)及[第一、二轮买家回归](evidence/wallet/README.md)。真实快测与模拟封闭网分开构建和运行。 |
| 3、4、6 | [旧账本迁移、逐高度、历史和回执回归](evidence/seller/verified/commands.txt)，操作见[卖家手册](../../../xchain/review1/orders/README.md)。首次漏报的附加诊断脚本只在本机临时区，公开证据含结果。 |
| 5、10–14 | [信用索引、边界及真实双节点和浏览器复测](../../../xchain/review3/index/README.md)，另见[原始和复验结果说明](evidence/index/说明.md)。 |
| 8、9、15 及其他回归 | [启动、备份、订单联测、两轮工具与节点回归的命令](../../../xchain/review3/README.md)。主单执行 `python3 -B -m xchain.review3.joint.order`，逐笔核对[实现](../../../xchain/review3/joint/order.py)。 |

### 文件分组

相对仓库根目录，花括号列出同目录文件。完整路径与 SHA-256 见[清单](SHA256SUMS)。

- **买家、恢复、选网、报价**　`xchain/pr1/wallet/{checkpoint,journal,orders,signer,storage,order-popup}.mjs`、`guard.py`，`xchain/m2/wallet/{wallet.html,wallet.mjs,build.mjs,build-network.mjs}`、`xchain/m4/wallet/build.mjs`，`xchain/m2/sdk/{__init__.py,sdk.py,sdk.mjs}`，`xchain/review2/buyer/{browser.py,interruption.mjs}`，`xchain/review3/wallet/{browser.py,network.py,quotes.py,quotes.mjs}` 及对应说明。
- **卖家、迁移、时间、历史**　`xchain/review1/orders/{__main__,ledger,migrate,window,history,seller}.py`，`xchain/review1/wallet/{relay,seller_console,test_console}.py`，`xchain/review2/field/check.py`，`xchain/review3/seller/{check_history,check_migration}.py` 及订单手册。
- **信用、直付**　`xchain/m3/{chain,credit,index,sdk}.py`、`INDEX.md`、`CREDIT.md`，`xchain/m4/r8/{index.html,session.py,src/app.js}`，`xchain/review3/index/{test_projection,test_heads,heads,direct,browser}.py` 及说明。
- **启动、现场**　`xchain/round4/{field,backup}.py`、`xchain/review1/ops/start.py`、`xchain/round3/field/wallet.py`、`xchain/round6/backup.py`、`xchain/review3/ops/test_field.py` 及相应运维与恢复说明。
- **联测**　`xchain/review3/joint/order.py`、`xchain/review1/wallet/acceptance.py` 及两处使用说明。

### 新增提交

1. [693d93ea17c46d7690da90e0672dadd45d3367cf](https://github.com/cokechen1108-source/xchain-bsv/commit/693d93ea17c46d7690da90e0672dadd45d3367cf) 区分已有链同步与首次起链，支持现场钱包认证零记录备份
2. [22cb2452e767052eafb88403ac9d9e8504ba0ace](https://github.com/cokechen1108-source/xchain-bsv/commit/22cb2452e767052eafb88403ac9d9e8504ba0ace) 迁移第一轮卖家账本，按订单校验签字窗口并核对结算历史
3. [42aa540d2a5881c73c40b0869d599a453b353df6](https://github.com/cokechen1108-source/xchain-bsv/commit/42aa540d2a5881c73c40b0869d599a453b353df6) 按共签实际去向记录净额，核实活动链并随分叉重建信用索引
4. [86dc18664a85be11fc97869d05f9e05955d72b60](https://github.com/cokechen1108-source/xchain-bsv/commit/86dc18664a85be11fc97869d05f9e05955d72b60) 直付签字前核对报价和记录资金，按本单依赖与双节点进度决定暂停
5. [a3cfd493beffeb420b81e65a0a87cf0a3db21f3f](https://github.com/cokechen1108-source/xchain-bsv/commit/a3cfd493beffeb420b81e65a0a87cf0a3db21f3f) 按订单限制缺原文的恢复副本，固定网络身份、暂停线和可签金额范围
6. [0039cb4c7374486e9e903c4e5e934bf91606ddcd](https://github.com/cokechen1108-source/xchain-bsv/commit/0039cb4c7374486e9e903c4e5e934bf91606ddcd) 串联买家订单、卖家单次结账、双索引和换机恢复，补齐操作及复验说明
7. 归档第三轮 63 条验收、测试证据与中文报告。该笔提交即本轮结束提交，包含当前报告，使用以下命令读取完整提交号和说明，避免把提交自身的哈希写回同一提交。

```sh
git log -1 --diff-filter=A --format='%H %s' -- 'doc/xchain/PR1-第三轮十五项修复-20261230/README.md'
python3 -B 'doc/xchain/PR1-第三轮十五项修复-20261230/verify.py'
shasum -a 256 -c 'doc/xchain/PR1-第三轮十五项修复-20261230/SHA256SUMS'
```

校验工具离线检查文件指纹、编号、关键金额和状态，不会启动节点或重新执行实测。
