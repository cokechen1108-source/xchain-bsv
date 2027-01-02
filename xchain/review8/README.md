# 第八轮本机回归和只读清点

**私链未验收，禁止合并。** 只在本机隔离环境使用测试币和临时测试身份。资金、钥匙、签字、脚本、防拥堵上限和创世身份均需独立专家审查。

## 一条命令

从仓库根运行。`LAB` 是本人独占、权限 0700 的绝对路径。用独立空目录，预先核对磁盘和内存。留足本组新增占用和至少 20 GiB 系统余量。若其他测试正在运行，等本机 39566 至 39568 端口空闲再运行。不得停止别人的进程。程序不装依赖，不拉取外部仓库。

```sh
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE WALL_FOCUS
export PYTHONDONTWRITEBYTECODE=1 NODE_PATH="$NODE_MODULES"
python3 -B -m xchain.review8.regress --scratch "$LAB"
```

- 导出 `DAEMON` 为第七轮 macOS 本机节点，`BUILD` 为对应构建目录，`BEFORE` 为第一轮比较用的旧节点。精确二进制指纹见 [regress.py](regress.py)。不一致时停止对应组。不同平台的构建不得冒领为本次验收。
- `XCHAIN_DEPS` 指向已核实的 OpenSSL 依赖前缀。使用已有 Node 22、esbuild、浏览器依赖和 Playwright。`NODE_MODULES` 是依赖目录，`CHROME` 是专用 Chrome for Testing 的可执行路径。若 Python 环境不同，将 `WALL_PYTHON` 设为可加载 Playwright 的解释器，`CHANNEL_PYTHON` 设为可加载现场通道依赖的解释器。本次两项均用 `/usr/bin/python3`。命令行 Python 需可加载项目依赖。
- 仓库须有对应历史对象。`history` 将第一轮取自 `fbb1a41`，第五、六轮取自 `6a306ad`，第七轮取自 `b7349a8`，在各自独立导出目录中运行原校验。`self` 人为制造失败、缺依赖和历史副本改动，只有三个都能识别才通过。
- `application` 在当前代码运行应用同事的九条原命令。需保留 `~/Downloads/xChain-fbb1a41-评审与复现实验` 原包。材料缺失、文件变化、额外失败都不能算通过。第 1 条只认可登记过的四处旧指纹，第 7 条要证明部分和全额付款实际都被接受，第 9 条要证明原模拟环境缺少会话存储。诊断另起进程，不写回原件。适配用例由 `original` 执行。
- `node` 覆盖限额、压力、隔离与费率等回归。`start` 为启动和对时，`seller` 为卖家账本，`wall` 为钱包与浏览器，`core` 为输出检查、费用、连接、断点及额外快测样本。`original` 包括现场门禁、矿池、网关、长轮询、索引、适配副本等第七轮现行测试。
- 大块用 `probe single joint manual load pool6 route spill`。依次为探针、单签、共签、直接入块、压测网普通打包、第六轮矿池、约 242 MB 和约 507 MB 完整流程。`single joint manual probe load pool6` 沿用高于 22 GiB 门槛，`spill` 预留 27.2 GiB 以上，`route` 至少按 21.6 GiB。每次先在工作区按实际新增峰值复查容量，可用 `--groups spill` 等分组运行。保留已运行组的节点状态和原始证据，不能为了跑下一组降低门槛。
- 第八轮审查后，正式容量按每笔合计最多 2,048 个输出评估，包含找零和备注。`load pool6 route` 各用 1,478 笔，`spill` 用 3,104 笔，每笔 2,047 个付款输出和一份备注。目标分别为 241,662,084 和 507,522,840 字节，目标不算实测。压测网每块仍限 8,336 次验签，另外两网 1,024 次。旧的每笔 9,000 输出记录（含 500 笔、1,050 笔两组）是特殊压力样本，不能作为当前容量结果。`manual` 绕开正常入池，仅验证节点接收和读回，不能代表常规打包。
- 输出在新建的 `r8-*/summary.json` 和 `categories.json`。三类分列，`known-difference` 是已重现差异，`not-run` 没有数据，`partial` 仅部分运行，均不得折算为通过。`--groups original --only field longpoll` 只复测指定项，其他保留未运行。运行中的原始输出只留在本人本机，禁止原样上传。

## 怎样读验收结果

看 `categories.json` 的 `scope`、`result`、`passedGroups` 和 `exit`。完整运行标为 `full`。只选部分组、指定 `--only` 或钱包组继承了非空 `WALL_FOCUS` 时标为 `focused`。分批记录保留各自结果，不能相加当作一次完整验收。

| 统一入口退出码 | 结论 |
| --- | --- |
| 0 | `passed`，全部规定组、组内规定项目都通过。 |
| 3 | `incomplete`，定向补测或未全部通过。未运行、漏项、缺依赖、空间不足、已知差异都不能算通过。 |
| 1 | `failed`，有实际失败、校验不符或证据无效。即使同时有漏项，失败也优先。 |

例如 `--groups start seller` 两组全部通过时，两组会列入 `passedGroups`，总退出码仍为 3。若入口未生成本次结果文件，不能据此判断通过。维护时增减用例需同步更新入口及钱包组的规定项目清单。用 `python3 -B -m unittest -v xchain.review8.test_regress` 可离线核对退出规则，仅模拟子任务，不代表跑过真实回归。

## 现场入口

[专用节点与检查](../review1/ops/README.md) · [卖家、恢复与升级](../review1/orders/README.md) · [专用钱包启动及市场边界](wall/README.md)

矿池将断开原因写到标准错误。`stage` 表示步骤，`elapsed_ms` 表示这一步耗时。`started_sending` 表示已进入业务请求发送阶段，不能确认时为空。预检查、交块和验链头分开记录。断连后不会重发，不要把失去回复当成成功。先按区块编号只读查链。输出检查失败整份任务作废，可能暂时取不到可用任务。前四块无补贴，矿池只允许规则计算的零奖励及规定的收款脚本。

## 费用和只读清点

`sdk.fee_check(size, fee, minimum)` 与 `feeCheck(bytes, fee, minimum)` 供无界面开发包调用。前两个参数为签好后的字节数和整笔实际费用，最后一个为节点每千字节价格，单位均为最小单位。未读到价格时传空值。签字前展示返回的 `message`，若 `low` 为真须由用户明确接受风险。不得自行重签或调价。命令行钱包在等候确认时限时 600 秒。

```sh
python3 -B -m xchain.review8.core.inventory --network xchain-pq-fast-v4 \
  --ledger "$LEDGER" --public "$PUBLIC_JSON" --data "$DATA" --port "$RPC_PORT" --mempool
```

可单独使用 `--public`（可重复）、`--ledger`，或用 `--data --port --mempool` 清点本机等待区。请输入绝对路径。支持卖家订单目录、公开完整订单包、已拼装交易对象和数组。只核对可读的订单与指纹，不判断整本是否最新，不授权恢复。未拼装的单方付款没有交易编号。只有公开原文而无来源证明时，手续费来自文件声明，不据此认定到账。等待区优先取节点大小和费用，类型只能从锁定时间推测时会标明。未取得确认证据时链上状态写「没有数据」。异常条目计入 `incomplete` 并非零退出，其他可读项仍显示。历史输出警告不阻止查看。
