# M2 本地挖矿与轻验证

默认仅在本机运行快测 A 网 `xchain-pq-fast-v3`。矿池从节点读取候选交易，核对顺序、字节、奖励与手续费。软件矿工只连接本机矿池。矿池先让节点检查候选块，再提交并核实它已成为最新块。奖励付给一个抗量子测试地址。

轻验证从当前网络绑定的创世块开始，核对区块头链接、当前网络的难度规则、工作量和时间，再验证交易收录、指定输出的金额与收款脚本。只有累计工作量严格增加才切换分支。每次切换后必须在新分支上核对旧收款证明。证明只说明交易被所选链收录，不能说明该笔钱现在仍可花，也无法保证交易永不回滚。

**共识、资金、密钥、签名、脚本和防堵预算需独立专家审查。** 跨机器、真实矿机和 24 小时自然出块没有数据。未提供生产矿池的账户结算。

## 附录 A　复测入口

在仓库根目录执行。设置 `XCHAIN_DEPS` 指向装有 OpenSSL 3.5 或更高版本的本地依赖前缀，`DAEMON` 指向本分支正式构建的节点，`SCRATCH` 指向本轮临时目录。下列命令新建隔离节点目录，生成一次性测试密钥，结束后停止节点，保留链数据和日志。

```sh
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
python3 -B xchain/m2/mining/check_pool.py --daemon "$DAEMON" --scratch "$SCRATCH"
```

验收序列如下。

1. 在 `127.0.0.1` 组建 A–B–C 原生 P2P 网络。A 预挖 5 块，随后矿池在高度 6 至 505 连出 500 块。核对 Stratum V1 的订阅、授权、难度、任务和提交，验证异常授权、低难度、重复及过期提交遭拒。
2. 核对第 6 块奖励有 499 个确认时，交易池和候选块均拒绝提前花费。在 500 个确认时，通过 Python SDK 生成的同一签名交易成功传播并被矿池打包，同时核对另一笔交易及两笔手续费。
3. 核对区块头和交易收录正反例。离线节点 C 从高度 505 构造一条花费同一输出的分支。先验证等工作量不切换，随后验证更高工作量触发节点重组、旧收款证明失效和替代交易得到两个确认。最后关闭网络重启 A，验证高度 507 与交易状态保留。该次启动会将最大外连数降至零。
4. 输出逐行 JSON。末行的 `case=complete` 和 `status=passed` 表示全部断言及节点退出成功。

## 附录 B　独立运行矿池和软件矿工

在两个终端通过环境变量设置相同的临时测试口令 `XCHAIN_STRATUM_PASSWORD`，仅限 16 至 128 个 ASCII 字符。使用新测试钱包的单签收款地址设置 `TEST_ADDRESS`。矿池会创建三台本地节点，`--data` 指定的目录必须尚不存在。矿池启动成功后，读取标准输出中的 `port` 用于矿工。

```sh
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
python3 -B xchain/m2/mining/stratum.py --daemon "$DAEMON" \
  --data "$SCRATCH/cli" --address "$TEST_ADDRESS"
```

```sh
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
python3 -B xchain/m2/mining/stratum_miner.py --port "$PORT" --blocks 5
```

命令行示例预挖 1 块，再挖 5 块到高度 6。第 1–4 块不发补贴，避免把原链不可动用的创世补贴发给矿工。第 5 块起首期每块补贴 10 测试币。

在矿池所在终端按 Ctrl+C 停止矿池及节点。本机演示只用回环地址和一次性测试凭据。软件矿工无需节点 RPC 访问权。

封闭网 `xchain-pq-v3` 另按[双机联调手册](../../round3/field/README.md)准备同一份已求解的创世证明。现场人员先启动两台带 `-pqgenesis` 和 `-pqlan` 的节点，核对链尖和对等连接，再以 `--field` 启动独立矿池。该模式不预挖，份额难度固定为 262144，区块难度跟随节点模板。Stratum V1 是明文协议，仅限不接公网的封闭网。

## 附录 C　来源与接口

从 `archive/old-16-item-lab` 选择性移植 `stratum.py`、`stratum_miner.py` 和 `light.py`，以 `xchain/m1/accept.py` 负责节点生命周期，使用 `xchain/m2/sdk` 生成单签测试奖励地址并签署花费。独立轻验证入口为 `light.Headers.prefer` 和 `light.Headers.receipt`。轻验证按[网络配置](../pq_network.py)选择创世块和工作量规则，无节点 RPC 依赖。快测 A 和回环压测 B 使用各自的创世块，难度位固定为 `0x201fffff`。只有封闭调难网从 `0x1a0290ef` 起步，第 148 块起复算上游滚动难度。
