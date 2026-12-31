# 买家锁款备份复验

**私链未验收，禁止合并。资金、钥匙、签字、脚本及防重签存储需独立专家审查。**

## 首次锁款中断后如何操作

在 M2 或 M4 的钱包内页解锁，查看“锁款中断核账”。钱包自动从加密记录定位上次操作，查询本机节点，不会自动签字、导出订单或广播。核对原网页、资金来源、双方地址、金额、退款高度与手续费。保留原设备和原件，每次发生变化后都应重新导出备份，并单独保存最新核对凭证。备份内的原始锁款只能由本人保管，禁止传给卖家、普通网页或其他人。

| 钱包上次停在哪里 | 怎么办 |
|---|---|
| 只保存了确认内容 | 核对后可以按原条件继续，也可以取消。只有此时允许取消。 |
| 已开始签字，锁款签字没有保存 | 若本版本的加密记录证明没有交出，且原资金可用、时间充足，阅读说明并勾选后继续原单。无法核实就停止，不要另签。 |
| 锁款已保存，退款签字还没有保存 | 锁款交易号固定，继续时只完成原退款请求。如果退款签字曾中断，也需要先看说明再确认。 |
| 退款请求已保存 | 只取回原请求给卖家。卖家返回完整退款单后，钱包验签并保存成功才会交出锁款。 |
| 完整退款单已保存 | 可以核对并取回原始订单包。要不要交本机转发程序提交，由买家决定。 |
| 已经准备交出订单包，发送结果未知 | 先查链和等待区。待确认时不要重发，已确认时核实交付窗口。原资金依然可用且时间足够，才允许取回原交易。禁止加费或重签。 |
| 旧版只剩占用标记 | 用钱包转账表中的原资金交易号、输出序号和金额比对旧标记。即便资金看起来可用，也不能证明从未签过。找原设备保存的完整订单包，导入核验，或向卖家索取原退款单走单独退款流程。 |

若原来源已被另一笔交易确认花费，可导入那笔直接付款的完整签字结果 `{plan,share,transaction}` 核对。同一笔锁款的完整原包应包含 `lockPlan`、`lockShare`、`transaction`、`refund`，并保留原 `pause`。已再次花费的交易可补充确认高度。证据不符、节点断开或链头变化时，保留现场并在恢复后再查。无法找回的签字不能凭空生成，退款不保证成功。此限制不影响其他来源与全钱包加密备份。

## 实现边界

`xchain/pr1/wallet/orders.mjs` 和 `reconcile.mjs` 通过原加密签字历史追加记录。首次交出退款请求之前依次写入 `approved`、`signing`、`pair`、`refundSigning`、`offer`、`sendingOffer`。完整退款核验后写入 `sealed` 和 `sendingLock`。其中 `pair`、`offer`、`sealed` 保存相应原文，其他阶段使用 `op=attempt`，包括核账、旧标记转换、取消与补件。扩展在继续前回读密文和头部，独立核对凭证绑定整条历史。新备份保留未完成订单和已保存原文，旧备份原件不变。不要把旧版只剩哈希的 `pairIntent` 当成未签字，也不要清除存储来绕过限制。

只读查账沿用本机 `/source`。额外的 `lockId`、`height` 只用于查询已知订单或核对确认高度。原文未落盘且原资金消失时，先确认该资金原来所在块的交易编号仍有效，同时核对含等待区和不含等待区的未花费记录。单凭查不到或一次超时无法认定已花费。切换设备前务必先停用旧设备。旧账本和凭证一起回退、恶意提取本地签字或其他设备私下使用同一把钥匙的风险仍在。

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
"$esbuild" xchain/review1/wallet/faults.mjs --bundle --format=esm --platform=node --outfile="$LAB/faults.mjs"
node "$LAB/faults.mjs" > "$E/faults.json"
python3 -B -m unittest -v xchain.review2.buyer.test_reconcile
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

- `faults.json` 在上述八个步骤的写入前、写入后分别中断。模拟恢复过程再次中断、未读回、未保存不交出、旧哈希标记、导入补件、已确认的其他花费和原单重发。用真实测试签字和加密，节点、磁盘及中断为模拟。
- `interruption.json` 核对 32 条的存储页边界、每条原密文、完整备份、凭证、同序号不同历史和较早历史。旧分账记录用于历史兼容性检查，新交易按当前冻结规则处理。
- `m2-mixed-projection.json` 与 `m4-mixed-projection.json` 使用本机快测节点和 Chrome。通过查账程序模拟锁款已保存、尚未生成退款请求时的断连。换空白配置恢复，继续原退款请求，再恢复原件，手动提交同一笔锁款，核对等待区和最终确认。另检查升级老资料、恢复其他订单、直接付款以及 M4 公开记录。
- `m4-worker.json` 模拟 Chrome 首次锁款原文保存失败，验证迁移到空白配置后只读、凭证核对与按原条件继续。其他订单仍可使用。真实资金、跨机、真正断电和硬件防回退没有数据。
