# xChain 测试钱包独立分支验收报告

2026 年 12 月 31 日 · 本机候选 · **私链未验收，禁止合并**

## 这次验证了什么

两种浏览器扩展分别在本机快测网上用测试币走完三条路。买家先拿到双方都签好的退款单，才能把锁款交给本机程序提交。之后可以按最高付款单收款，也可以双方重新商定比例，一次把钱分给两个人。没有达成分账、没有另行结账的订单，买家到期用原单把扣除退款手续费后的余额全部取回。

| 本机实测 | 两种扩展各自的结果，金额均为最小单位 |
|---|---|
| 锁款与收款 | 锁款第 512 块入块。尚未确认和只有 5 次确认时均拒签。满 6 次后买家分别确认 20,000 和 50,000，卖家只按 50,000 结账。 |
| 分账 | 锁款 10,000,001，先扣 7,625 手续费。双方确认卖家拿 33.33%，卖家实际收到 3,330,458，买家收到 6,661,918。两笔输出在同一笔交易内。 |
| 没谈成 | 第 543 块停止结账。双方没有签成分账，卖家确认只退款。到第 555 块买家用原单取回 9,992,422，退款手续费 7,579。已经收款或已经分账的锁款不能再退。 |

可逐笔查看 [M2 网页实测](evidence/web-m2.json) 和 [M4 网页实测](evidence/web-m4.json)。两次测试的交易号各自独立。真实封闭网、跨机订单和真实资金没有数据。资金、钥匙、签名、脚本、防堵上限及创世身份**需独立专家审查**。

## 为什么改

1. **锁款和退款一起确认。** 保留原来的一次确认和先保存锁款再签退款。新增签字前占用记录，避免首次写盘中断后又签出另一个交易号。断线、重启和重复请求只能取回原单。退款版本、引用、输入标记、高度、地址、费用和双方签字有一项不符就拒绝。已授权网页现在也能操作和查原记录，不能得到私钥。只有完整退款单验签并保存后，用户再确认向原网页交出锁款原文。这一步没有重签。
2. **双方决定分账。** 比例没有默认值。先扣手续费，卖家所得向下取整，余数都留给买家。双方各确认一次，任一方改了条件都要重新核对。卖家后台只自动提交已签齐的同一笔交易。已补签的收款和分账共用一把结账锁，重启后原样重发。临近退款时停止新结账和重发。原退款单保留。
3. **先检查金额。** 付款和找零都至少 10。拒绝 1 到 9，恰好付完可不找零。增加手续费后重新计算，差额不并进手续费。检查在写签字记录之前。原六栏公开记录的零金额数据输出保持不变。
4. **恢复时需要另一份证据。** 基准版可从备份自行计算旧指纹。新版每次导出另给一份独立回执，备份只保存用于比对的校验值。恢复完整历史后仍先只读，不能只填序号或拿另一份导出的回执解锁。已核准但没有锁款原文时，只限制对应订单。卖家另存的回执也绑定尚未结账的最高收单记录。旧的低额账本、并发请求和重启都不能让本次实测订单多签一次。

## 使用前要知道

- 卖家签完就应把已签通知交给买家。买家可从原网页或钱包内页导入。通知和查到锁款已被占用都会阻止后续冲突签字。**若卖家已在另一台机器补签、通知尚未交到买家且买家节点也看不到交易，买家仍可能签出新的半签。** 这时须停止操作并核账。卖家账本只允许完成一笔。通知不能证明已经到账。
- 已发出的旧付款单和半签无法从对方设备撤回。取消一次分账确认不会自动撤销已交付的付款单。若双方约定放弃收款、只等全退，卖家须在结账前明确选择仅退款。到期前应核对锁款是否已花费，已提交的交易不能靠钱包自动撤回。签后不允许调价重签。原锁款失效必须有链上已确认的冲突花费为证，另开订单用新的已确认来源。没有强制解锁入口。
- [实测同时回退](evidence/seller-receipt.jsonl)时，账本和独立回执一起回到旧状态，程序仍可能看到旧金额。买家丢掉本机记录又拿旧备份配旧回执也有同类风险。回执须另存并独立核对最新性。只保留一个有效签字副本。没有硬件防回滚保证。
- 只有旧格式备份的用户在新设备上保持只读。请保留原机有效检查点，在原机升级后重新导出。旧卖家结账回执缺少未结账收单的证明，不能直接启用，不能自行补造。原第一轮账本的专用迁移另有独立测试。浏览器与命令行的备份格式仍各自独立。命令行现场钱包本来只签奖励转账，本次修改它的恢复校验。订单由扩展、卖家程序和本机提交工具协作。
- 首笔锁款写入中断、只剩本地占用标记时，原来源、新建锁款及正常备份导出受限，保留原机人工核账。不要清空本地记录。没有把首次中断当成成功签署。
- 普通共同存款开关没有做。没有扩展旧直付或分块交付演示。旧 R8 演示在 `xchain/m4/r8/session.py` 仍按每千字节 137 请求，低于新钱包默认配置会被拒绝。本次没有改该演示，旧演示全流程没有数据。

## 附录一　版本、接续与范围

- 仓库为 `cokechen1108-source/xchain-bsv`。第六轮基准 `6a306ad56d0fa497d9707ac8505a053ca924a0d6`，钱包代码结束提交 `8bbc74579d7f6e91cf02da4979c16c2e68df885c`。本报告和证据在代码后的单独提交。用 `git log -1 --format=%H -- doc/xchain/钱包独立分支验收-20261231/README.md` 取报告提交号。推送后的远端结束号另记本机交付回读，避免把尚未推送写成已推送。
- 12:05 中断任务对应 `20261231-120607-xChain-BSV-独立钱包共签分账与防重签`。按补充授权接续同一任务的独立仓库。开工时本地只建了 `dev/wallet-pq`，只有第六轮基准，没有新增提交、工作区改动或本地推送记录。远端精确查询只有开发分支，没有钱包分支，未发现上次已推送的证据。未清理、覆盖或重建。重新获取远端开发分支核实祖先，保持第六轮起点。
- 只在 `dev/wallet-pq` 新增提交。未切换、提交、合并、变基或推送开发分支。没有修改 `src/`、节点参数、链上限、查账代理、历史证据和旧钱包。没有操作 RC2、v6.2、主分支或归档分支，未运行禁用脚本。只读复核 PR #1 为草稿、未合并，标题保留「私链未验收，禁止合并」。未新开、评论或修改 PR。未部署，未连公网节点或指定禁用服务器，未使用真实资金和真实钥匙。
- 本次没有功能必须改节点。复用第五轮构建的节点，指纹与第六轮实测一致，两轮之间 `src/` 无差异。只读使用已有版本固定的依赖及历史测试夹具。节点、测试身份、浏览器配置和证据目录独立，浏览器逐套运行。测试进程已退出。

### 第七轮衔接

以下按第七轮提示词推断，未读取或合并另一工作区的未提交代码。实际修改的每个路径和 SHA-256 在 [files.json](evidence/files.json) 的 `files`，共 50 个文件。报告、校验程序和本次证据另在此目录。

| 可能重叠的事项 | 需逐项对照的文件，均相对于 xchain/ |
|---|---|
| F-02、F-08、F-18、F-20、F-21 金额、退款、记录、费率和版本 | `m2/sdk/sdk.mjs`、`m2/sdk/sdk.py`、`m2/sdk/__init__.py`、`m3/sdk.mjs`、`m3/sdk.py`、`pr1/wallet/signer.mjs` |
| F-03、F-07、F-14 至 F-16、F-28 本机核账、恢复与扩展权限 | `pr1/wallet/{checkpoint,journal,storage,orders,order-popup,signer}.mjs`、`m2/wallet/{build-network.mjs,build.mjs,wallet.html,wallet.mjs,popup.mjs,browser_qa.py}`、`m4/wallet/{build,popup,test_worker}.mjs`、`round3/field/wallet.py`、`round4/backup.py`、`round6/backup.py`。若第七轮改变 `pr1/wallet/guard.py` 查询认证，合并时要一起核对调用方。 |
| F-09、F-10、F-22、F-25 卖家重启、截止和回退 | `review1/orders/{seller,ledger,history,migrate,check_node}.py`、`review1/wallet/{seller_console,acceptance}.py`、`review2/seller/check_receipt.py`，以及买家恢复和现场钱包测试。 |

### 手续费和截止

钱包采用本地配置，网页必须明确传入有效费率。构建参数 `XCHAIN_WALLET_MIN_RATE` 默认 1000，非法配置拒绝构建。卖家 `--rate` 默认 1000。单位是每千字节的最小单位。1 币等于 100,000,000 个最小单位。费用按完整字节数乘费率除以 1000 向上取整。新网页实测单独给快测节点设置每千字节 0.00001 币，并用 `getsettings` 读回 1000。历史回归沿用其各自的测试费率。7,625 字节的分账在 1000、1001、2000 三档分别收 7,625、7,633、15,250。已签单据一律保留原费率和原文。见[开发包边界数据](evidence/proportional.json)。

最早退款块 F 为预计高度加余量再加 37，退款写入 F−1 和非终结输入标记。以实际锁款高度 H 计算截止 min(H+31,F−6)。链头达到截止时不再新签结账或重发。晚入块导致交付时间不足时停止新增付款。分账用卖方万分比，独立的比例确认绑定费率、交易和原签字，处理不同占比取整后相同的情形。节点只核对原生交易，不替钱包判断双方是否同意比例。

## 附录二　测试与证据

| 核对内容 | 主要结果与证据 |
|---|---|
| 修改前复测 | [原始回归](evidence/baseline/) 包含两次真实 Chrome 运行、旧指纹自行计算可通过的对照、两语言开发包和历史手测文件复核。历史手测只重新校验记录。 |
| 两语言开发包 | [原有用例](evidence/sdk.log) 的 6 笔交易、5 笔订单一致。每种开发包 [专项 109 项构造](evidence/proportional.json)，其中拒绝 82 项过小金额。两端 6 笔分账逐字节相同。固定六栏零金额数据保留。M3 原 7 项及[另外 20 项](evidence/m3-index.log)通过。 |
| 浏览器与节点 | [直付与原双签](evidence/chrome-direct.json) 覆盖 5 个空白配置。[原 M2](evidence/orders-chrome.json)、[原 M4](evidence/orders-m4.json) 验证先封存再提交、未达高度不退款、10 单位找零入块。新网页流程见正文。网页来源、改动退款、版本 2、无费率、只签一方和错误比例均被拦。 |
| 卖家结账 | [节点实测](evidence/seller-node.jsonl) 的 2 个并发请求只产生 1 次付款补签，实际收取最高单 6,000,000。节点重启清空池后重发字节一致。[模拟异常](evidence/split.json) 也核对了分账与普通收款争用同一锁款。首发超时在网页测试里通过故障注入，后续真实进池和进块。 |
| 恢复和兼容 | [M2](evidence/restore-m2.json)、[M4](evidence/restore-m4.json) 覆盖换配置、错误回执、混合备份、缺锁款原文和重新导出。旧配置升级用测试数据模拟。命令行 [101 笔及空历史](evidence/cli.jsonl) 使用快测身份、模拟节点。另见[首次写入中断](evidence/check-worker.json)、[跨页与停止标记](evidence/interruption.json)、[旧签字原文](evidence/previous-workers.json)、[卖家迁移](evidence/migration.jsonl)。 |
| 时间与回退 | [M2 时间窗口](evidence/window-m2.json)、[M4 时间窗口](evidence/window-m4.json) 验证第 517 块晚入块后仍在第 551 块按原单退款。[历史追踪](evidence/seller-history.jsonl) 核对已花费和链变化。[控制台](evidence/console.json) 选旧低额文件仍只结最高单。 |
| 原生交易 | [双节点共签](evidence/joint_node.jsonl)、[双节点开发包](evidence/sdk_node.jsonl) 通过。节点不联网，双节点只在同机回环互连。 |

### 过程中的失败与复测

首次沙箱内 Chrome 启动被中止，改用获准的本机独立 Chrome for Testing。新增网页测试首次把写入停止标记误判为多签了一次，改为检查只新增一条标记、重启仍拒绝。补测页面时直接向后台确认回执，页面留在只读视图，改从页面填入回执并点击启用。用已经签过的 4000 万分比检查截止时，先触发重复拦截，再用未签的 4001 验证时间拦截。每轮都是新的隔离测试身份和新订单。最终 M2、M4 均通过。原失败日志保留在本次任务的 `scratch/evidence/base/m2.log` 和 `scratch/final/{web-m2,complete-web-m2,release-web-m2}.err`，未外发浏览器现场。

### 复核方法

在本报告对应版本的仓库根运行 `python3 -B doc/xchain/钱包独立分支验收-20261231/verify.py`。该命令只核对已归档哈希、源码、账目和断言，不重新签字。校验清单覆盖证据及校验脚本。报告自身由 Git 和本机交付清单校验。

本机使用 Python 3.9.6、Node 20.19.6、esbuild 0.28.2、Playwright 1.60.0、Chrome for Testing 148.0.7778.96。以下为本次主命令，复跑须另指定空目录 `S`、已核对的 `DAEMON`、`NODE_MODULES`、`XCHAIN_DEPS` 和 `CHROME`。只使用快测身份。旧写入器只用仓库内固定历史提交构造测试数据。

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
```

旧版写入器的单独复测也按[原有说明](../../../xchain/pr1/wallet/README.md)运行 `node "$LAB/test-previous.mjs" "$LAB/third-writer.mjs"`。[网页字段说明](../../../xchain/review1/wallet/web-orders.md)及[卖家控制台](../../../xchain/review1/orders/README.md)列出了各自的操作边界。
