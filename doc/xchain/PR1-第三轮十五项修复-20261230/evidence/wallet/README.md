# 买家钱包验收与复测命令

**私链未验收，禁止合并。涉及资金、钥匙、签字、脚本、恢复和创世身份，需独立专家审查。** 只使用本机回环、临时测试身份和测试币。以下记录均脱敏。两版分别指 M2、M4 扩展。

| 项目 | 本机结果 | 证据 |
| --- | --- | --- |
| 1.1、1.3、1.4 | 两版通过。逐条解密核验，未封存订单缺锁款原文和签字，保留原来源和交易号，不能重签。原机刷新、重启仍能取回原单。 | m2-mixed-projection.json、m4-mixed-projection.json |
| 1.2 | 两版通过。核对回执后独立普通付款签字通过，另一笔已封存订单按原样提交、入池并确认，单独取回完整退款单。再签新订单并重新备份和恢复，M4 另验公开记录签字。 | 同上 |
| 1.5、2.1 | 通过。真实 Chrome 和快测节点、模拟后台、跨页加密、故障注入与历史格式均复核。第一轮订单联调另见汇总报告。 | m2-browser.json、test_worker.mjs.json、legacy-workers.json、interruption.json、faults.mjs.json、interop.json |
| 2.2 | **封闭网实机没有数据。** 缺经独立核实的创世证明。两版真实浏览器签字、模拟节点受理锁款及到期退款，累计付款获模拟环境卖家程序接受。 | m2-field-check.json、m4-field-check.json |
| 2.3、2.4 | 两版通过。错误配置构建被拒，模拟节点网络名与创世指纹分别不符时拒签。快测与模拟封闭网备份不能相互导入，封闭网同名不同创世及替换外层网络名也被拒。 | network.json、两份 field-check.json |
| 4.1、4.2、4.4 | 两版真实快测逐块核对 508 到 522。508 到 516 能一起签、保存、提交并在第六次确认付款，517 到 522 新锁款及保存退款均被拒，签字记录未增加。卖家启动值 20，按本单 30 执行，同单改值被拒。 | m2-fast-check.json、m4-fast-check.json |
| 4.3 | 两版通过。第 507 块后提交，刻意推迟到第 517 块进块，双方暂停新累计付款，原交易号不变，退款在第 551 块确认。 | 同上 |
| 4.5 | 钱包回归见 1.5、2.1。卖家、提交工具的独立拒绝及两轮订单回归另见汇总报告。 | 同上及汇总报告 |
| 7.1 至 7.3 | 两个开发工具各验 9 组参数、418 个金额，实际签 43 个，拒绝 375 个。样例间隙 9,992,366 到 9,992,420 共 55 个全部拒绝。两版浏览器在锁款确认前展示范围，间隙两端输入保留原值，显示最接近金额，没有生成交易。 | quotes.json、两份 fast-check.json |

暂停线在应用层固定，首次交接时仍需通过可信渠道核对。备份与独立回执同时回退，软件无法证明其最新。旧备份切勿外传。模拟封闭网结果不能替代真实网络验收。

### 首测与复测

M4 首次快测在导入退款后等待页面结果 12 秒超时，首轮未记录明确原因。排查中发现测试脚本依赖字符串轮询，扩展内容安全策略拒绝执行。保留原安全策略，改为等待页面结果或明确错误，在独立的新临时配置中复测通过。未在原订单上重复付款。未将超时归因为节点或浏览器。

### 复测条件

在链仓库根目录执行。指定 SCRATCH、NODE_MODULES、XCHAIN_DEPS、DAEMON、CHROME 为绝对路径。使用 Node 22、现成的本机依赖、Python 3.9 以上、Playwright、cryptography、Chrome for Testing 和快测节点。测试会新建独立目录。每个启用 39568 端口的测试按顺序串行执行，勿并行。人工核对本机节点身份后再测。模拟封闭网的两个测试指纹仅用于本机模拟，不能作为创世证明。

### 第一、二轮相关回归

```sh
set -eu
umask 077
: "${SCRATCH:?}" "${CHROME:?}" "${DAEMON:?}" "${NODE_MODULES:?}" "${XCHAIN_DEPS:?}"
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export CHROME DAEMON NODE_MODULES XCHAIN_DEPS NODE_PATH="$NODE_MODULES"
export LAB="$(mktemp -d "$SCRATCH/buyer-XXXXXXXX")"
export TMPDIR="$LAB/tmp" E="$LAB/evidence"
mkdir "$TMPDIR" "$E" "$LAB/old-src" "$LAB/legacy" "$LAB/runs"
base=fbb1a415a004788fd7bb80fa9aef4b8decfd9376
git archive "$base" xchain/pr1/wallet xchain/m2/wallet xchain/m2/sdk/sdk.mjs | tar -x -C "$LAB/old-src"
node "$LAB/old-src/xchain/m2/wallet/build.mjs" "$NODE_MODULES" "$LAB/old"
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$LAB/m2"
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/m4"
esbuild="$NODE_MODULES/esbuild/bin/esbuild"
"$esbuild" xchain/review2/buyer/interruption.mjs --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/interruption.mjs"
node "$LAB/interruption.mjs" > "$E/interruption.json"
"$esbuild" xchain/m4/wallet/test_worker.mjs --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/test-worker.mjs"
node "$LAB/test-worker.mjs" "$LAB/m4" > "$E/test_worker.mjs.json"
python3 -B -m xchain.round7.legacy workers --scratch "$LAB/legacy" > "$E/legacy-workers.json"
python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" \
  --daemon "$DAEMON" --scratch "$LAB/runs" --out "$LAB/qa"
cp "$LAB/qa/wallet.json" "$E/m2-browser.json"
for v in m2 m4; do
  VARIANT="$v" python3 -B -m xchain.review2.buyer.browser > "$E/$v-mixed-projection.json"
done
```

### 第三轮专项和故障回归

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_PATH="$NODE_MODULES" NODE_MODULES CHROME DAEMON XCHAIN_DEPS
export LAB="$(mktemp -d "$SCRATCH/buyer3-XXXXXXXX")"
export TMPDIR="$LAB/tmp" E="$LAB/evidence"
mkdir "$TMPDIR" "$E"
python3 -B -m xchain.review3.wallet.network > "$E/network.json"
python3 -B -m xchain.review3.wallet.quotes > "$E/quotes.json"
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB/sdk" > "$E/interop.json"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/review1/wallet/faults.mjs --bundle \
  --format=esm --platform=node --log-level=error --outfile="$LAB/faults.mjs"
node "$LAB/faults.mjs" > "$E/faults.mjs.json"
for v in m2 m4; do
  export VARIANT="$v"
  node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v"
  python3 -B -m xchain.review3.wallet.browser > "$E/$v-fast-check.json"
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" node "xchain/$v/wallet/build.mjs" \
    "$NODE_MODULES" "$LAB/$v-field" --network xchain-pq-v4
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 2)" node "xchain/$v/wallet/build.mjs" \
    "$NODE_MODULES" "$LAB/$v-other" --network xchain-pq-v4
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m xchain.review3.wallet.browser \
    > "$E/$v-field-check.json"
done
```
