# xChain BSV 第二轮低风险修复与验收报告

2026-12-30 · [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1) · **私链未验收，禁止合并**

## 给负责人的结论

五项修改已写入本轮代码。27 条逐项核查，**25 条通过本机验收，0 条失败，2 条没有数据**。其中 4.5 的通过仅表示复现了已知限制。不能据此使用真实资金。

- **封闭网还没有跑通整套订单。** 本机缺少经独立核实的创世证明，节点按设计拒绝启动。封闭网软件流程用模拟节点核对，真正出块、进池和到账只在本机快测网验证。真实局域网地址冒用也没有数据。
- **买家要保留原设备。** 退款未封存时，新备份不再携带该笔锁款原文和签字。即使只有一笔缺原文，换机恢复后整个钱包只读。已封存的订单包和退款单应逐笔另存。所有订单封存后，重新下载完整备份和配对回执，分开保管。
- **卖家要单独保管最新结账回执。** 保留最新回执时，把整个账本恢复到结账之前会被拦住。若回执也一起回退，实测仍能看到旧金额 20,000，而最新金额为 50,000。测试只读到旧额就停止，没有再次签字。卖家只能保留一个可签字实例，严禁整套回退或复制成两个实例。
- **提前发出不等于保证到账。** 复测中出现卖家原单重启后丢失、买家退款先入块的情况。结账回执记录一次签字机会已占用，到账仍要查链上结果。

## 改了什么

| 问题 | 改动和理由 | 日常使用影响 |
|---|---|---|
| 1 卖家和买家的提交工具只认快测网 | 支持指定的封闭网，同时核对所选网络、节点创世指纹、账本身份及本机凭据，防止串链。 | 卖家仍在自己电脑运行，不开服务端口。封闭网必须有独立核实的创世指纹。并未把快测浏览器扩展改成封闭网钱包。 |
| 2 退款单还没存好，买家可从备份拿出锁款 | 选用导出时移除原文及签字的方案。原机保留首次签字的加密记录，下载副本从首个隐藏位置起重建加密历史，回执对应本次下载。这样能保留防重签记录。 | 缺原文的副本只读，输入正确回执也不能恢复签字。混合备份中其他已封存但未广播的订单包同样无法取回。已确认且未花费的锁款可单独取回完整退款单。 |
| 3 同一网段内未点名的机器也能接入 | 原来按网段筛选，现在同时要求列出允许的具体地址，入站和主动连接都核对。限速仍按来源计算。 | 双端都须配置对端。未点名的连接在协议握手前关闭。超额只拒收当笔，区块验证不受影响。 |
| 4 整套卖家账本回退后可能再签 | 初始化时在账本外建立零次回执。每次结账先写不可重复占用的锁和累计回执，落盘回读成功才允许补签。启动、写入、恢复、监控时重复核对。 | 缺失、过旧、被改或不匹配时拒绝操作，保留原件人工核账。第一轮旧账本缺少身份和回执，拒绝自动升级，不补造回执。 |
| 5 退款单被改却提示收款错误 | 将交易版本、输入标记和高度问题单独提示，保留金额错误提示。 | 仅改错误分类。样例中新旧版本的接受和拒绝结果一致。 |

## 验收清单

每行最后一列链接到本轮证据。按编号查下方复验命令。金额用最小单位，区块数字均为测试链高度。“通过”以本机实测范围为限，模拟、原生组件和节点实测分别标明。

| 编号 | 结果 | 核查内容与实测结论 | 证据 |
|---|---|---|---|
| 1.1 | 通过 | 快测网重跑第一轮卖家订单、控制台和两版浏览器。12 笔锁款确认，两个浏览器各记录 12 项，均按预期完成。 | [卖家](evidence/seller/check_node.jsonl) · [钱包一](evidence/wallet/orders-chrome.json) · [钱包二](evidence/wallet/orders-m4.json) |
| 1.2 | 没有数据 | 真封闭网节点因缺少有效创世证明退出，退出码 1。另用模拟节点走过初始化、签退款、累计收单、冻结、结账、提前发出、原样重发、提交锁款和到期退款。不能算封闭网实测通过。 | [启动与模拟分列](evidence/field/networks.jsonl) |
| 1.3 | 通过 | 网络名或创世指纹不符时，卖家后台、控制台、买家提交工具和账本均拒绝。另测缺失、格式错、全零、超过目标及运行中凭据变化。 | [身份](evidence/field/networks.jsonl) |
| 1.4 | 通过 | 拒绝压测网、未知网及封闭网与压测网混用。 | [拒绝记录](evidence/field/networks.jsonl) |
| 1.5 | 通过 | 在真实快测节点上运行卖家监控，拦截并统计套接字操作，绑定和监听调用均为 0。买家本机只读查询代理与卖家后台分别运行。 | [监控](evidence/field/networks.jsonl) |
| 2.1 | 通过 | 两版实际下载并独立解密，五份备份分别隐藏 1、2、2、1、0 笔锁款。未封存原文和签字均省去，封存后与原件一致。 | [钱包一](evidence/buyer/m2-mixed-projection.json) · [钱包二](evidence/buyer/m4-mixed-projection.json) |
| 2.2 | 通过 | 新环境及重启后只读，正确回执也不能重启签字，新增锁款为 0。混合备份中锁款上链后可原样取回已保存的退款。 | [恢复](evidence/buyer/m2-mixed-projection.json) |
| 2.3 | 通过 | 原设备刷新、重启后仍使用首次签好的原文和签字。另模拟退款请求和封存写入失败，跨页导出及回读正确。 | [浏览器](evidence/buyer/m4-mixed-projection.json) · [写入中断](evidence/buyer/interruption.json) |
| 2.4 | 通过 | 退款封存后导出完整订单包，提交原锁款并在高度 507 查到共同输出。 | [原文和入块](evidence/buyer/m2-mixed-projection.json) |
| 2.5 | 通过 | 以第一轮扩展生成的旧备份恢复，重新导出后按新规则过滤。错误序号、指纹及篡改历史被拒，正确回执与实际下载匹配。 | [旧版](evidence/buyer/m4-mixed-projection.json) · [历史兼容](evidence/buyer/legacy-workers.json) |
| 2.6 | 通过 | 复跑原浏览器 20 个事件、另一版模拟后台 125 条拒绝、两版订单、备份兼容及写入故障。 | [浏览器](evidence/buyer/m2-browser.json) · [后台](evidence/buyer/m4-worker.json) · [故障](evidence/wallet/faults.json) · [恢复](evidence/wallet/round6.txt) |
| 3.1 | 通过 | 本机真实连接先过生产准入代码，测试程序原样转交快测节点，完成握手，1 笔测试币交易入池，惩罚分 0。封闭网整机没有数据。 | [联合连接](evidence/peer/joint.jsonl) |
| 3.2 | 通过 | 同网段未点名来源在握手前关闭，后端连接数与池内交易数均为 0。另测空名单、地址越界、重复及未授权主动连接。 | [拒绝](evidence/peer/joint.jsonl) · [参数](evidence/peer/peer.jsonl) |
| 3.3 | 通过 | 本机分项验证。真实同来源两条连接共享额度，超额被拒，补足后可再发。原生单签和共签测试中第一来源受限、第二来源可验签。真实双来源网络并发没有数据。 | [两来源](evidence/peer/checks.jsonl) · [真实连接](evidence/peer/pressure-1.jsonl) |
| 3.4 | 通过 | 新旧节点都接受单笔 128 次、普通块 1,024 次和压测块 8,336 次，各多一次均拒绝，对照块指纹相同。 | [普通](evidence/peer/limits-0.jsonl) · [压测](evidence/peer/limits-1.jsonl) |
| 3.5 | 通过 | 被交易池限速拒收的有效交易随后随块通过。三轮均无新增惩罚分或封禁，本机提交仍可用。 | [入块及本机提交](evidence/peer/pressure-2.jsonl) |
| 3.6 | 没有数据 | 未在真实局域网执行地址冒用。地址名单不能证明设备身份，不能排除已登记地址被占用。 | [实测范围](evidence/peer/build.json) |
| 3.7 | 通过 | 重跑三轮各 64 笔。不限速对照均接收 64 笔，新版默认分别限速 62、61、61 笔。另测自定速率、参数拒绝和隔离重启。 | [一](evidence/peer/pressure-1.jsonl) · [二](evidence/peer/pressure-2.jsonl) · [三](evidence/peer/pressure-3.jsonl) · [隔离](evidence/peer/isolation.jsonl) |
| 4.1 | 通过 | 先写独立回执再签字，首次结账只签一次，重启读回原单。第二次结账计数达到 2，早期记录损坏仍可识别。 | [回执](evidence/seller/check_receipt.jsonl) |
| 4.2 | 通过 | 单独恢复旧订单，或同时恢复订单与对应摘要，均拒绝，新增签字 0。 | [单笔回退](evidence/seller/check_receipt.jsonl) |
| 4.3 | 通过 | 整个账本回到结账前，保留最新独立回执。重启、运行中的写入、自动结账和监控均停止，新增签字 0。 | [整账回退](evidence/seller/check_receipt.jsonl) |
| 4.4 | 通过 | 未提供、丢失、过旧、损坏或结账中被替换的回执均拒绝。写回执失败保留锁，没有新增签字或广播。 | [故障](evidence/seller/check_receipt.jsonl) |
| 4.5 | 通过 | **仅验证已知限制。** 回执和账本一起回退时未识别，旧额 20,000 再次可见。未再次签字，风险未消除。 | [共同回退](evidence/seller/check_receipt.jsonl) |
| 4.6 | 通过 | 第一轮卖家整套回归通过。控制台指定旧额 20,000 对应的订单，实际按已验收最高额 50,000 收款，重复结账被拒。 | [订单](evidence/seller/check_node.jsonl) · [控制台](evidence/seller/test_console.json) |
| 5.1 | 通过 | 改版本、输入标记、写入高度、预计高度或余量，提示“版本、输入标记或高度不匹配”。 | [逐例结果](evidence/sdk/comparison.json) |
| 5.2 | 通过 | 改有效收款地址、金额或费率后仍提示“收款、找零或手续费错误”。过小金额沿用原有专门提示。 | [逐例结果](evidence/sdk/comparison.json) |
| 5.3 | 通过 | 同一批 24 例，新旧 Python 版和浏览器版均接受 3 例、拒绝 21 例。另测 5 组订单和 6 组原有交易互通。 | [对照](evidence/sdk/comparison.json) · [订单](evidence/sdk/round1.json) · [互通](evidence/sdk/interop.json) |

## 第一轮回归和复测经过

| 第一轮范围 | 本轮重新验证的内容 | 证据 |
|---|---|---|
| 第 1 项 | 限速、补足后再提交、同地址共享和区块边界。压力对照使用第一轮保存的限速前程序，正式复验用本轮独立编译的节点。 | [构建指纹](evidence/peer/build.json) · [命令](evidence/peer/commands.md) |
| 第 2 至 4 项 | 退款写入 566、567 时，同高度候选块拒绝，分别在 567、568 确认。并发结账 2 次请求只签 1 次。交易池清空后原样重发，538 确认。自动结账 560 发出、561 确认。断线错过截止线会警告。 | [完整快测记录](evidence/seller/check_node.jsonl) · [控制台](evidence/seller/test_console.json) |
| 第 5 至 7 项 | 两套开发工具各拒绝 24 组异常计划和 63 组过小金额。两版真实浏览器分别在 508、509 锁款，已签退款均在 551 退给买家，迟到一块没有重签或顺延。另测旧备份、只读恢复和写入故障。 | [开发工具](evidence/sdk/round1.json) · [两版钱包](evidence/wallet/) · [备份](evidence/buyer/) |
| 第 8 至 9 项 | 启动器 9 项、既有 34 项、7 组时间边界、通道配置解析和回环网关演练通过。停机时凭据移除，4 个测试端口关闭。 | [启动](evidence/peer/start.txt) · [既有用例](evidence/ops/regression.txt) · [时间](evidence/ops/windows.jsonl) · [配置](evidence/ops/channel.txt) · [回环](evidence/ops/exercise.jsonl) |

初次沙箱内启动浏览器受限，使用获准的临时独立配置重测通过。新增的第二台机器启动参数用例初次触发离线测试的禁用套接字断言，改为仅模拟端口关闭检查后重新验证全部 9 项。未放宽正式启动条件。最早的浏览器回归发生在 Python 报错修正之前，最终重新构建两版扩展并复跑订单与原浏览器测试，收录最终记录。

第一轮已有的实测缺口仍保留。真实双来源同时连接、跨系统账号读取隔离、真实隧道均没有数据。本轮没有把第一轮 48 条重新认定为全部通过。

## 剩余风险与独立审查清单

以下五项均**需独立专家审查**。本机测试结果不能替代独立审查。

1. **创世身份和资金归属**　检查指纹独立来源、专用低权限账号、节点凭据变化、三方网络绑定和跨链误用。获得有效创世证明后再验封闭网全流程。没有降低难度、代填证明或跳过创世检查。
2. **买家钥匙、签字和退款**　复核首次一次确认授权两笔关联交易、未封存记录过滤、跨页摘要、最新回执、混合备份和异常中断。旧版已下载文件仍可能有锁款原文。持有密码者仍可能自行读取原机存储或在钱包外使用备份中的加密种子。只读保护限于本钱包。
3. **对端准入和防拥堵**　复核入站筛选位置、出站地址、额度归属、误伤和恢复。能占用已登记地址并完成握手的机器仍可能消耗他人额度。拥有多个已登记地址也可能获得多份额度。真实设备归属和局域网防冒用措施尚待核验。
4. **卖家资金与补签**　复核最高金额选择、并发互斥、锁与回执的写盘顺序、崩溃恢复、回执保管和签字实例唯一性。真实断电、独立物理盘故障及硬件防回滚没有数据。真实资金前须评估硬件防回滚。
5. **交易脚本和验单提示**　复核两套工具的版本、输入标记、高度、余量、金额和手续费边界。对照样例证明本批判定一致，未覆盖所有可能输入。

本轮仅在本机隔离环境用临时测试身份和测试币。节点、浏览器验收及联调程序未接入公网、真实私链、主网或 `67.21.76.232`。唯一外部仓库操作为用户授权的 GitHub 版本核对与推送。未部署，未使用真实钥匙或资金，未动 RC2 或旧钱包仓库，未改变共识、验签上限、奖励成熟期或出块参数。未运行历史生成脚本。未执行跨机、真实矿机或 Linux 实测。未评论、合并或转正草稿。收尾时本轮测试进程、遗留节点凭据及进程号文件均为 0。

## 附录一　代码和操作入口

以下路径相对于仓库根目录。[逐文件指纹](SHA256SUMS)覆盖 43 个变更文件、34 份证据、本报告与[离线校验脚本](verify.py)。

| 项目 | 修改范围 |
|---|---|
| 1 | `xchain/review1/orders/{network.py,__main__.py,seller.py,ledger.py,README.md}`、`xchain/review1/wallet/{seller_console.py,relay.py,README.md}`、[网络测试](../../../xchain/review2/field/check.py)。默认 `xchain-pq-fast-v4`。显式 `--network xchain-pq-v4` 要求 `XCHAIN_FIELD_GENESIS`，本机凭据沿用现场专用账号限制。 |
| 2 | `xchain/pr1/wallet/{checkpoint,journal,orders,signer,storage}.mjs` 及手册、`xchain/m2/wallet/{wallet.html,wallet.mjs,README.md}`、M4 手册、[恢复规程](../../../xchain/round6/backup.md)及[两版测试](../../../xchain/review2/buyer/)。 |
| 3 | `src/{bitcoind.cpp,net/net.cpp,net/pq_peer_admission.h,CMakeLists.txt,Makefile.am}`、`xchain/review1/ops/{start.py,test_start.py,README.md}`、[现场手册](../../../xchain/round3/field/README.md)及[准入测试](../../../xchain/review2/peer/)。`-pqlan` 须配 `-pqpeer`。未改 `src/validation.cpp` 或限速计费表。 |
| 4 | `xchain/review1/orders/{ledger.py,seller.py,__main__.py,check_node.py,README.md}`、`xchain/review1/wallet/{seller_console.py,test_console.py,acceptance.py}`、[回执测试](../../../xchain/review2/seller/check_receipt.py)。卖家必须提供账本外的 `--receipt`，与买家钱包的下载回执分开。 |
| 5 | `xchain/m2/sdk/sdk.py` 和 [Python、浏览器对照用例](../../../xchain/review2/sdk/)。浏览器开发包沿用原实现。 |

## 附录二　复验命令

本次为 macOS ARM64、Apple Clang 21、Node 22、Python 3.9、Chrome for Testing 148。使用本机已有依赖，所有命令在仓库根目录执行。下列路径变量应指向全新测试目录。不得把旧账本、真实凭据、浏览器用户目录或真实节点用于复验。使用固定回环端口的脚本顺序运行。

- 1.1、4.1 至 4.6 按[卖家复验命令](evidence/seller/commands.md)运行。1.2 至 1.5 另执行下方第一条模块测试。该模块使用合成指纹验证拒绝路径，不会生成有效创世证明。
- 2.1 至 2.6 按[备份专项](../../../xchain/review2/buyer/README.md)运行。1.1 和 2.6 另按[两版订单联合复验](../../../xchain/review1/wallet/README.md)运行，包含控制台与中断测试。
- 3.1 至 3.5、3.7 按[构建、准入、压力及验签命令](evidence/peer/commands.md)执行。3.6 未在现场执行。测试适配程序只原样传递已经准入的本机连接，未修改快测节点限制。
- 5.1 至 5.3、旧备份与启动回归按下方命令执行。`DAEMON` 指向本轮节点，`NODE_MODULES`、`XCHAIN_DEPS` 指向本地依赖，`SCRATCH` 指向私有临时父目录。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export DAEMON NODE_MODULES NODE_PATH="$NODE_MODULES" XCHAIN_DEPS
export S="$(mktemp -d "$SCRATCH/review2-XXXXXXXX")"
export TMPDIR="$S/tmp"
mkdir -p "$TMPDIR" "$S/ops"
python3 -B -m xchain.review2.field.check
git show fbb1a415a004788fd7bb80fa9aef4b8decfd9376:xchain/m2/sdk/sdk.py > "$S/before.py"
BASE_SDK="$S/before.py" python3 -B -m xchain.review2.sdk.check
python3 -B -m xchain.review1.orders.check_sdk
python3 -B xchain/m2/sdk/check_interop.py --scratch "$S"
export XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)"
python3 -B -m unittest -v xchain.round6.backup_test
python3 -B -m unittest -v xchain.round3.test_genesis xchain.round4.field_tests xchain.round5.clock_tests xchain.round5.identity_tests xchain.round6.time_tests xchain.round3.field.test_field.OfflineTests.test_stratum_loopback_mock_rpc_and_journal
python3 -B -m xchain.round6.pool_window
unset XCHAIN_FIELD_GENESIS
python3 -B -m xchain.review1.ops.test_channel
python3 -B -m xchain.review1.ops.exercise --daemon "$DAEMON" --scratch "$S/ops"
python3 -B doc/xchain/PR1-第二轮低风险修复-20261230/verify.py
```

校验脚本仅复核已归档数据和摘要，不启动节点、不重新执行验收。请在本报告所对应的提交上校验。证据保留测试交易号、公开指纹和结果，不含签字原文、密钥、口令、浏览器目录或节点数据库。

## 附录三　版本和提交

分支 `dev/minimal-pq-bsv`。开始时拉取并核对本机、远端分支及草稿头，均为 `fbb1a415a004788fd7bb80fa9aef4b8decfd9376`，与任务基准相同。结束时测试代码版本为 `62f268dca8ef388af5f9bc19a2aaa9ecf1336663`。其后的归档提交只增加报告、校验和证据。

| 提交 | 说明 |
|---|---|
| [23a12ba3026981b31857d14129e3d925a4b24fc8](https://github.com/cokechen1108-source/xchain-bsv/commit/23a12ba3026981b31857d14129e3d925a4b24fc8) | 订单工具兼容本机快测与封闭网，固定网络和创世身份并沿用现场凭据检查 |
| [917684d2072155660c950041568c53e72ed13f08](https://github.com/cokechen1108-source/xchain-bsv/commit/917684d2072155660c950041568c53e72ed13f08) | 区分退款计划字段与金额错误，逐例对照旧版及浏览器验单结果 |
| [1c118570517a88927681e0560900cb64a593d550](https://github.com/cokechen1108-source/xchain-bsv/commit/1c118570517a88927681e0560900cb64a593d550) | 结账补签前写入账本外独立回执，启动、恢复和监控逐次核对 |
| [0914cd956850be30f8ad4449f3a55f924740ae8b](https://github.com/cokechen1108-source/xchain-bsv/commit/0914cd956850be30f8ad4449f3a55f924740ae8b) | 封闭网按地址逐个核准对端，复验回环接入、限速和区块边界 |
| [cfde30df3c223519de15214f6ec8a035daa49d38](https://github.com/cokechen1108-source/xchain-bsv/commit/cfde30df3c223519de15214f6ec8a035daa49d38) | 补测订单网络隔离、回执与本机监听，区分封闭网模拟和节点实测 |
| [62f268dca8ef388af5f9bc19a2aaa9ecf1336663](https://github.com/cokechen1108-source/xchain-bsv/commit/62f268dca8ef388af5f9bc19a2aaa9ecf1336663) | 退款封存前备份移除锁款原文及签字，缺原文恢复只读并核对下载回执 |
| 本报告首次加入的提交 | 归档第二轮五项修复的 27 条验收、第一轮回归及中文报告 |

归档提交号由 Git 写入文件后确定。可在仓库执行以下命令核对本次结束提交，不随后续分支移动而改变。

```sh
git log -1 --diff-filter=A --format='%H %s' -- doc/xchain/PR1-第二轮低风险修复-20261230/README.md
```

**私链未验收，禁止合并。**
