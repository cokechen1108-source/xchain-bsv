# 第七轮第一段 · 节点、验签及打包策略复核

**私链未验收，禁止合并。涉及资金、钥匙、签名、脚本、防堵上限和创世身份的事项均需独立专家审查。**

从开发分支第六轮提交 `6a306ad56d0fa497d9707ac8505a053ca924a0d6` 开始。仅用本机回环、隔离数据和测试币。原 16 项回归首跑通过 15 项，最后一项单独重跑通过。真实封闭网运行、真实局域网地址冒用、真实矿机及满 1G 区块均没有数据。

## 结果与边界

|项目|处理和验收|证据|
|---|---|---|
|F-05 来源限速|原有限速生效。同一来源的 8 个线程合计尝试 800 次，放行 256 次，用完后另一来源仍能通过。3 轮各发 64 笔，旧对照每次全收，新程序默认分别拦 60、62、60 笔。调低到每秒 16 次后分别拦 63、57、59 笔。放行数随时序变化。单笔 128 次通过、129 次拒绝。快测每块 1,024 次、压测每块 8,336 次均通过，多 1 次均拒绝。上限未改。|[共享额度](checks.jsonl)、[第一轮](pressure-1.jsonl)、[第二轮](pressure-2.jsonl)、[第三轮](pressure-3.jsonl)、[快测边界](limits-0.jsonl)、[压测边界](limits-1.jsonl)|
|F-13 传统地址|保留原值。相同收款内容换前缀后，传统公钥地址和脚本地址都变了。只认新前缀会使已有传统地址无法按原格式识别，超出本轮允许的底层改动。新钱包有三网标记，传统地址仍不能单凭外观分网。传统地址历史使用量没有数据。|[快测](fees-verified-0.jsonl)、[压测](fees-verified-1.jsonl) 中的 `legacy` 行|
|F-17 打包白名单|快测、压测各 3 个节点。高费的非标准输出被拒，三个模板里都没有它，正常付款则按各自门槛入选。旧回归仍能手工组出含非标准输出且被节点接受的块，款项可能无法再花。未改共识。|两份费率证据中的 `selection` 行，以及[快测](policy-0.jsonl)、[压测](policy-1.jsonl)的手工组块结果|
|F-19 验签工程加固|每个线程复用验签工作区，每次重新导入公钥，离开密码库调用路径时重置工作区并清空错误。4 个线程轮换 3 把测试公钥，48 次有效均通过、48 次无效均拒绝，96 次检查错误队列均为空。旧构建入口补齐 3.5 版本检查。|[验签](contexts.jsonl)、[错误授权](m1-authorization.jsonl)、[共签](joint_node.jsonl)、[构建初测](build-guard.jsonl)、[统一检查复测](build-guard-shared.jsonl)|
|F-20 默认打包费|最低打包费默认从每千字节 1 个最小单位提高到 1,000 个，显式覆盖有效。仅影响选单。两种测试网都接收了低费节点挖出的区块。真实封闭网缺少独立核实的创世证明，实际费率和手动覆盖结果没有数据。|[快测三节点](fees-verified-0.jsonl)、[压测三节点](fees-verified-1.jsonl)、[旧显式费率组](m1-policy.jsonl)|
|F-24 来源名单|回环适配器中，点名的连接获准，原报文入池。仅同网段未点名的连接在到达节点前关闭。空名单和未列名的对外连接均拒绝。名单不能证明来者身份。|[启动与原生检查](check_peer.jsonl)、[在本机接入快测节点](joint_peer-retest.jsonl)|

### 费用对付款人的影响

每笔 3,839 字节，三笔分别付 3,838、3,839、38,390 个最小单位，快测和压测结果一致。三笔都进交易池。默认节点选后两笔，调低到每千字节 1 个选全部，调高到 10,000 个只选最后一笔。另一笔付 38,390 个但输出不合规的交易在入池时被拒。

原来按 1,000 计算的付款保持原价。未找到新链钱包按节点最低打包费自动调价的路径。手动报低价仍可能长时间等不到打包。收款和找零都要至少 10 个最小单位，不应自动扣掉小额找零。按 1,000,000,000 字节全是计费交易估算，原来约 0.01 币，现在约 10 币。实际装满成本没有数据。

## 技术附录

- `src/bitcoind.cpp` 的 `ConfigureIsolatedPQ` 在创世检查后对三种模式共用 `SoftSetArg("-minminingtxfee", "0.00001")`。快测和压测各有一台真正不传此参数的节点，另两台明传 0.00000001、0.00010000。测试用 `getsettings` 和 `getblocktemplate` 双重核对。旧辅助程序 `xchain/m1/accept.py` 和 `xchain/round7/pool_bench.py` 显式传旧低价，不拿它们证明新默认。
- `xchain/m2/wallet/wallet.html` 初值 1000，`xchain/round3/field/wallet.py` 要求传 `--rate`，`xchain/m2/sdk/sdk.py` 和 `sdk.mjs` 以字节数乘费率除以 1,000 并向上取整。测试中的 `xchain/m1/policy.py`、`xchain/m2/tests/sdk_node.py` 读取节点费率做核对。
- `src/chainparams.cpp:1599–1603` 传统地址共用 0x37、0x75，密钥和扩展密钥也共用前缀。`src/base58.cpp` 编码写入前缀、解码与当前网络匹配。改前缀会改变地址文字，未发现该编码参与创世区块计算。没有更改网络、创世或地址参数。`xchain/m2/sdk/sdk.py` 区分 `xccl`、`xcft`、`xcld`。前缀对比用固定公开样本离线编码，未启用旧地址接口。
- `src/validation.cpp` 的 `TxnValidation` 经 `pq::StandardOutputs` 检查输出，非标准输出以 `pq-nonstandard-output` 拒绝。`src/rpc/mining.cpp` 创建模板，`src/mining/journaling_block_assembler.cpp` 从交易池日志取普通交易。`src/txmempool.cpp` 对回滚出的块交易重新送验，另行恢复原池条目。本轮对回滚路径只核源码，实际重组结果没有数据。
- `src/script/pq_signature.cpp` 复用线程私有的 `EVP_PKEY_CTX` 与 `EVP_MD_CTX`，每笔重新初始化。导入失败释放导入上下文，摘要重置失败就释放，退出时 `ERR_clear_error`。签名消息、有效条件、缓存和计次规则未改。探针链接真实构建库，禁用写缓存，预先放入线程错误再核验。
- `configure.ac` 同时要求 `libssl` 和 `libcrypto` ≥ 3.5，并在有、无 `pkg-config` 两条路径汇合后编译检查实际头文件。实装 3.6.5，模拟 3.4 版本标记拒绝、3.5 标记通过。节点用 CMake 构建成功。缺少 Autoconf 工具链和旧版实库，旧构建入口端到端及真实 3.4 安装结果没有数据。

### 构建、复测与失败留痕

按仓库 `xchain/review5/README.md` 配置构建环境和 CMake 参数，使用全新隔离目录及本地依赖。`BUILD` 为本轮构建目录，`DAEMON` 指向其中 `src/bitcoind`，`LAB` 为本轮测试目录，`E` 为本组输出目录。`BEFORE` 是第五轮沿用的第一轮前对照程序，限速对照不代表第六轮的数值。

- 本轮节点 SHA-256 为 `c155d4bfed7951c7aecbff7a992635a58e754d3143f15be7f4ea38cf01d629f0`。
- 对照节点 SHA-256 为 `2cd254f8bf681171d3590d788db1535995220fcac6f0849b38552a833e97ffd2`。

```bash
ninja -C "$BUILD" -j6 bitcoind bitcoin-cli
python3 -B xchain/review7/node/build_guard.py
python3 -B xchain/review7/node/contexts.py --build "$BUILD" --scratch "$LAB"
for n in 0 1; do
  XCHAIN_BENCH8336="$n" python3 -B xchain/review7/node/policy.py --daemon "$DAEMON" --scratch "$LAB"
done
```

另按 `xchain/review5/regression/README.md` 原 16 项命令执行，含[原样本对照](policy-comparison.jsonl)。第一遍[退出码](exit.jsonl)最后一项 `joint_peer` 在本机回环连接时报 `Errno 49`，首轮总检查因此未过。保留[当时的部分记录](joint_peer.jsonl)和[报错与重试状态](retest.jsonl)。原因未确认。仅该项用原命令 `python3 -B xchain/review2/peer/joint_peer.py --build "$BUILD" --scratch "$LAB"` 在新建用例目录重试通过。[合并重试后的退出码](final-exit.jsonl)独立记录 16 项通过。

新增费用测试初版误以为 `validateaddress` 可用，[首次输出](fees-0.jsonl)和[错误记录](initial-status.jsonl)显示隔离节点按规定拒绝。调整测试为断言拒绝并离线比较地址，两网均通过。未改接口、放宽限制或绕开创世检查。

只读复核本批归档可运行 `python3 -B xchain/review7/node/verify.py "$E"`。该命令核对原始失败、重试结果及关键字段，不启动节点。
