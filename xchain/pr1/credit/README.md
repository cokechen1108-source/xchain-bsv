# PR #1 信用索引与重组复验

**私链未验收，禁止合并。** 只用本机隔离的 `xchain-pq-fast-v3` 节点、新建测试身份和测试币。资金、密钥、签名、脚本和防堵预算需独立专家审查。勿传入已有节点数据、真实钱包或生产路径。

## 复现

在仓库根目录，使用 [M3 依赖](../../m3/README.md) 所列的 Python、Node.js 22、esbuild 和 OpenSSL 环境。`DAEMON` 为本分支编译出的节点程序绝对路径，`XCHAIN_DEPS` 指向 OpenSSL 依赖前缀，`NODE_MODULES` 指向安装了所需包的目录。为本次运行指定一个新的私有临时目录。脚本只在该目录创建测试节点、数据库和证据。

```sh
set -eu
umask 077
: "${XCHAIN_DEPS:?}" "${DAEMON:?}" "${NODE_MODULES:?}"
export XCHAIN_DEPS NODE_MODULES
export NODE_PATH="$NODE_MODULES"
LAB=$(mktemp -d)
export TMPDIR="$LAB"
python3 -B -m unittest -v xchain.m3.tests.test_index xchain.m3.tests.test_credit xchain.m3.tests.test_envelope xchain.m3.tests.test_incremental
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/check.mjs"
node "$LAB/check.mjs"
python3 -B -m xchain.m3.tests.acceptance --daemon "$DAEMON" --scratch "$LAB"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/pr1/wallet/reorg.mjs --bundle --platform=node --format=esm --outfile="$LAB/reorg.mjs"
python3 -B -m xchain.pr1.credit.acceptance --daemon "$DAEMON" --scratch "$LAB" --peer "$LAB/reorg.mjs" --out "$LAB/acceptance.json"
python3 -B -m xchain.pr1.credit.benchmark --daemon "$DAEMON" --scratch "$LAB" --out "$LAB/ten-k.json"
```

## 如何判读

高度 1 至 4 没有区块奖励。三节点测试用高度 5 至 12 的奖励，双节点测试用高度 5 至 9 的奖励，追块测试用高度 5 的奖励。签署前逐笔查询节点，核对区块奖励来源、锁定脚本、10 测试币金额和至少 500 次确认。1 测试币为 100,000,000 最小单位。

1. 离线测试同时覆盖两类付款与两种评价的四个组合，核对多人混合输入、签署人错配、退给买方、拆分放款、非规范签字顺序、重试和多个连接交替写入。拼接输入的样例只用于检查索引解析。真实签名与入块另由节点验证。旧 M3 三节点测试应以 `complete`、`passed=true` 结束，其中刻意无效的声明应被索引过滤。
2. [双节点测试](acceptance.py)先由同一买方用两个各 10 测试币的真实来源支付 12 测试币，再由买卖双方共签放款给卖方。前者经过履约与好评，后者绑定买方指控。检查两笔付款及评价的金额、编号、双方身份与共签地址。共签付款规则见 [CREDIT.md](../../m3/CREDIT.md)。
3. 在共同链头断开两节点。旧分支依次确认测试发放、钱包转账和付款声明。另一分支改为竞争发放，累积更多工作量。重连后须撤 3 块、接 4 块，两节点链头和四个相关输出查询结果一致，内存池为空。旧付款与声明从索引消失，先前已确认的两条评价仍在，全量重建与恢复结果一致。JS 钱包通过匿名管道载入测试备份，重载加密备份后须保留两条签字记录。`SPENT` 在本测试表示已花费或节点查不到该输出，孤块上的输出也归入此类。只有新发放的输出可用。这里测试钱包签字与备份接口，未操作浏览器界面。
4. [追块对照](benchmark.py)用真实签名更新同一测试身份 10,000 次，每块 400 条，共 25 块。节点验证并接受完整块，不测交易池吞吐。以这个历史库做基准，每次把同一份索引复制到内存 SQLite 并预热至原链头。交替测量正常追加和清空缓存后强制走旧式全量重放，各 5 次。基线用同版代码复现旧算法，未启动旧版节点。每次追加同一块、同一条新记录，计时覆盖 `sync()` 中的本地 RPC、读块、验证、写入及提交，排除准备与事后校验。记录原始纳秒和毫秒中位数。全量路径应处理 10,001 条，热路径应只处理 1 条。十次六张表的逻辑内容校验值须一致。
5. 结果只代表这台机器上的这组数据。PR #1 本次复验与其他隔离测试并行，处理器和磁盘负载会影响计时。不同磁盘、付款或评价占比、历史规模、并发读写、持续负载下的追块表现，以及真实矿机均没有本组实测数据。测试密钥、交易号和区块哈希随运行变化。
