# xChain 草稿 PR #1 第八轮测试脚本兼容修复与 Mac 验收

2026-12-29 至 2026-12-30 北京时间 · **私链未验收，禁止合并**

**五条命令在 Mac 上都通过了。** 其中三条结果文件与第七轮逐字节相同。两条网络隔离测试在快测网和压测网各拒绝 13 份不属于本网的握手，同网连接成功，原目录没有变化。用新清单再测两网，结果相同。原来不带清单的用法仍然有效。

**Linux 补跑待做，没有数据。** 本机只验证了 Mac 结果和 Linux 命令生成方式。进入现场前，另一台 Mac 还要在离线 Linux 虚拟机按附录 B 补跑五条命令。特别留意第五轮旧程序，原构建记录中的提交号不符合现有测试的来源要求，需要按原代码提交重新构建。

本次以[第七轮 Linux 报告 133622b](../PR1-第七轮-Linux-20261229/README.md)为起点。已核对[原始退出码](../PR1-第七轮-Linux-20261229/evidence/logs/status.tsv)，76 条命令中 71 条正常退出、5 条失败。[本轮代码 ecfbe2b](https://github.com/cokechen1108-source/xchain-bsv/commit/ecfbe2b2773bfbbdd1512d3e5e40ba9dfc0719e7)适用于下文第 1 至 5 项，具体范围见附录 A。第 5 项的完整交接操作单与本报告一起提交。

只在 Mac 本机回环和临时目录使用测试币。1 块的目标时间为 2 分钟，即 120 秒。1 测试币等于 100,000,000 最小单位。**资金、钥匙、签名、脚本、防堵和创世身份均需独立专家审查。**

## 1. 修复三条临时核对程序的构建命令

正式节点沿用原构建。原来三个测试入口从节点借用链接命令，临时小程序引用的功能不同。按第七轮报错，后面才用到的功能在前面已经查找过，Linux 链接器没有回头找，程序没能生成。

按默认方案，仅在 Linux 生成命令时给静态库加上允许反复查找的分组。库的原始顺序保留。两个入口共用同一段测试辅助代码，避免以后只改到一边。找不到必要的库或命令已经含有分组时直接报错。Mac 原命令不加分组。

实测三条 Mac 命令修复前后均通过。记录真正传给编译器的参数，统一每次变化的临时目录和本机依赖路径后，参数逐项相同。见[链接命令对照](evidence/links/mac.json)和[代码差异](evidence/commands/changes.diff)。

### 第五轮对照为什么还要单独处理

旧侧核对从第六轮提交取出历史脚本，用第五轮的库运行。只修改当前文件，旧侧仍会按老办法链接。本轮只在这个临时副本里调整最终链接调用。历史文件照原样读出，编译、样例、结果判断及另外两类用例都保持原样。[旧侧记录](evidence/links/linux-mock-before.json)带有历史文件指纹。

另加跑的双版本入口暴露了已有问题。原版和仅修链接的版本，都把第四版网络生成的签字交给第三版验证，首笔合法单签被旧网拒绝。原有[第七轮复验约定](../../../xchain/round6/chronicle.md)要求两边分别生成本网络的合成签字。本次让该入口在独立进程调用已有的旧侧核对，保留同样的八类样例、逐项判断、两版结果相等的要求及原输出格式。没有改写签字或放宽验签条件。复测两侧的完整结果分别与旧留档相同，64 行判断逐一匹配。见[首次异常](evidence/attempts/results.json)和[复测原文](evidence/chronicle/both.json)。

## 2. 让隔离测试核对本平台的真实程序

原来对七个旧版本只认 Mac 归档的文件指纹。Linux 用同一份源码重新编译后，文件字节可能不同。原来两条命令都在第一个程序处停止，没有进入握手测试。

按默认方案保留 Mac 归档核对，另加一个明确指定本次构建清单的选项。程序逐一核对平台、架构、七个版本的完整源码提交号、可执行文件路径和实际 SHA-256。来源写在标准错误，原结果文件的短提交号、实际指纹及字段保持不变。清单模式还会记录清单自身的指纹。缺项和错误均停止，不会切回默认模式。

| 入口 | 快测网 | 压测网 |
|---|---|---|
| 原 Mac 归档 | [13 份拒绝](evidence/peers7/target-0.jsonl) | [13 份拒绝](evidence/peers7/target-1.jsonl) |
| 本平台构建清单 | [13 份拒绝](evidence/platform/target-0.jsonl) | [13 份拒绝](evidence/platform/target-1.jsonl) |

两种模式都使用同一组已独立核对的七个 Mac 构建，预期值来自第七轮归档。用说明中的生成器重建清单，和本次测试输入逐字节一致。四份输出中，同网互连、拒绝、封禁和旧目录完整性结果相同。不同运行的握手原文指纹、临时旧目录的快照指纹会变化，各次测试内部均核对了旧目录前后相同。见[模式与结果对照](evidence/platform/compare.json)和[路径脱敏的清单](evidence/platform/manifest-redacted.json)。

[10 组错误清单](evidence/platform/refusals.jsonl)全部在握手前拒绝。包括错误文件指纹、错误提交、缺版本、错误架构、非法指纹、路径错配、重复字段、破损格式、第五轮填入旧报告提交和多余版本。保留[错误输入生成办法](evidence/commands/bad-inputs.txt)。

## 3. Mac 五条命令与全套回归

复用第七轮 macOS arm64 正式构建。核对了程序和命令行工具的文件指纹、构建选项、编译参数、程序格式及栈保护符号。此次没有重新编译节点。原始资料见[构建检查](evidence/build.json)、[Mac 命令](evidence/commands/mac.tsv)、[起止时间和退出码](evidence/commands/status.tsv)、[浏览器命令](evidence/commands/browser.txt)及[浏览器退出记录](evidence/commands/browser-status.log)。作业跨过北京时间午夜，报告目录沿用题定日期。

### 五条失败命令在 Mac 上的复验

| 编号 | 命令及对应脚本，完整参数见附录 | 本次结果 | 与第七轮 Mac 对照 |
|---|---|---|---|
| 1 | `round7.identity`，`identity.py` | [三网读回一致，6 个识别值与历史不重复](evidence/identity.json) | 逐字节一致 |
| 2 | `round7.peers`，`peers.py`，快测，默认模式 | [同网成功，13 份异网拒绝](evidence/peers7/target-0.jsonl) | 判断一致，临时指纹不同 |
| 3 | `round7.peers`，`peers.py`，压测，默认模式 | [同网成功，13 份异网拒绝](evidence/peers7/target-1.jsonl) | 判断一致，临时指纹不同 |
| 4 | `round7.regress eras before`，历史 `chronicle.py` | [第五轮三网启用高度 15,000](evidence/chronicle/before.json) | 逐字节一致 |
| 5 | `round7.regress eras after`，当前 `chronicle.py` | [启用高度 1，64 组判断，三网成熟等待 500 块](evidence/chronicle/after.json) | 逐字节一致 |

### 第六轮九组专项在第四版网络复测

| 专项 | 本轮结果，与第七轮的验收结论一致 |
|---|---|
| 1 脚本升级 | [两代 64 个判断逐项匹配](evidence/chronicle/both.json)，[节点检查](evidence/chronicle/node.json)保留普通脚本输出可能无法花费的边界 |
| 2 交易版本 | [六笔均为版本 1](evidence/chain/sdk_node.jsonl)，[旧格式原文取回](evidence/legacy7/versions.json)通过 |
| 3 并行与缓存 | 入池至进块的实际验签次数由旧版 3 次到新版 2 次。单签、共签各 17 项缓存检查，错签被拒，链尖不动。见[快测](evidence/verify6/0-after.jsonl)和[压测](evidence/verify6/1-after.jsonl) |
| 4 防堵 | [新版](evidence/policy6/after.jsonl)从 130 笔选 116 笔，共 7,986,600 字节。有效外来整块仍接收。[旧版对照](evidence/policy6/before.jsonl) |
| 5 时间和启动 | [时钟 6 项](evidence/tests/clock.txt)、[认证 5 项](evidence/tests/time_auth.txt)、[窗口 7 组](evidence/clock6/window.jsonl)通过，仅单机 |
| 6 防止回退 | [扩展](evidence/legacy7/workers.json)、[现场工具离线](evidence/tests/backup6/field.txt)验证第 100、101 笔备份与拒绝重签 |
| 7 奖励成熟 | [第 499 次确认时拒绝，500 次后可花费，付款在第 506 块确认](evidence/chain/check_pool.jsonl)，仅快测币 |
| 8 地址分网 | [六个前缀、54 项拒绝](evidence/sdk6/networks.json)通过。旧版同类地址仍可被识别，未改地址开头 |
| 9 错误创世身份 | [连续 5 次错误后封禁 15 秒，期满恢复](evidence/node6/handshake.json)，本机实测约 15.36 秒 |

### 十三项 Mac 回归

| 项目 | 本轮结果，与第七轮验收结论一致 |
|---|---|
| 1 起步难度 | [0x1a0290ef，按 234 TH/s 理论平均 120.000317 秒](evidence/sim/summary.json)，没有实挖 |
| 2 调难和奖励 | [4 组 4,800 个模拟高度一致](evidence/sim/compare.json)，[从第 1 块起奖励差额为零](evidence/sim/rewards.json) |
| 3 正式构建 | [配置和两份程序指纹一致](evidence/build.json)，调试自检保持关闭 |
| 4 验签预算 | [单笔 128](evidence/chain/accept.jsonl)、[共签](evidence/chain/joint_node.jsonl)、[整块上限](evidence/chain/budget.jsonl)和[两档满额块](evidence/bench/summary.json)通过 |
| 5 断线取回 | [五段原文恢复](evidence/r8/browser.json)无重签，另有[篡改拒绝](evidence/r8/recovery.json) |
| 6 签字日志 | [独立存储](evidence/wallet/capacity.json)和[实际导入](evidence/wallet/full-import.json)各签 5,001 笔，恢复后逐笔拦截重签，未广播 |
| 7 信用索引 | [27 项](evidence/tests/compactsize.txt)和[联测](evidence/credit/acceptance.jsonl)通过 |
| 8 局域网边界 | [子网首地址与广播地址拒绝](evidence/chain/isolation.jsonl) |
| 9 网络隔离 | [原隔离回归](evidence/chain/peers.jsonl)及两种指纹模式通过 |
| 10 创世时间 | [离线 11 项](evidence/tests/genesis.txt)和[现场模拟](evidence/tests/time_identity.txt)通过 |
| 11 唯一创世 | [同身份连接，不同或缺失断开，预期不符不写目录](evidence/chain/identity.jsonl)，[双人核对](evidence/tests/identity.txt)通过 |
| 12 旧备份 | [扩展](evidence/wallet/worker.json)、[现场工具](evidence/tests/backup.txt)拒绝只有种子的旧备份，[四类目录](evidence/tests/directory.jsonl)前后未变 |
| 13 创世时间程序 | [时间规则原文核对通过](evidence/cpp/startup.json)，没有真实创世证明 |

[旧签名和备份隔离](evidence/legacy7/domains.json)通过。旧交易在交易池和区块均因签名错误被拒，旧备份未启用。[现场钱包模拟](evidence/legacy7/field.json)未修改旧备份。保留第七轮已知边界，同类旧地址可能被新版识别，现场仍须封存旧钱包并核对新地址和创世指纹。

**浏览器与大文件。** [钱包 20 项](evidence/wallet/wallet.json)、[传输](evidence/r8/transfer.json)及 [R8 实际弹窗](evidence/r8/browser.json)通过。37,748,873 字节合成文件上架前处理 10,578 毫秒，等待弹窗 21 毫秒。损坏包在付款前被拒，0 次付款请求、0 次弹窗。正确包验包 1,582 毫秒，付款准备 154 毫秒，等待弹窗 26 毫秒。下载与原件指纹相同。共 143 个事件、24 个签字弹窗、两次测试付款请求。回滚 3 块并接入 4 块后两端暂停，刷新仍暂停，重复付款 0 次。

### 测量结果和差异

[满额块](evidence/bench/summary.json)两档共 6 块、21,060 笔，拒绝 0 笔。重算使用的进程采样数第七轮为 144，本轮为 128。两次的采样时间、CPU、内存和处理耗时自然不同。两档各类区块的交易数、字节数、验签数与拒绝结论一致。

[先入池再出块](evidence/pool7/summary.json)以第五轮和第四版网络各测两档，每档各 5 次，共 20 块、93,600 笔独立交易。下表是节点连接整块的时间中位数，单位为毫秒，不含送入交易池和传播时间。

| 每块交易数 | 第七轮测第五轮节点 | 本轮测第五轮节点 | 第七轮测 v4 | 本轮测 v4 |
|---:|---:|---:|---:|---:|
| 1,024 | 24.16 | 24.09 | 12.94 | 10.93 |
| 8,336 | 145.44 | 126.20 | 60.62 | 50.40 |

直接送整块的 8,336 笔独立交易单次对照为[第五轮 124.84 毫秒](evidence/verify6/1-before.jsonl)、[第四版 133.01 毫秒](evidence/verify6/1-after.jsonl)。第四版仍较慢。第七轮该项为 144.79 和 170.85 毫秒。两次都只有单个样本，不能用于推算现场吞吐，也不能把时长变化归因于本轮测试脚本修复。

[逐份对照和不同字段](evidence/comparison.json)覆盖第七轮 74 份证据中的 65 份可重复测试输出。其余 9 份是 5 份首次异常及 4 份上轮源码盘点，保留在旧报告。原有 74 份文件另经[旧清单复验](evidence/links/prior-check.jsonl)。本轮 19 份逐字节一致。另 46 份保留各自结果及以下差异。

- 构建记录按复用的正式程序重新核验，环境说明和记录格式有差异。
- 网络握手、临时目录、合成交易、合成资料、索引记录和签字界面的指纹随样本变化。核对每次内部的完整性、原文、拒绝原因和前后状态。信用索引过滤结果按原因比较，保留原交易号供复核。
- 时钟、封禁、签字和恢复时间、区块耗时、日志位置、资源占用及采样数变化。各次使用本次记录重新计算。验收判断没有发现差异。

### 本轮首次异常与复验

[失败记录](evidence/attempts/results.json)与[全部退出状态](evidence/commands/status.tsv)同时保留。失败不计作成功样本。

1. 附加的双版本核对在基线和首次只修链接时均拒绝了异网签名。改为复用原有分网核对后，完整结果与旧侧、新侧各自留档相同。
2. 第一次离线参数检查提前导入第四版的身份模块，第三版临时副本取错网络。仅在检查身份的进程导入该模块，两个规则入口分别在新进程复测，三条均通过。没有修改历史副本。
3. 首次满额块的资源采样受沙箱限制，读取测试进程失败，快测等待超时，尚未形成区块样本。在新目录授权原脚本仅读取两个测试节点的 CPU 和内存。保持原判定，重跑两档并重算汇总，6 块通过。首次失败没有复用或填充采样。

## 4. Mac 上的 Linux 参数自查

本机找到的是 Apple 链接器。在当前工具路径未找到可供本次使用的 GNU ld 或兼容链接器。没有安装新环境。**GNU 链接实跑没有数据，Linux 补跑待做，没有数据。**

按默认的离线检查方法，从[第七轮 Linux 原始留档](../PR1-第七轮-Linux-20261229/evidence/raw/linux-outputs.tar.gz)读取第五轮和第七轮构建命令，只取目标节点的编译、链接两行。在 Mac 上只模拟测试辅助模块的平台判断。到调用编译器之前即截取参数，不启动 Linux 程序。历史副本逐字节与原提交核对。

| 入口 | 库来源 | 实际检查结果 |
|---|---|---|
| [身份](evidence/links/linux-mock-identity.json) | 第七轮 | 全部 10 个静态库在同一分组内 |
| [旧侧](evidence/links/linux-mock-before.json) | 第五轮 | 全部 10 个静态库在同一分组内，历史副本一致 |
| [新侧](evidence/links/linux-mock-after.json) | 第七轮 | 全部 10 个静态库在同一分组内 |

三份命令都只增加一对分组参数。除临时程序原本需要更换的目标文件和输出名之外，删除分组参数后，所有参数顺序和原留档一致。缺必要静态库及重复分组均触发错误。见[自查程序原文](evidence/commands/simulate.txt)。

## 5. 补跑交接

已列出八套构建、清单字段、完整命令、预期结果和失败留证办法。见附录 B。Mac 上实测文档中的清单生成器，并核对了错误输入和两种运行模式。对附录 B 的命令做了 Bash 语法检查。**没有在 Linux 上执行这些命令。**

## 需要负责人拍板的事项

本轮没有需要新增规则或修改节点的事项。现场联调继续暂停。若另一台 Mac 无法提供匹配的构建来源，保留失败记录，可按规定版本重新构建或由负责人重新确定历史样本。不得放宽检查或改写档案。

## 仍然没有数据

| 项目 | 状态 |
|---|---|
| 本轮 Linux 五条补跑、GNU 链接器实际链接 | 没有数据 |
| 封闭网真实创世证明、正向启动、首次带真实证明的时间处理与真实握手 | 没有数据 |
| 两台物理机同步、传播、对时和漂移 | 没有数据 |
| S21 Pro 真机兼容与现场吞吐 | 没有数据 |
| 连续 24 小时自然出块和孤块率 | 没有数据 |
| 真实奖励满 500 块后花费 | 没有数据 |
| 独立专家审查、签字及人工审计 | 没有数据 |

## 附录 A　改动位置与复验依据

代码提交 `ecfbe2b2773bfbbdd1512d3e5e40ba9dfc0719e7`。从起点 `133622b8a817135d475059b0c5ada4e029de8453` 到代码提交仅以下六个文件。见[Git 文件对象对照](evidence/scope.json)和[逐行改动](evidence/commands/changes.diff)。另一个提交只增加本报告目录，历史报告原样保留。

| 文件 | 范围 |
|---|---|
| [identity.py](../../../xchain/round7/identity.py) | 身份小程序最终链接 |
| [chronicle.py](../../../xchain/round6/chronicle.py) | 规则小程序最终链接和独立命令的跨版本入口 |
| [peers.py](../../../xchain/round7/peers.py) | 两种指纹来源与严格核对 |
| [regress.py](../../../xchain/round7/regress.py) | 只处理旧侧临时副本的最终链接，未改直接送块或策略测试 |
| [probe_link.py](../../../xchain/round7/probe_link.py) | 新增共享链接辅助，识别 Linux，校验必要静态库并分组 |
| [peers.md](../../../xchain/round7/peers.md) | 本平台清单生成、来源和使用说明 |

`src/`、钱包、开发包、共识、业务逻辑、C++ 小程序、构建文件、网络标识及地址前缀均为零改动。原 RC2、v6.2 和其他分支未操作。未连公网测试服务器，未做跨机、真矿机或上线操作。

### Mac 复验与原始记录

沿用[第七轮报告附录 C](../PR1-第七轮-20261229/README.md)的离线依赖和环境变量。快测和压测在本机回环进行，每项使用独立临时目录。`W` 为仓库根目录，`S` 和 `E` 分别为全新的临时工作目录及本次证据目录。`BUILD` 为第七轮正式构建，`BASELINE` 为第五轮，`SIX` 为第六轮。`REF`、`LIN` 分别是第七轮 Mac、Linux 报告的 evidence 目录。`CHROME` 和 `NODE_MODULES` 指向已有本地测试依赖。汇总命令和原始结果可按输出相对路径逐一匹配。

- [命令表](evidence/commands/mac.tsv)以第一列定位证据，第二列为命令。每次运行标准输出存对应文件，单元测试按表合并错误流。重试的输出以[失败说明](evidence/attempts/results.json)和[起止状态](evidence/commands/status.tsv)区分。
- [观察器](evidence/commands/observation.txt)用于本机实际链接参数记录，保存为临时目录下的 `audit/sitecustomize.py`，将该目录设为 `PYTHONPATH` 并把 `OBSERVE_FILE` 指向本次独立日志。`OBSERVE_OLD=1` 从起点取出原入口，不设该变量时观察当前入口。原程序参数不变。
- [错误清单检查](evidence/commands/bad-inputs.txt)和[离线参数观察](evidence/commands/simulate.txt)分别对应命令表内工作目录的 `bad.py` 和 `simulate.py`。清单生成方法见附录 B，Mac 模式下按第七轮 [Mac 已核对的七份归档](../PR1-第七轮-20261229/evidence/peers7/target-0.jsonl)准备各版本记录。
- [浏览器命令](evidence/commands/browser.txt)依次执行 `build`、`capacity`、`restore`、`wallet`、`r8`。每步核对退出码，失败停止并保留现场，不能自动重复付款。满额块按第七轮原方法在两档开始前运行 `python3 -B xchain/round3/sample.py "$LAB/limits2"`，两档完成后用同目录的 `stop` 文件结束采样，再汇总。

```bash
git diff --name-status 133622b ecfbe2b
git diff --exit-code 133622b ecfbe2b -- src xchain/m2 xchain/m3 xchain/m4 doc CMakeLists.txt cmake
python3 -B -m xchain.round6.chronicle --build "$BUILD" --previous "$BASELINE"
python3 -B -m xchain.round7.verify
R=doc/xchain/PR1-第八轮-20261229
(cd "$R" && shasum -a 256 -c SHA256SUMS)
python3 -B - < "$R/evidence/commands/review.txt"
```

[证据文件校验清单](SHA256SUMS)共 93 份。末行读取本轮证据并复用第七轮的三组判断，只将输入目录改成本轮，另核对五条命令、两种模式、额外入口和历史副本。无需启动节点。详见[复核源码](evidence/commands/review.txt)。

## 附录 B　另一台 Mac 的 Linux 补跑操作单

本节仅用于交接。**Linux 补跑待做，没有数据。** 下面是五条测试的操作方法。只在另一台 Mac 的离线 Linux 虚拟机里运行。现有现场资料、原构建和原报告都要保留。

### B1　准备八套程序和测试源码

沿用[第七轮 Linux 正式构建参数](../PR1-第七轮-Linux-20261229/evidence/commands/build.txt)，不同版本单独保存源码、构建目录和构建日志。以下用 `$HOME/xc-linux-release-r8` 表示第七轮节点构建根目录，七份历史程序依次使用这个路径加 `-m1` 至 `-sixth` 等对应后缀。按实际路径调整。保留完整本地 Git 历史，让测试能通过 `git show` 读到第六轮等历史提交。测试从含本次修复的工作树运行。

| 代号 | 用途 | 构建来源，须独立核对完整提交 |
|---|---|---|
| r7 | 当前程序和当前库，第七轮代码 6249d3a | `f21204d9ad874a394ab69a3426192ab6ace32ad6` |
| m1 | 历史程序 | `91d69a8eded55805dd82f173aeeb2d5f4bc71b68` |
| m2 | 历史程序 | `9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043` |
| v2 | 历史程序 | `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa` |
| third | 历史程序 | `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` |
| fourth | 历史程序 | `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f` |
| fifth | 第五轮旧程序和旧库 | `ad31ba262ad5fb703cbe565367b77b1c152d2b50` |
| sixth | 历史程序 | `21a9d37ce53ff3860c332a8b961c8dbb8f19582c` |

**特别注意第五轮。** 原 [fifth/commit.txt](../PR1-第七轮-Linux-20261229/evidence/build/fifth/commit.txt) 记录的是报告提交 `b7127c0`，本次要求代码提交 `ad31ba2`。两者在节点和构建源码上无差异，但来源记录不同。请按表中提交在新目录构建第五轮，保留新记录。不可把旧记录的提交号改成新值。第四、五轮即使程序指纹相同也要分别构建和核对。

在每份已核实且干净的源码树中记录 `git rev-parse HEAD`，对应构建完成后立刻在该构建目录记录 `sha256sum src/bitcoind src/bitcoin-cli`。分别保存到独立的 `$BUILD_RECORDS/<代号>/commit.txt` 和 `programs.sha256`，同时留存系统、架构、编译器版本、源码路径、构建路径与构建日志。把这些记录单独保管，核对后读取。不能到跑测试时再对传入的待验程序计算指纹、直接当作预期值。清单无法自行证明填表人的记录可信。

### B2　生成清单并运行五条命令

身份核对和两条规则核对的参数不变。两条隔离测试新增 `--build-manifest`。完整格式见[脱敏样例](evidence/platform/manifest-redacted.json)，该样例为 Mac 实测记录，只作字段说明，**不能拿它验 Linux 文件**。清单包含本平台、架构和七行独立构建记录，每行含完整提交号、程序绝对路径和 64 位小写十六进制 SHA-256。以下 Bash 使用与[测试说明](../../../xchain/round7/peers.md)相同的生成器，缺项即停止。五条测试按原顺序记录各自的输出和退出码。

```bash
set -euo pipefail
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
export PYTHONDONTWRITEBYTECODE=1
export XCHAIN_DEPS="$HOME/xc-deps" CPATH="$HOME/xc-deps/include"
export PATH="$XCHAIN_DEPS/bin:$HOME/py/bin:$PATH"
export BUILD="$HOME/xc-linux-release-r8" BUILD_RECORDS="$HOME/evidence-r8/build"
export DAEMON="$BUILD/src/bitcoind"
export BASELINE="$BUILD-fifth" SIX="$BUILD-sixth"
export M1="$BUILD-m1/src/bitcoind" M2="$BUILD-m2/src/bitcoind"
export OLD_DAEMON="$BUILD-v2/src/bitcoind" PREV="$BUILD-third/src/bitcoind"
export FOURTH="$BUILD-fourth/src/bitcoind"
git diff --exit-code ecfbe2b2773bfbbdd1512d3e5e40ba9dfc0719e7 -- src xchain
git cat-file -e f0a33d0613256e688f3005f8f5ed41aafcba2e51:xchain/round6/chronicle.py
LAB="$(mktemp -d "$HOME/r8checks.XXXXXXXX")"
export TMPDIR="$LAB" MANIFEST="$LAB/build-manifest.json"
echo "$LAB"
test "$(cat "$BUILD_RECORDS/r7/commit.txt")" = f21204d9ad874a394ab69a3426192ab6ace32ad6
(cd "$BUILD" && sha256sum -c "$BUILD_RECORDS/r7/programs.sha256")
python3 -B - <<'PY'
import json, os, platform, re, sys
from pathlib import Path
from xchain.round7.peers import OLD

records = Path(os.environ['BUILD_RECORDS'])
binaries = {}
variables = dict(m1='M1', m2='M2', v2='OLD_DAEMON', third='PREV',
                 fourth='FOURTH', fifth='BASELINE', sixth='SIX')
for key, variable in variables.items():
    path = Path(os.environ[variable])
    if key in ('fifth', 'sixth'):
        path /= 'src/bitcoind'
    source = records / key
    commit = (source / 'commit.txt').read_text().strip()
    if commit != OLD[key][0]:
        raise SystemExit('unexpected build commit for ' + key)
    lines = (source / 'programs.sha256').read_text().splitlines()
    digest, = [line.split()[0] for line in lines if line.split()[1:] == ['src/bitcoind']]
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise SystemExit('invalid build digest for ' + key)
    binaries[key] = dict(commit=commit, path=str(path.resolve(strict=True)), sha256=digest)
data = dict(platform=sys.platform, machine=platform.machine(), binaries=binaries)
with Path(os.environ['MANIFEST']).open('x', encoding='utf-8') as stream:
    print(json.dumps(data, indent=2), file=stream)
PY
mkdir "$LAB/peers7" "$LAB/chronicle"
record() {
  local file="$1" rc=0
  shift
  "$@" > "$LAB/$file" 2> "$LAB/$file.stderr" || rc=$?
  printf '%s\t%s\n' "$file" "$rc" >> "$LAB/status.tsv"
}
record identity.json python3 -B -m xchain.round7.identity --build "$BUILD"
for mode in 0 1; do
  record "peers7/target-$mode.jsonl" env XCHAIN_BENCH8336="$mode" \
    python3 -B -m xchain.round7.peers --scratch "$LAB" --daemon "$DAEMON" \
    --m1 "$M1" --m2 "$M2" --v2 "$OLD_DAEMON" --third "$PREV" \
    --fourth "$FOURTH" --fifth "$BASELINE/src/bitcoind" --sixth "$SIX/src/bitcoind" \
    --build-manifest "$MANIFEST"
done
record chronicle/before.json python3 -B -m xchain.round7.regress eras before --build "$BASELINE"
record chronicle/after.json python3 -B -m xchain.round7.regress eras after --build "$BUILD"
cat "$LAB/status.tsv"
awk 'NF != 2 || $2 != 0 {bad=1} END {exit (bad || NR != 5)}' "$LAB/status.tsv"
```

### B3　怎么判断补跑通过

核对五项退出码、日志和下列结果，再给新证据做 SHA-256 清单。遇到失败保留原始文件和失败信息，现场联调继续暂停。

- 身份输出中三网都匹配，六个新识别值互不重复，也没有和历史值撞车。
- 两份隔离测试的标准错误应显示 `fingerprint_source=platform-build`，并与新清单的 `sha256sum` 一致。标准输出逐项核对七个版本和程序指纹，两个目标各有同网连接成功、拒绝 13 份异网报文、旧目录前后相同，末行 `passed=true`。
- `before` 从临时目录读取 `f0a33d0` 的脚本，使用第五轮库。确认输出为 v3，启用高度 15,000，程序指纹与第五轮记录相同。若要核对链接参数，可在该次运行时记录编译器进程参数，对照[旧侧模拟](evidence/links/linux-mock-before.json)检查首尾静态库在同一分组。
- `after` 应为 v4，启用高度 1，三网奖励等待 500 块。两份规则输出各有 64 个验签判断，逐行相同。保留五份标准输出、标准错误、退出码、构建证明、清单、测试代码提交和执行命令。补跑完成也不代表私链验收或专家签字完成。

**私链未验收，禁止合并。**
