# 买家锁款备份复验

**私链未验收，禁止合并。资金、钥匙、签字、脚本及防重签存储需独立专家审查。**

只用本地快测网、临时测试钥匙和测试币。M2、M4 共用签字后台与下载页面。未封存时，备份保留已占用的来源、原锁款编号和退款计划。锁款原文和签字留在原机。缺原文的订单在恢复后继续占用输入，原设备丢失须人工核对。买家自行读取本机扩展存储、使用旧备份或另行操作密钥的风险仍在。

**请保留原机，逐笔另存已封存的订单包和退款单。** 恢复后先只读。核对独立回执的序号和完整历史指纹后，只有缺原文的订单继续受限。原来源与锁款编号保留，不能取出、重签或换交易号。请人工核对。其他已封存且尚未广播的订单可按原规则取回完整订单包。已上链锁款的共同输出经核账仍可用时，可以单独取回对应的完整退款单。全部封存后重新保存完整备份和独立回执。详见[备份与回退防护](../../round6/backup.md)。

## 本机复验

在仓库根目录使用已有的 Node 22、扩展构建依赖、Python 3.9 以上、Playwright、Chrome for Testing、Python cryptography、OpenSSL 和本轮节点。指定独立的临时父目录 `SCRATCH`。先确认 `127.0.0.1:39568` 空闲，按顺序执行浏览器测试。用本地 Git 对象构建基准 M2 扩展，不切换分支。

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
node "$LAB/test-worker.mjs" "$LAB/m4" > "$E/m4-worker.json"
python3 -B -m xchain.round7.legacy workers --scratch "$LAB/legacy" > "$E/legacy-workers.json"
python3 -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" \
  --daemon "$DAEMON" --scratch "$LAB/runs" --out "$LAB/qa"
cp "$LAB/qa/wallet.json" "$E/m2-browser.json"
for v in m2 m4; do
  VARIANT="$v" python3 -B -m xchain.review2.buyer.browser > "$E/$v-mixed-projection.json"
done
```

## 核查内容

- `interruption.json` 使用真实加密与签字，模拟存储及节点。第 32 条为锁款，先让下一条退款请求写入失败，再模拟退款封存失败。检查首 31 条密文保持原样，后续导出跨页重建摘要链，中断后没有补签锁款。另测替换记录、篡改计数和认证头、回退旧历史、同序号不同历史。
- `m2-mixed-projection.json`、`m4-mixed-projection.json` 使用真实隔离节点和 Chrome。先用基准 M2 下载旧备份，再用新扩展恢复并签第二笔。Python 独立解密每次下载的种子封装、认证头和所有记录，核对来源、原锁款编号、交易字节、签名、计数、链式摘要和回执。覆盖首次五次导出、只读恢复、回执确认及重启、封存时中断另一个导出、混合备份恢复、完整备份恢复、从混合备份取回已封存订单并提交锁款入池及确认、单独取回退款单。再次签普通付款及另一笔订单，M4 另签公开记录。检查重复备份及恢复时缺原文的旧订单仍受限。卖家用本地 Python SDK 签测试退款。后台结账和真正提交退款另见[第一轮钱包验收](../../review1/wallet/README.md)。
- `m4-worker.json`、`legacy-workers.json` 使用模拟 Chrome 接口和本地旧版写入代码。`m2-browser.json` 使用真实隔离节点和 Chrome。真实资金、跨人跨机、硬件防回滚和真矿机没有数据。不要分发临时浏览器配置、节点目录、密码、备份或原文。
