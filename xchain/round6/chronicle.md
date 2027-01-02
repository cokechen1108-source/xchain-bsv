# 第六轮第 1 项 · Chronicle 从第 1 块启用

**私链未验收，禁止合并。脚本与共识参数需独立专家审查。**

[三网共同参数](../../src/chainparams.cpp#L1604)中，封闭网、快速网和压力网的 Chronicle 高度均从第五轮 `b7127c0` 的 15,000 改为 1，Genesis 仍在高度 1。上游 [初始化](../../src/init.cpp#L2613)会读取 `-chronicleactivationheight`，但 [xChain 启动白名单](../../src/bitcoind.cpp#L57)拒绝该项，亦不接收自定义配置文件。封闭网仅构造未封印参数对象，没有启动封闭网。

## 普通 BSV 脚本与实际可花费性

[独立测试程序](chronicle.cpp)分别链接两版正式构建的库。高度 1、2、73 各跑三网，使用对应时代的标准脚本标志和同代输出标志，数字长度使用共识参数。两版 [脚本解释器](../../src/script/interpreter.cpp#L34)结果如下。

| 检查项 | 第五轮，启用高度 15,000 | 第六轮，启用高度 1 |
| --- | --- | --- |
| `OP_SUBSTR` 截取 b、`OP_2MUL` 得 6、`OP_2DIV` 得 3、`OP_VER` 读出版本 1 | 四项均未通过 | 四项均通过 |
| [脚本数字共识上限](../../src/configscriptpolicy.cpp#L82) | 750,000 字节 | 32,000,000 字节 |
| 普通公钥锁，临时密钥实际签名和执行 `OP_CHECKSIG`，严格编码和分叉标志打开，摘要类型 `0x61` | `Illegal use of SIGHASH_CHRONICLE` | 通过 |
| 版本 1，推入整数 1 时故意使用非最短编码 | `MINIMALDATA` 拒绝 | 仍拒绝 |
| 版本 2，同一非最短编码 | `MINIMALDATA` 拒绝 | 通过 |

两版都另在快速网第 1 块参数下用 `OP_BIN2NUM` 跑到精确上限，再多 1 字节即拒绝。默认策略参数仍为 10,000 字节。非最短压栈只验证这一项宽松条件，不能从它推断所有交易都能更改解锁脚本。

[本机双节点](chronicle_node.py)用成熟的抗量子输入支付到两个普通输出，分别为 `OP_1` 和 `OP_3 OP_2MUL OP_6 OP_EQUAL`。[交易池策略](../../src/validation.cpp#L1053)拒绝这笔交易，返回 `pq-nonstandard-output`。直接组块后，两个快速网节点都在高度 505 查到两个输出。逐个提交空解锁花费，交易池和候选区块都返回 `pq-key-lock`，链尖未变，输出仍在。两种普通输出都能写进区块，**按当前规则均无法花费**，不要向它们付款。

## 四项抗量子检查

1. **摘要标志。** [抗量子格式检查](../../src/script/pq_signature.cpp#L57)对单签及共签的每一份都要求 `ALL | FORKID`，即 `0x41`。逐份改为 `0x61` 后均被 `CheckForm` 拒绝，原因为 `pq-encoding`。普通脚本承认新摘要标志，没有改变这一限制。
2. **编码与验签。** [专用检查器](../../src/script/pq_signature.cpp#L96)读取真实交易版本，核对算法、长度和固定摘要标志，使用 `SignatureHashBIP143` 以及网络与创世域验证 ML-DSA-44。两版使用同一组版本 1 样本，单签、共签均通过，每次仅破坏其中一份签名均为 `pq-signature`。普通签名的 [摘要选择](../../src/script/interpreter.cpp#L2114)不替代抗量子路径。
3. **输出时代。** [输入检查](../../src/validation.cpp#L2915)按输出所在高度计算其时代，未确认输出使用花费高度，再加上 [逐输入标志](../../src/policy/policy.h#L225)。用 8 组快速网样本分别组合两种输出时代、两种全局时代和交易池或区块标志，每版 64 行逐一相同。16 行通过，24 行拒绝编码，24 行拒绝签名。这里包括人为指定的跨时代组合。新链启用前没有可用的普通交易输出可做跨时代实链花费。
4. **过渡期与清池。** [xChain 启动设置](../../src/bitcoind.cpp#L182)强制 Genesis 宽限为 0，Chronicle 沿用 [默认 72](../../src/policy/policy.h#L133)。[开区间判断](../../src/protocol_era.cpp#L106)覆盖候选高度 1 至 72，第 73 块退出。高度 0 数值上也在区间内，但创世块没有普通用户交易。[交易池复查](../../src/validation.cpp#L1381)只在首次失败后切换全局时代标志，即使复查通过也只可能减轻处罚，交易仍拒绝。上述 64 行中切换标志没有改变结论。早期没有成熟奖励，没有真实有效花费触发复查的数据。

   [切换处理](../../src/validation.cpp#L4132)比较 `h` 与 `h+1`，连接和断开链尖时均有调用点。高度 0 对应 0→1，原来只有 Genesis 命中，现在 Genesis 与 Chronicle 同时命中，两个条件共用一个分支。测试从两版源码原样提取此函数，用计数器替代清理目标。高度 0 对交易池、脚本缓存和存在的日志变更集各清一次，高度 1、2、72、73 各为零次。真实快速网两端高度 0 和 1 的交易池都为空，非空池清理的实际影响没有数据。该测试没有模拟存量链滚动升级。

同时读取第六轮 `CreateChainParams` 的奖励成熟参数。BSV 的 main、test、regtest、stn 均为 100，xChain 三网均为 500。快速网首次正奖励在第 5 块，最早第 505 块才能花费。

## 复现与证据

在仓库根目录使用两版已构建完成的可信 Ninja 目录和快速网 SDK 环境。`BUILD` 指当前目录，`BASELINE` 指第五轮构建，`SCRATCH` 指专用临时目录。第七轮起两边使用各自网络的合成签名，按原检查条件比较结果。

```sh
python3 -B -m xchain.round7.regress eras before --build "$BASELINE"
python3 -B -m xchain.round7.regress eras after --build "$BUILD"
python3 -B -m xchain.round6.chronicle_node --daemon "$BUILD/src/bitcoind" --scratch "$SCRATCH"
```

前两条命令使用[对照驱动](chronicle.py)构建独立测试程序，不替换节点。第三条命令仅在本机回环快速网运行。对应验收记录为 `chronicle/eras.json` 与 `chronicle/node.json`。命令行拒绝测试及抗量子交易实际入块回归另见第六轮总报告。
