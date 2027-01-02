# xChain 极简抗量子版｜M0 至 M4 验收索引

**私链未验收，禁止合并。** 现有证据限于本机隔离环境、临时身份和测试币。未完成独立专家审查、真实矿机与跨机跨网验收。资金、密钥、签名、脚本和防堵预算均需独立专家审查。

## 先看结论

[最终报告](M4/README.md)记录两笔订单。正常交付后，买方核对下载件与原件指纹一致并发布好评。另一次付款后卖方没有交付，买方可以公开署名指控，平台无法仲裁或退款。指控内容需另核证据。两节点按指定节奏运行 126.38 秒，确认 3,360 笔单签直付。平均每秒 26.5865 笔，最高一档每秒 44.8104 笔。公网容量和并发文件交易速度没有数据。

| 阶段报告 | 复核重点 | 当时的源码 |
|---|---|---|
| [M0](M0/README.md) | 原版编译与[抗量子影响简报](../../xchain/BRC21-抗量子影响最小核查-20261228.md) | [0b0bc2e](https://github.com/cokechen1108-source/xchain-bsv/tree/0b0bc2eb0554f953aaade611cb7e0c1820b8785a) |
| [M1](M1/README.md) | 独立网络、原生抗量子授权、限额与费用策略 | [91d69a8](https://github.com/cokechen1108-source/xchain-bsv/tree/91d69a8eded55805dd82f173aeeb2d5f4bc71b68) |
| [M2](M2/README.md) | 节点互联、钱包、开发包、矿池和双方共同签字 | [9345d1b](https://github.com/cokechen1108-source/xchain-bsv/tree/9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043) |
| [M3](M3/README.md) | 通用信封、信用查询、撤块重放与空库重建 | [3cb59ea](https://github.com/cokechen1108-source/xchain-bsv/tree/3cb59ea311602603a85e842d9aef64b64f977948) |
| [M4](M4/README.md) | 直付、加密交付、履约评价、拒绝用例和压力实测 | [97b4b01](https://github.com/cokechen1108-source/xchain-bsv/tree/97b4b01a1d500755699411150615ac9b14a6ca5b) |

## 审查前仍需核实

- [节点、签名与防堵预算](M4/review/expert.md)和[钱包、授权与交付](M4/review/r8.md)是待审材料，不代表已获独立审查结论。
- [真实矿机与跨网联调](M4/review/field.md)和[草稿检查清单](M4/review/pr-checklist.md)列出现场试验、恢复与合并前条件。本次未扩大测试范围。
- [逐笔明细](M4/evidence/load/transactions.jsonl)、[复算结果](M4/evidence/load/verified.json)、[浏览器事件](M4/evidence/r8/browser.json)、[重启重建](M4/evidence/r8/replay.json)可与报告交叉核对。

## 附录　版本与复测

1. 本审查以官方快照 `0b0bc2e` 为基准。旧实验分支与原 RC2 不作为本次代码来源基线。M1 至 M4 的每个源码提交都对应各阶段 `evidence/snapshot.json` 的 `replayed_tree`。最后一笔文档提交收录 M0 简报、本索引、验收报告、审查材料和配套证据。各报告保留阶段验收时的停点与版本说明。实时分支、推送与草稿状态以 GitHub 为准。
2. 原始验收包在本机保留。仓库收录阶段报告的审阅副本，移除个人路径，将原补丁指向相同差异、打包下载项指向对应源码及构建说明。报告中的打包指纹指本地原件。只收录相关复核材料与关键合成样本截图。未附钱包备份、浏览器配置、节点库、依赖包和压缩包。
3. 如要复跑早期步骤，另备表中对应提交的独立源码目录。M0 至 M3 的 `XCHAIN_SOURCE` 指该目录，`XCHAIN_TOOLCHAIN` 指本地含 `toolenv/` 与 `deps/` 的工具目录。按各阶段说明配置所需的 `NODE_MODULES`、`XCHAIN_DEPS` 和 `DAEMON`。M0 构建适配文件与 M2 相同，位于 [M2 附件](M2/evidence/core/compat/)。M1、M2 共用 [M1 选测脚本](M1/evidence/core/)。M4 体验与构建见 [R8 说明](../../xchain/m4/README.md)。仅使用空白隔离目录、合成数据和新测试身份。
4. 从本分支仓库根目录执行以下只读命令，即可复算压力样本并核对最新阶段源码树。复算不启动节点、不签字、不发起付款。

```sh
python3 -B xchain/m4/load/verify.py doc/xchain/M4/evidence/load
git rev-parse 97b4b01^{tree}
```
