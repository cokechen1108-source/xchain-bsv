# xChain 钱包四项剩余风险修复验收

**私链未验收，禁止合并。** 2026 年 12 月 31 日。本机隔离快测网、两种浏览器钱包、两套开发包和卖家程序。本报告的“已修”限于下列版本与测试条件。

## 负责人先看

**四项在钱包和卖家程序内已修，均无需修改公链底层。** 买家先停签，卖家才有资格给收款单签字。拿到通知只表示操作到了哪一步，收款、退款和最终交付都要看链上确认。

| 问题 | 结果 | 实际变化 |
| --- | --- | --- |
| 卖家签完断网，买家还在加钱 | 已修 | 卖家先停止收单，把准备收多少钱、收哪一张告诉买家。买家先记下停签，再回复。买家有更高原单时，卖家收齐后重新对数。金额不一致或没有确认，都不补签。 |
| 换设备缺历史，旧备份只能看 | 已修，须有可核对资料 | 新备份加密保留中断和未完成订单。换机先只读，单独核对最新凭证。旧档可用原机新档、另存原包补齐。有完整原退款单时，只读也可以到期退款。 |
| 第一次锁款时崩溃 | 已修，中断用模拟验证 | 先保存用户同意的全部条件，写好读回才签字。每一步保存后才交出。重开钱包显示停在哪一步，可以核账、补原单或按原条件继续。不能证明安全时只限制相关资金。 |
| 全额退款撞上收款或分账 | 已修，须赶在卖家补签前 | 买卖任何一方都能先提出。买家发起后先停签，卖家同意后永久停收。卖家先发起也立即停收。双方都同意才显示已同意。卖家已开始补签或结果不明就拒绝切换，核对原交易。 |

### 实际走通了什么

两种扩展各跑了 5 笔锁款，金额单位均为测试币的最小单位。两边都在第 512 块锁款，最早第 555 块可退。第 538 块自动冻结，第 543 块截止。另有提前手动冻结的订单。详见 [M2 逐笔记录](evidence/web-m2.json) 和 [M4 逐笔记录](evidence/web-m4.json)。

- **收款**。卖家只收到 20,000，买家其实已签 50,000。双方按原单补齐后，卖家实际收到 50,000。已打开的 60,000 确认框被拦下。第一次发送模拟超时，买家此时查不到交易也不能再签。卖家重启后用原文提交并确认。
- **分账**。一笔锁款 10,000,001，买卖双方各确认一次，扣手续费 7,625。卖家按 33.33% 向下取整，实收 3,330,458，买家收回 6,661,918。余数留给买家。
- **退款**。买家先提出、卖家先提出、买家未回复冻结这三笔，均从只读钱包核验双方已签的原退款单，再由本机转发程序提交并进块。未到期、收款人不匹配、已经花掉的订单均被拦下。全退指扣除原退款手续费后的余额。
- **中断和换机**。两种扩展均在首次锁款签好后模拟断线，换到空白浏览器配置，核对凭证后取回原单，完整退款保存后才由测试人员提交。两次都查到原锁款先进入等待区，再进块。恢复本身没有自动补签或广播。

### 还要防什么

1. **已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。** 买家已发申请、消息还没送到卖家时，先前交出的确认仍可能生效。已补签的收款也可能与到期退款争用同一笔钱，最终只有一笔能上链。交易号不明时只能先核账。
2. **没有自动送信服务。** 双方通过原文件或网页接口交接。提前手动冻结的消息完全丢失时，买家无法立刻知道卖家的动作。买家发现失联应手动暂停并核账，正常查链时最迟在自动冻结窗口停止加钱。卖家始终拿不到确认就不能结账，已交付的卖家可能收不到钱。买家已经冻结分账、卖家同时冻结旧付款单时，停止双方结账，协商仅退款或等原单到期。
3. **没有原件不能凭空找回。** 只有种子、只有旧摘要、缺最新独立凭证时，不能证明完整历史。能证明其余历史、仅个别订单缺原文时，只限制相关订单。请先从原机补档或向卖家索取已保存的完整退款单。双方都找不到时无法保证取回。
4. **旧设备必须停用。** 新机启用后把通知交给每个卖家，卖家登记后才拒收旧代次的新请求。同一备份同时在两台空白机器恢复，软件不能保证全局唯一。链仍认原钥匙，不能远程销毁丢失设备里的钥匙。
5. **账本与回执同时退回旧版本仍有风险。** [实测记录](evidence/seller-receipt.jsonl) 的 4.5 项显示未检出双回退。本轮遵守分工，没有移植第八轮的独立记录，也没有用中断恢复解除回退警报。合并前须处理下方接入差异。
6. 实际封闭网缺独立核实的创世证明，**没有数据**。真实跨机、真实断电、真实坏盘、生产环境和长期掉线发生率均**没有数据**。资金、钥匙、签字、脚本、防拥堵上限、创世身份均**需独立专家审查**。本次不涉及普通共同存款开关。

## 附录一　范围及版本

| 项目 | 版本和用途 |
| --- | --- |
| 第六轮共同起点 | `6a306ad56d0fa497d9707ac8505a053ca924a0d6` |
| 钱包实际开始提交 | `de996b4d21c5cee713e5e9bd8443cc48f194e576`，前一代码提交 `8bbc74579d7f6e91cf02da4979c16c2e68df885c`。单分支读取远端后与提示词相同。 |
| 新增代码、说明和测试 | `c1a95e75ed8716541ef8dfe541e57f7453fbe814`，共 63 个文件，详见 [逐文件指纹](sources.json)。 |
| 新增报告和证据 | 本目录的首次提交，运行下方离线校验会显示完整提交号。提交号取决于本报告内容，最终两个完整编号及推送回读另存于本轮输出目录的《钱包四项风险修复-远端回读-20261231.md》。 |

仓库 `cokechen1108-source/xchain-bsv`。两个提交只沿 `dev/wallet-pq` 新增，唯一推送目标为 `HEAD:refs/heads/dev/wallet-pq`。使用独立任务目录，开发分支只读获取提交对象以比较文件。没有合并、变基、摘取、改写历史或强推，没有创建、评论或修改 PR。保留“私链未验收，禁止合并”的约束。未操作其他指定禁用分支、旧钱包仓库、用户旧文件、上一轮验收报告和历史证据。

未改节点、共识、创世身份、链参数、网络限额或普通转账签字规则。未新增托管、仲裁、交付、恢复身份或通信服务。未运行三个禁用脚本。未访问公网节点或指定禁连服务器，未部署，未用真实钥匙和资金。报告只收录合成测试结果、哈希和状态，不收录密钥、口令、核对凭证原文、钱包文件或节点数据。

## 附录二　规则与证据

**时间与手续费。** 退款最早块 F 固定为预计锁款高度加余量再加 37。按实际高度 H 重算 D = min(H + 31, F − 6)，锁款满 6 次确认才可付款，时间不足暂停交付。买卖双方从同一份 [冻结配置](../../../xchain/review1/orders/freeze-policy.json) 读取提前量 5。手动可更早冻结。到 D 停止新的结账、补签与重发。仅在有效期内且链和等待区均无原单时重发已保存原文。

新网页流程从隔离节点 `getsettings` 读回每千字节 0.00001 测试币，即每字节 1 个最小单位。两扩展构建用 `XCHAIN_WALLET_MIN_RATE`，卖家用 `--rate`，默认均为 1000。网页须提供有效费率，低于本机下限拒签。无有效费率来源则拒签，非法构建配置中止。[配置复验](evidence/notices.json) 和 [比例复验](evidence/proportional.json) 中，7,625 字节的新交易按 1000、1001、2000 分别收 7,625、7,633、15,250。已签原单不改费、不重签。旧回归保留原参数，包括跨语言样本 137、节点费率边界 1 和 10000。所有付款和找零至少 10，六栏公开记录的零额数据保持原样。

| 证据 | 结果与限制 |
| --- | --- |
| [买家中断](evidence/faults.json)、[卖家中断和并发](evidence/agreement.json)、[核账单测](evidence/audit-tests.txt) | 买家 8 步各测写前写后，卖家请求和已签退款分别在暂存、外部回执、摘要、订单落盘前后模拟中断，各 16 例。买家未保存不交出，恢复再中断也只保留一个锁款。卖家有 1 例已计算签字但尚未写入临时文件，在能证明未发出的条件下计算了 2 次，只交出 1 种退款原文。未模拟物理断电。 |
| [结账和分账](evidence/split.json)、[卖家节点](evidence/seller-node.jsonl)、[控制台](evidence/console.json) | 卖家在确认前签字 0 次。仅退款与手动、自动、分账三次竞争各只有一种结果。真实快测节点上两个结账请求只有一次补签，重启后重发字节相同。收款占位和保存故障均未放出签字。截止后不补签。 |
| [换机 M2](evidence/browser-m2.json)、[换机 M4](evidence/browser-m4.json)、[中断 M2](evidence/restore-m2.json)、[中断 M4](evidence/restore-m4.json) | 真实 Chrome 空白配置，原机停签、独立回执、原始签字历史、未广播锁款、链上核账、迟入块暂停和到期退款均通过。 |
| [旧档交接 M2](evidence/handover-m2.json)、[旧档交接 M4](evidence/handover-m4.json)、[旧写入器](evidence/previous.json)、[老版本回归](evidence/legacy-workers.json) | 取仓库同链历史代码生成旧档。交接专项使用实际编译后台、模拟 Chrome 存储和界面。覆盖多张付款、冻结、分账、仅退款、中断、补齐、交接代次、错误凭证、篡改和只有种子。异网检查使用标签与域错配，未接入旧链。 |
| [M2 内页](evidence/acceptance-m2.json)、[M4 内页](evidence/acceptance-m4.json)、[直付](evidence/direct.json)、[联合订单](evidence/joint.jsonl) | 真实浏览器和本机节点，直付、取消、退款先保存、金额门槛、原有双签、原有联合订单用例按新确认步骤处理。联合订单另测买卖双方索引和空库重建一致、收款花掉后仍保留到账事实。 |
| [回执](evidence/seller-receipt.jsonl)、[历史](evidence/seller-history.jsonl)、[迁移](evidence/migration.jsonl) | 保留独立回执时能拦旧账，不能防全套同时回退。对照上一钱包版本的 4 个旧订单，原件未改，已封存的只重放原文，仍开放或仅冻结的订单先要买家确认。 |
| [消息互验](evidence/notices.json)、[互通](evidence/interop.json)、[订单](evidence/sdk.json)、[报价](evidence/quotes.json)、[节点一](evidence/sdk_node.jsonl)、[节点二](evidence/joint_node.jsonl) | 两套开发包的 Python、JavaScript 双向核对 9 种独立用途消息，验证网络、创世、双方、锁款和用途。跨单、改金额和冒用用途被拒。报价探测 418 例，签出 43，拒绝 375。 |
| [命令行](evidence/cli.jsonl)、[浏览器后台](evidence/worker.json)、[跨页](evidence/interruption.json)、[记录单测](evidence/m3-python.txt)、[记录互通](evidence/m3-js.json)、[历史核对](evidence/archival.json) | 命令行空历史和 101 笔合成历史恢复通过，备份格式仍分开。后台模拟校验 139 个拒绝结果。M3 的 27 项 Python 测试与 JS 测试通过。历史证据核对 11 个用例。 |

## 附录三　与开发分支的衔接

第七轮和第八轮都已取得远端提交对象，只读比较。第八轮在本轮进行中已更新，以下按实有文件列出。相同路径表示需人工核对，不代表一定有文本冲突。没有尝试合并。原始文件集见 [逐项对照](evidence/overlap.json)。下表省略共同前缀 `xchain/`。

**第七轮**  `6a306ad56d0fa497d9707ac8505a053ca924a0d6` 至 `b7349a80aa8cc09ae92b7c9f6ca0dc099f911c7d`。本次同路径 13 个，从第六轮起累计同路径 16 个。

- 本次同路径有`m2/sdk/sdk.mjs`、`m2/sdk/sdk.py`、`m2/wallet/wallet.html`、`m2/wallet/wallet.mjs`、`m3/sdk.mjs`、`m3/sdk.py`、`m4/wallet/test_worker.mjs`、`pr1/wallet/guard.py`、`pr1/wallet/journal.mjs`、`review1/orders/seller.py`、`review1/wallet/faults.mjs`、`review2/buyer/interruption.mjs`、`round3/field/wallet.py`。

- 此前钱包改动还涉及有`m2/wallet/browser_qa.py`、`m2/wallet/build.mjs`、`m4/wallet/build.mjs`。

**第八轮**  `b7349a80aa8cc09ae92b7c9f6ca0dc099f911c7d` 至 `7e706696371d4d12bc9a800a6dfbbd8ce1958824`。本次同路径 24 个，从第六轮起累计同路径 27 个。

- 本次同路径有`m2/sdk/__init__.py`、`m2/sdk/sdk.mjs`、`m2/wallet/README.md`、`m2/wallet/popup.mjs`、`m2/wallet/wallet.html`、`m2/wallet/wallet.mjs`、`m3/sdk.py`、`m4/wallet/popup.mjs`、`pr1/wallet/README.md`、`pr1/wallet/guard.py`、`pr1/wallet/journal.mjs`、`pr1/wallet/order-popup.mjs`、`pr1/wallet/orders.mjs`、`pr1/wallet/signer.mjs`、`review1/orders/README.md`、`review1/orders/ledger.py`、`review1/orders/seller.py`、`review1/wallet/README.md`、`review1/wallet/acceptance.py`、`review1/wallet/relay.py`、`review1/wallet/seller_console.py`、`review2/field/check.py`、`review3/wallet/README.md`、`round3/field/wallet.py`。

- 此前钱包改动还涉及有`m2/wallet/browser_qa.py`、`review1/orders/migrate.py`、`round6/backup.py`。

**路径不同也要一起检查。**

- 第七轮的 `review7/orders/{check_handoff.py,window.mjs}`、`review7/browser/{controls.py,extension.py}` 和 `review1/orders/__main__.py` 与本轮的通用网页请求、身份校验、签字窗口和卖家循环共用消息或配置。旧的脚本不能绕过买家确认。
- 第八轮 F-09、F-10、F-25 的 `review1/orders/{journal,checkpoint,migrate}.py`、`review8/seller/{check,handoff,node,receipt}.py` 要和本轮 `review1/orders/{agreement,interrupt,ledger,seller}.py`、`review1/wallet/seller_console.py` 一起接入。当前开发分支的 `journal.state()` 只认指定目录下的订单、摘要和占位，遇到本轮新文件会停签。不能简单跳过这些文件或关闭校验。
- 第八轮 F-15、F-16 的 `review8/wall/{backup.mjs,copy_backup.py,launch.py,accept.py}`、`round6/backup.py` 与本轮 `pr1/wallet/{storage,checkpoint,journal,recovery-ui,upgrade}.mjs` 共用备份和配对交互。保留开发分支每次启动的查账口令和分开另存要求，给核账请求统一接入，不能直接以本分支覆盖。
- 第八轮 F-17、F-46、F-48、F-49 的 `m2/sdk/{fees.mjs,fees.py}`、`m1/local_http.py`、`m3/local.py`、`round3/field/common.py`、`review8/wall/notice.mjs` 与本轮费率、`pr1/wallet/{guard.py,reconcile.mjs}`、`review1/wallet/relay.py` 及签字提示共用费率、回环请求和超时语义。合并时校验低费率提示、断线拒签、原文重发和只读核账，禁止回退为无配对请求。

**新状态和防回退记录。**

1. 买家在 `pr1/wallet/journal.mjs` 的加密历史保存 `attempt`（同意、开始签、原锁款、退款请求、待发出、已封存、链上观察）、`control`（暂停、冻结、补高、确认、退款请求与同意、设备）、累计付款消息和分账冻结。独立凭证不进网页或备份正文，用户需另存。本机独立检查点由 `checkpoint.mjs` 管理。
2. 卖家身份绑定网络、创世和账本号。订单在 `orders/<锁款号>-0.json`，`.refund-write` 是首笔退款暂存，`.before-handshake` 是迁移原件。对应 `guard/*.head` 为整单摘要，`*.sealed` 保存结账占位与摘要，`guard/<双方摘要>.device` 保存跨订单设备代次与证明。账本外保留 `xchain-checkout-v2` 独立回执，不打入账本备份。仅当独立回执与待提交内容完全匹配且前一步一致时才接续首次退款写入，不自动重造回执。
3. 第八轮独立记录要覆盖账本身份、订单号、顺序、事件、前后摘要和每次持久变更。包括 `PREPARING/OPEN/ABANDONED`、`preparation/intentHead/legacyMarker`、原退款、最高付款 `best`、设备、`freeze/higher/ack`、`split` 与确认、`refundRequest/refundOnly/refundMessage/refundAck`、占位、`claim/notice`、`progress` 的链锚、截止、提交、重组及 `upgrade`。仅记阶段或已结账数量会漏掉同阶段更新。独立记录只留标识和摘要，置于账本及备份之外。缺失或不一致时保持只读，按开发分支要求用离线最新指纹核对后才允许恢复。
4. 本分支解锁后的卖家监控在 D−5 发起自动冻结，拿到有效回复后可在下一次检查结账。建议将来保留 D−5 交接与第八轮 D−3 自动结账两个时点。D−3 未确认继续等，D 前收到匹配回复再结账，到 D 一律停。手动提前结账也要先确认。合并后的联合验收**没有数据**。

## 附录四　失败、重试和复核

开工在独立快照复测 [旧分账](evidence/baseline-split.json)、[旧中断](evidence/baseline-faults.json)、[旧备份](evidence/baseline-interruption.json)，上一轮证据也在修改前校验。基线仍有省略未封存锁款的行为。后续执行见 [测试批次、退出码、原始日志指纹及证据来源](evidence/attempts.json)。主批次共 77 条运行记录，包含同一用例的复测，其中 6 条曾非零退出，复测均已通过。它们不代表 77 个独立用例。原始失败记录留在本机本轮 `scratch/`，不归档完整浏览器配置或签字材料。

- 初次取仓库时主机身份检查未通过。改用原仓库的严格主机身份配置，经 GitHub SSH 443 端口成功读取，未关闭校验。
- 开发期卖家旧测试缺新确认步骤，已改测真实确认。旧档生成器曾混用两版检查点，改用同一开始版本生成两者。跨页测试曾把相同历史当成冲突，改用同序号但不同内容的历史。两条早期记录的指纹见 `earlyDiagnostics`。没有保存的早期错误原文不补造。
- 第一轮网页测试把无结账号时省略的字段读成必填，改为核对确实还没有编号。第二轮两种扩展打开订单面板超时，修正面板挂载顺序。M2 交接后打开钱包时多写了一条观察记录，改为启动只读查询、用户明确核账后再保存。
- 发布候选中 M2 换机后等待下载超过 12 秒，测试增加对自动核账完成和连接状态的检查，两种扩展取回原单均通过。M4 封存退款时出现一次 `NODE`，当次没有收到可交出的订单包，隔离重测完成 5 笔。两次偶发失败的底层原因未确定，不能据此推算稳定性。重测均使用新配置和测试订单，没有放宽断言、超时、费率或重复提交原付款。
- 本报告初次排版因长行编码错误未能写出清单，改用按行写入后重新校验。归档时初筛命中固定下载文件名 `xchain-pq-backup.json`。复核只有文件名，未写入备份原文。历史测试、真实浏览器、模拟故障的适用范围分别见上表。

**离线校验。** 在本报告提交的完整工作树根目录运行以下命令。脚本校验报告、证据、修改文件指纹和关键断言，不签字、不联网。清单不含自身，须配合可信 Git 提交核对。

```sh
python3 -B doc/xchain/钱包四项剩余风险修复-20261231/verify.py
git log --diff-filter=A -1 --format=%H -- doc/xchain/钱包四项剩余风险修复-20261231/README.md
```

**复测命令。** Python 3.9.6、Node 20.19.6、Playwright 1.60.0、Chrome for Testing 148.0.7778.96、esbuild 0.28.2。快测网 `xchain-pq-fast-v4`，节点程序 SHA256 为 `6d01042f882538bcc97aa8a713d6037c2af1cf51cb8be8d7909651b27db9ca6e`。复用核验过的只读构建输入。每次复跑指定新的空目录 S、本机程序 DAEMON、CHROME、NODE_MODULES 和 XCHAIN_DEPS。先检查存储余量。以下按功能整理，实跑分批使用不同输出路径。上一轮报告的校验命令仅在未修改的开始版本运行。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 XCHAIN_WALLET_MIN_RATE
export S DAEMON CHROME NODE_MODULES XCHAIN_DEPS NODE_PATH="$NODE_MODULES"
export LAB="$S/lab" E="$S/results" TMPDIR="$S/tmp"
mkdir "$LAB" "$E" "$TMPDIR" "$S/legacy" "$S/runs"
mkdir "$LAB/old-src"
ES="$NODE_MODULES/esbuild/bin/esbuild"
python3 -B xchain/tests/cosign-lock-20261230/verify.py doc/xchain/PR1-共签锁款核对-20261230/evidence
python3 -B xchain/m2/sdk/check_interop.py --scratch "$S"
python3 -B -m xchain.review1.orders.check_sdk
python3 -B -m xchain.m2.sdk.check_proportional
python3 -B -m unittest xchain.m3.tests.test_envelope xchain.m3.tests.test_compactsize xchain.m3.tests.test_incremental xchain.m3.tests.test_credit xchain.m3.tests.test_index
"$ES" xchain/m3/tests/test_js.mjs --platform=node --bundle --format=esm --outfile="$LAB/m3-test.mjs"
node "$LAB/m3-test.mjs"
python3 -B -m unittest -v xchain.round6.backup_test
for test in joint_node sdk_node; do
  python3 -B "xchain/m2/tests/$test.py" --daemon "$DAEMON" --scratch "$S/runs"
done
for test in review1.orders.check_split review1.orders.check_node review1.wallet.test_console review2.seller.check_receipt review3.seller.check_history review3.seller.check_migration review3.wallet.quotes; do
  python3 -B -m "xchain.$test"
done
git archive fbb1a415a004788fd7bb80fa9aef4b8decfd9376 xchain/pr1/wallet xchain/m2/wallet xchain/m2/sdk/sdk.mjs | tar -x -C "$LAB/old-src"
node "$LAB/old-src/xchain/m2/wallet/build.mjs" "$NODE_MODULES" "$LAB/old"
for v in m2 m4; do
  export VARIANT="$v" EXTENSION="$LAB/$v" DELAY=0
  if [ "$v" = m4 ]; then export DELAY=1; fi
  node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$EXTENSION"
  python3 -B -m xchain.review1.wallet.acceptance
  python3 -B -m xchain.review2.buyer.browser
  python3 -B -m xchain.review3.wallet.browser
  python3 -B -m xchain.review1.wallet.web_orders
done
python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" --daemon "$DAEMON" --scratch "$S/runs" --out "$LAB/qa"
for f in review1/wallet/faults review2/buyer/interruption; do
  "$ES" "xchain/$f.mjs" --bundle --platform=node --format=esm --outfile="$LAB/${f##*/}.mjs"
  node "$LAB/${f##*/}.mjs"
done
"$ES" xchain/m4/wallet/test_worker.mjs --platform=node --bundle --format=esm --outfile="$LAB/worker.mjs"
node "$LAB/worker.mjs" "$LAB/m4"
python3 -B -m xchain.round7.legacy workers --scratch "$S/legacy"
python3 -B -m xchain.review1.orders.check_agreement
python3 -B -m xchain.m2.sdk.check_notices
python3 -B -m unittest -v xchain.review2.buyer.test_reconcile
VARIANT=m4 EXTENSION="$LAB/m4" DELAY=1 python3 -B -m xchain.review3.joint.order
base=e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31
esbuild="$NODE_MODULES/esbuild/bin/esbuild"
git show "$base:xchain/pr1/wallet/journal.mjs" > "$LAB/third-journal.mjs"
(cd xchain/pr1/wallet && "$esbuild" --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/third-writer.mjs" < "$LAB/third-journal.mjs")
"$esbuild" xchain/pr1/wallet/test_previous.mjs --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/test-previous.mjs"
node "$LAB/test-previous.mjs" "$LAB/third-writer.mjs" > "$LAB/previous-v3.json"
base=de996b4d21c5cee713e5e9bd8443cc48f194e576
for module in journal checkpoint; do
  git show "$base:xchain/pr1/wallet/$module.mjs" |
    (cd xchain/pr1/wallet && "$ES" --bundle --format=esm --platform=node --sourcefile="$module.mjs" --outfile="$LAB/previous-$module.mjs")
done
"$ES" xchain/pr1/wallet/test_handover.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_handover.mjs"
for v in m2 m4; do
  node "$LAB/test_handover.mjs" "$LAB/previous-journal.mjs" "$LAB/$v" "$v" "$LAB/previous-checkpoint.mjs"
done
```

开始版本另在导出的同链代码目录中执行 `python3 -B -m xchain.review1.orders.check_split`、上列故障和中断脚本，以及在原始完整工作树执行 `python3 -B doc/xchain/钱包独立分支验收-20261231/verify.py`。未运行要求封闭网证明的现场脚本。基线与本次代码的非同版历史测试只作为对照。工作区编号 `20261231-133144-xChain-BSV-钱包四项剩余风险修复`。保留原始证据与可复核现场，不执行清理或删除。
