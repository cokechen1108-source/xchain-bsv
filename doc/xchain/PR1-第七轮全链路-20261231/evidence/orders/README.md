# 第七轮第一段补充验收　订单、共签锁款与应用同事的离线复现

**私链未验收，禁止合并。资金、钥匙、签字、交易脚本、防拥堵上限、创世身份均需独立专家审查。**

本轮从 `6a306ad` 继续。在本机隔离快测链、临时测试身份和模拟环境复测。真实封闭网、跨机器、真实矿机及生产资金均没有数据。本组没有改节点、共识、磁盘账本格式、历史脚本或历史验收记录。测试节点已停止。订单数据见 [orders.json](orders.json)，应用同事的九条命令及现行对照见 [application.json](application.json)。

## 买卖双方需要知道的结果

| 编号 | 结论 | 实测依据与边界 |
|---|---|---|
| F-07 | 复测通过 | 钱包先保存锁款，只交给对方退款签字请求。卖家签字缺失、锁款交易被另一次有效签字替换、退款条件被改动等 8 类不合格材料，转发端均未提交。退款写入失败时仍不能取出锁款，恢复后使用原文。快测链 12 笔先保存退款再提交锁款。 |
| F-08 | 复测通过 | 逐项核对交易第 1 版、最早退款高度、输入非终结标记、买家及收款去向、费率与实际费用。钱包 8 组各拒绝 11 种错误。快测链两笔退款提前一块都被拒绝，到 567、568 分别确认。刻意使用终结标记的对照交易在 531 已能提前入块，说明工具端校验不能省。 |
| F-09 | 复测通过，仍会抢块 | 领取截止取锁款高度加 31 与最早退款高度减 6 中较小者。满 6 次确认才可交付，暂停线可能更早生效。快测链锁款 530，自动领取 560 发出、561 确认。重启丢失待打包记录后，无钥匙监控按原文重发，未重签。卖家掉线至 562 才恢复，记录逾期并在 563 确认。另一笔重启后买家退款先入块，567 确认退款，卖家停止重发。提前发出不能保证到账。 |
| F-10 | 补修并复测通过，有恢复边界 | 原有并发结账两次请求只签一次，金额 6,000,000。补测发现尚未结账时，若订单和内部校验记录同时退回 20,000，同一程序见过 50,000 仍能收下 30,000。现由同一卖家实例在写锁内记住未结账的最高额。修后拒绝该次收单、冻结、结账及自动处理，未签字、未发送。恢复正确记录后可按 50,000 结账。 |
| F-22 | 本机模拟通过 | 模拟封闭网的订单、签好退款再放锁款、提前领取、重启重发、退款等流程。错误网络、错误创世身份和更换过的凭据均被拒绝。模拟身份仅交给本机测试替身。真实封闭网下整套流程没有数据。 |
| F-25 | 单独退回已结账账本被拦，整套回退仍无法识别 | 独立回执保存着新记录时，旧账本在运行中、重启后、自动结账时都被拒绝。回执写入中断时不签字、不广播。把账本和回执一起恢复到此前状态，旧额 20,000 仍可见，仅做只读核对，未再次签字。 |

**恢复时仍须人工核对。** 外置回执只记录已占用的结账锁。F-10 的新增保护只适用于同一卖家实例已经见过的金额。未结账订单和内部校验记录一起回退后，新开的只读实例实测只能看到 20,000，无法发现曾收过 50,000。另一实例未见过最新收单也没有该保护。恢复签字前须核对独立留存的最高额、付款单和链上状态。另存回执与账本必须分开保管。

## 应用同事提供的九条命令

原始材料在 `~/Downloads/xChain-fbb1a41-评审与复现实验/REPRODUCE.md`，两份脚本与说明文件的指纹已核对。原包指定的版本为 `fbb1a415a004788fd7bb80fa9aef4b8decfd9376`。以下结果来自第七轮工作树，逐条运行。**原命令 6 项通过，3 项未通过，按原命令全部通过的要求仍未满足。** 失败项同时做了原版对照和当前适配复验，未去掉安全检查来满足旧断言。

| 序号 | 原命令结果 | 对照说明 |
|---|---|---|
| 1 | 未通过 | 第一轮证据校验绑定当时源码。13 份源码中 4 份指纹已变，先在 `src/CMakeLists.txt` 失败，另有 `src/Makefile.am`、`src/bitcoind.cpp` 和 `src/script/pq_signature.cpp`。第一轮证据目录与指定原提交逐文件一致。单独取出归档版本复验 28 份文件，原记录 48 项中 45 通过、3 部分验证。这个对照不能证明新源码通过旧校验。 |
| 2 | 通过 | 既有共签证据 11 个案例、22 份回执一致。仅校验证据。 |
| 3 | 通过 | 索引相关 28 项。 |
| 4 | 通过 | 现场和启动相关 28 项，包括模拟恢复。 |
| 5 | 通过 | 两端开发工具 5 组订单一致，各拒绝 24 份错误计划、63 份过小金额。 |
| 6 | 通过 | 两端 6 笔交易一致，各拒绝 16 份错误计划，消息和备份双向互通。 |
| 7 | 未通过 | 原脚本第 175 行要求部分付款被拒、全额付款通过。旧版确实如此。现行逻辑在有锁款上下文时两者均通过。仓库适配脚本 `xchain/review4/offline/review_v4.py` 复测通过，涵盖索引、退款窗口、历史收款与退款记录等。 |
| 8 | 通过 | 原钱包脚本可正常打包。 |
| 9 | 未通过 | 原脚本缺少本轮的会话凭据，查账被拒。单独在模拟环境补上会话后，旧脚本又在已无交付窗口时收到暂停。旧版对照允许 517、521 两次锁款但可交付次数均为零。当前新增测试 `xchain/review7/orders/window.mjs` 使用新会话与新规则，通过 8 组模拟。 |

最早退款高度为 551，暂停线为 30 块时，锁款高度 508、514、516 分别可在 9、3、1 个高度付款。517、521、522 均在放出锁款前暂停。单独把测试暂停线设为 1 块，锁款高度 508、516 的最后可付款高度为 538、544，分别验证两种截止条件。以上为内存模拟，没有浏览器或真实广播。

## 技术附录

本机使用 Python 3.9.6、Node.js 22.23.2、OpenSSL 3.6.5、esbuild 0.28.2、@noble/post-quantum 0.8.1、@noble/hashes 2.5.1。原材料记录的是 Python 3.12、Node.js 24.24.0。本机同一环境下原提交的第 1、7、8、9 条对照均通过。历史取证只用 `git archive` 按原提交号取必要源码和证据到独立目录，不切分支。原始命令按下列顺序执行，出错后仍逐项记录。先设置 `XCHAIN_DEPS` 为本机 OpenSSL 前缀、`NODE_MODULES` 为本机依赖目录、`DAEMON` 为本轮构建的隔离节点程序、`S` 为本轮独占且权限 0700 的空目录。工作目录为链仓库根。下列每个独立测试使用自己的临时子目录。

```bash
umask 077
export NODE_PATH="$NODE_MODULES"
export TMPDIR="$S"
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
OUT="$HOME/Downloads/xChain-fbb1a41-评审与复现实验"
SRC="$PWD"
python3 -B doc/xchain/PR1-第一轮审查修复-20261230/verify.py
python3 -B xchain/tests/cosign-lock-20261230/verify.py doc/xchain/PR1-共签锁款核对-20261230/evidence
python3 -B -m unittest -v xchain.m3.tests.test_envelope xchain.m3.tests.test_credit xchain.m3.tests.test_index xchain.m3.tests.test_incremental xchain.m3.tests.test_compactsize
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v xchain.review1.ops.test_start xchain.round4.field_tests xchain.round4.backup_test xchain.round5.identity_tests xchain.round5.wallet_directory xchain.round6.backup_test
python3 -B -m xchain.review1.orders.check_sdk
python3 -B xchain/m2/sdk/check_interop.py --scratch "$S"
python3 -B "$OUT/review_v4.py" "$SRC"
"$NODE_MODULES/esbuild/bin/esbuild" --bundle --platform=node --format=esm --log-level=error --outfile="$S/wallet-test.mjs" < "$OUT/wallet_window.mjs"
node "$S/wallet-test.mjs"
```

以下为现行适配、补充验收及相关回归。卖家程序修复后，重新执行受影响的订单、封闭网模拟、原第 7 条和适配脚本。三组快测链最终运行均确认关停，证据保留最后一组结果。临时节点程序 SHA-256 为 `c155d4bfed7951c7aecbff7a992635a58e754d3143f15be7f4ea38cf01d629f0`。

```bash
python3 -B xchain/review4/offline/review_v4.py
"$NODE_MODULES/esbuild/bin/esbuild" xchain/review7/orders/window.mjs --bundle --platform=node --format=esm --log-level=error --outfile="$S/window.mjs"
node "$S/window.mjs"
python3 -B -m xchain.review7.orders.check_handoff
python3 -B -m unittest -v xchain.review4.test_watch
mkdir -m700 "$S/field" "$S/field/outside"
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m xchain.review2.field.check fixture "$S/field"
XCHAIN_FIELD_GENESIS="$(printf '%064d' 2)" python3 -B -m xchain.review2.field.check different "$S/field"
python3 -B -m xchain.review1.orders.check_node
python3 -B -m xchain.review2.seller.check_receipt
python3 -B -m xchain.review3.seller.check_history
```

本组功能改动只涉及 `xchain/review1/orders/seller.py`。两份新增验收工具位于 `xchain/review7/orders/`。汇总文件只留测试结果、指纹及模拟身份下的交易编号，不含签字原文、凭据、账户文件和节点状态。
