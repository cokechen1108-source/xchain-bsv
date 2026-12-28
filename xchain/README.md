# xChain 本地测试网络

本轮新增 [P2P 与跨机配对](NETWORK.md)、[Stratum V1](STRATUM.md)、[钱包](clients/wallet.md)、[订单恢复](clients/R8-持久化.md) 与 [本轮测试记录](第二轮验收.md)。首版文档与 evidence 下的原始记录描述 7d094af。

[首版 16 项本机验收报告](本机验收报告.md)记录了两套隔离节点、Chrome 测试钱包和 R8 的实测结果。矿机与矿池使用模拟器。实机试挖、跨设备验收及独立审查仍待进行，只能使用测试币和合成文件。

| 内容 | 入口 |
|---|---|
| 设计基准与验收要求 | [开发计划](DEVELOPMENT.md) · [原验收清单](ACCEPTANCE.md) |
| 节点与交易 | [本地协议](LOCAL.md) · [节点实现](../src/xchain/) · [交易编码](tx.py) |
| 客户端 | [Chrome 测试钱包与 R8](clients/README.md) · [身份与找回](identity.md) |
| 实测证据 | [浏览器回执](evidence/node/report.json) · [账目核对](evidence/ledger.json) · [失败与复测](复测记录.md) |

## 复测准备

从仓库根目录运行命令。使用 CMake、Ninja、C++20、Boost、libevent、支持 ML-DSA-44 的 OpenSSL 3.5 或更新版本。参见[构建脚本](run_lab.sh)和[客户端依赖版本](clients/README.md#复现)。测试使用 Python 3.9、cryptography 46.0.7、Playwright 1.60.0 和 Node.js 20.19.6。请使用全新的测试资料，不导入个人钱包。

先设置下列环境变量，使用绝对路径。复测脚本不会自动安装依赖或下载向量。

| 变量 | 指向 |
|---|---|
| `XCHAIN_DEPS` | 已安装的节点依赖前缀，含 OpenSSL 头文件和 libcrypto |
| `XCHAIN_SCRATCH` | 仓库外的独立构建目录，默认在用户缓存目录下 |
| `NODE_MODULES` | 含客户端依赖的 node_modules 目录，默认在 xchain/clients 下 |
| `ACVP_VECTORS` | [固定版本 NIST 验签样例](https://github.com/usnistgov/ACVP-Server/tree/3adf0837732eab0f801b387692b2db2166687208/gen-val/json-files/ML-DSA-sigVer-FIPS204)的 prompt.json 和 expectedResults.json 所在目录 |
| `CHROME_TEST` | Chrome for Testing 可执行文件，仅浏览器验收与手动试用需要 |

```sh
sh xchain/本机复测.sh build
sh xchain/本机复测.sh core
sh xchain/本机复测.sh network
sh xchain/本机复测.sh stress
sh xchain/本机复测.sh wallet
sh xchain/本机复测.sh submit-check
sh xchain/本机复测.sh session
sh xchain/本机复测.sh store
sh xchain/本机复测.sh durable-smoke
sh xchain/本机复测.sh reopen
sh xchain/本机复测.sh regression
sh xchain/本机复测.sh performance
sh xchain/本机复测.sh smoke
sh xchain/本机复测.sh browser
```

`upstream` 调用上游完整单元测试，含 4 GiB 级临时文件，启动前检查 30 GB 空闲空间。`smoke` 检查启动与退出，不下单。`browser` 用测试脚本点击签字并核账。如需自己操作，在已配置环境的终端运行 `sh xchain/本机复测.sh manual`，按[手动试用说明](clients/README.md#手动试用)完成两笔独立订单。付款失败时停止并核对该单，不自动重试。

在仓库根目录执行 `shasum -a 256 -c xchain/SHA256SUMS` 可检查本次新增及修改的源码、说明和证据。验收日志中的本机路径已作脱敏处理。
