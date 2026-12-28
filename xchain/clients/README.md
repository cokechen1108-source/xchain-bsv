# xChain 本机测试钱包与 R8 文件交易

这套独立副本验证卖家上架、按单备货、买家验包、钱包弹窗、领款、下载和超时退款。只为 `xchain-local-v2` 的合成测试订单使用。原始模块及取用行见 [SOURCES.md](SOURCES.md)。

新版入口见[测试钱包](wallet.md)、[定价与订单回归](r8-复测.md)和[可选加密订单库](R8-持久化.md)。下方旧截图、统计和首次运行结果均为 7d094af 历史基准。

## 运行方式

- `xchain-wallet/` 沿用钱包的密钥调用、来源检查、弹窗和请求收尾逻辑。默认临时模式在内存中生成测试钥匙。请参照[钱包说明](wallet.md)启用加密保存与恢复。卖家收款钥用于签署挂单及交付条款，领取钥每单新建，平台使用独立的测试收款公钥。浏览器关闭或扩展进程重启可能丢失本次测试钥匙。
- `R8/` 沿用文件指纹、按块封装、计时、因子包和开包逻辑。只接受本地合成文件，禁用外部链接。卖家和买家各使用一个全新 Chrome for Testing 配置，站点分别为本机回环端口 39466 和 39467。每轮用独立构建目录加载新扩展，禁止读取现有 Chrome 配置。
- `local_host.py` 单进程保存临时挂单、密文及回执。`--mode node` 使用本轮节点工程的 `xchain/browser_bridge.py` 驱动两个隔离节点。节点之间使用原生 P2P 同步区块，额外核对区块头、收录路径、金额和锁定脚本。网页根据桥返回的状态展示结果。
- `--mode mock` 使用 Python 模拟订单状态和回执，签字仍由浏览器钱包实际完成，OpenSSL 验签。此模式只验证界面及客户端逻辑。

## 复现

依赖为 Python 3.9、Playwright 1.60.0、Chrome for Testing 148、支持 ML-DSA-44 的 OpenSSL 3.5 或更新版本、Node.js 20.19.6 和本地已安装的 `@noble/post-quantum` 0.8.1、`@noble/hashes` 2.5.1、esbuild 0.28.2。构建脚本校验这三个 npm 包版本，只在验收目录生成扩展。

在本目录执行。环境变量 `XCHAIN_DEPS` 指向已有的 OpenSSL 依赖前缀，`NODE_MODULES` 指向上述三个包所在目录，`NODE_SOURCE` 指向本轮节点仓的 `xchain/`，`DAEMON` 指向新链的 `xchain-labd`，`CHROME_TEST` 指向 Chrome for Testing 可执行文件，`CLIENT_RUNS` 指向本次任务的 `scratch/clients`。仅使用全新临时配置，不传个人钱包资料。

```sh
node verify_guards.mjs "$NODE_MODULES"
python3 -B qa.py --node-source "$NODE_SOURCE" --modules "$NODE_MODULES" \
  --chrome "$CHROME_TEST" --scratch "$CLIENT_RUNS" --mode mock --size-mib 1
python3 -B qa.py --node-source "$NODE_SOURCE" --modules "$NODE_MODULES" \
  --chrome "$CHROME_TEST" --scratch "$CLIENT_RUNS" --mode node --daemon "$DAEMON" --size-mib 33
```

每轮单独生成挂单、浏览器配置、扩展和节点目录。验收脚本只生成或核验约定字节序列的合成样本。验包及签字分别计时。交易出错时立即结束，不会自动重发同一请求。下载文件只在临时浏览器中核对字节数与 SHA-256，浏览器退出后保留核对结果。

## 手动试用

在上面的节点验收命令末尾加入 `--manual`。程序打开两份临时浏览器配置，一个卖家窗口和一个买家窗口。手动入口只在内存中生成指定大小的合成文件，不提供个人文件选择器，也不会自动点击签字。

1. 卖家点击“核对并上架”并确认挂单条款。买家点击“读取挂单并下单”。
2. 卖家点击“准备本单密文”，核对并签署本单交付条款。买家点击“接收并验包”，完成后再请求锁款签字。
3. 试正常交付时，卖家点击“核对锁款并领取”并确认领取，买家核对回执并下载。试到期退款时，保持卖家未领取，买家点击“模拟超时并退款”并核对退款。两种结果需要分别用不同订单测试。
4. 结清一单后刷新两页，再开始新订单。关闭任一交易页或在启动终端按 Ctrl+C，测试桥、两个节点和独立浏览器进程会随之退出。关机、休眠或长时间离开前先结清本单，临时密钥不提供恢复功能。

`--manual-smoke` 仅无头验证手动入口能进入两个角色页面，确认没有个人文件选择器和付款请求后退出。[本次启动记录](../evidence/smoke/report.json) 只代表启动和关闭检查，不能当作真人试用通过。

## 已核对的范围

| 场景 | 结果和证据 |
|---|---|
| 两个本机节点和两个测试浏览器 | [33 MiB 全程记录](../evidence/node/report.json) 包含签字等待、四份入块回执及下载指纹。正常订单在第 101 块锁款，第 107 块按 70,000 与 30,000 分账。另一单第 208 块锁款，第 245 块退回 100,000。 |
| 签字之前 | [密文损坏](../evidence/node/damaged.png) 时未请求付款。[正常验包](../evidence/node/claim-precheck.png) 后才出现 [锁款弹窗](../evidence/node/claim-lock-popup.png)。 |
| 卖家签字与交付 | [挂单签字](../evidence/node/claim-publish-popup.png)、[交付条款签字](../evidence/node/claim-pack-popup.png)、[领取弹窗](../evidence/node/claim-claim-popup.png)、[下载核对](../evidence/node/download.png)、[到期退款](../evidence/node/refund.png)。 |
| 独立的模拟状态回归 | [1 MiB 模拟记录](../evidence/mock/report.json) 覆盖 [开包材料已披露后撤块](../evidence/mock/disclosed-review.png)、[普通撤块](../evidence/mock/reorg-review.png) 和 [本机解密异常](../evidence/mock/file-review.png)。注入异常仅用于 UI 检查。冻结状态没有再次付款或发货入口。 |
| 钱包拒绝用例 | [18 项合成拒绝记录](../evidence/wallet-guards.log) 覆盖旧站点、错误网络、错角色、改写分账、替换收款人、修改指纹、缺授权等条件。未向节点发送这些测试请求。 |
| 初次环境失败 | [启动记录](../evidence/initial-failure/report.json) 显示沙盒内浏览器提前退出，未生成任何付款请求。获得临时测试浏览器运行许可后，用新配置复测。 |

正常交付订单的验包耗时 348 毫秒，签字前准备耗时 508 毫秒，钱包弹窗等待 105 毫秒。退款订单对应耗时为 447、544、221 毫秒。这些数值来自本次单轮测试。原件与下载件均为 34,603,008 字节，摘要为 `59d8b2aea4b5a749b078f93edbc00cb8fae0a7d85bc232ed5848dbea509905c7`。

**版本说明**　最终复测报告记录了节点程序、交易桥和扩展脚本摘要，三者均已与实际运行文件逐一核对。

## 使用边界

- 自动验收模式由本地脚本点击真实浏览器扩展页面。页面只覆盖上列测试流程，未迁移原有全套钱包和 R8 界面，也未接入生产账户、矿池、外部文件服务或真人跨网验收。
- 价格和分账由卖家设定，按签字确认的金额执行。领款与退款根据测试区块高度判断，由脚本推进高度。卖家在浏览器中确认领取。付款前验包只检查密文、签字和承诺，文件内容需待领取后才能解密验证。
- R8 在领取、退款、开包及手动复核时检查链状态。撤块或解密争议会暂停本单，已披露的开包材料无法收回。临时模式的状态和密文留在内存中。可选加密存储单独验证进程重启。争议仍需人工核对。
- 请把日常钱包与独立测试配置完全分开。网络隔离、加密、签字、资金去向及领退窗口仍需独立审查。勿用于真实资金或真实文件。
