# 测试链订单操作和第三轮复验

**私链未验收，禁止合并。** 仅限本机隔离测试币。资金、钥匙、签字、脚本、签字次数上限检查和创世身份需独立专家审查。

## 买家、卖家和运维须遵守的十条规则

1. 买家保留原设备和浏览器资料。缺少锁款原文的备份恢复后先只读，核准独立回执后只有缺原文的那笔订单继续受限。原设备丢失时人工核账，切勿重签。
2. 每笔退款单验签并保存后，立即单独保存这笔的完整订单包和退款单。完整订单包不发给卖家。
3. 所有退款单都保存后，重新下载完整加密备份，另存对应的最新回执，分开保管。相同序号也要核对完整指纹。只保留一个可以签字的副本。
4. 退款单保存前不得广播锁款。卖家一旦失联，资金可能卡住。
5. 旧版下载的备份可能仍含锁款原文。妥善保管，不要外传。
6. 卖家把最新结账回执放在账本目录和账本备份范围以外，最好放到另一块盘。使用最新一份，迁移前停签、留原件并独立核账。
7. 卖家只用一份活动账本，只开一个可以签字的实例。禁止整套回退、复制成两套运行，迁移后旧原件只能只读存档。
8. 回执和账本一起回退时，软件无法识别。保护好独立回执，无法证明最新时先停签。
9. 封闭网双方都要列出允许的对端地址。地址名单不能证明设备身份，须另核双方身份和创世证明。
10. 提前发出不等于保证到账。时间不足就暂停交付，不移动退款高度。出现中断先核对原交易，禁止自动重复付款。

详见[买家备份、联网和报价](wallet/README.md)、[签单和提交](../review1/wallet/README.md)、[卖家迁移](../review1/orders/README.md)、[加入已有链与恢复限制](../review1/ops/README.md)、[现场钱包](../round3/field/README.md)及[信用索引与直付](index/README.md)。

## 从仓库根目录复测

沿用本机离线依赖。准备支持 ML-DSA-44 的 OpenSSL、Python 与 Playwright、Node 22、扩展打包用的依赖和隔离 Chrome。导出 `XCHAIN_DEPS`、`NODE_MODULES`、`CHROME`、`DAEMON` 和 `LAB`，分别指向依赖前缀、依赖目录、浏览器可执行文件、已校验快测程序和专用空目录的绝对路径。所有固定端口测试串行，新的运行使用新的目录。禁止用真实用户资料、真实资金或任何外部节点。

```sh
set -eu
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
export PYTHONDONTWRITEBYTECODE=1 NODE_PATH="$NODE_MODULES"
export TMPDIR="$LAB/tmp" E="$LAB/results" S="$LAB"
mkdir "$TMPDIR" "$E"
shasum -a 256 "$DAEMON"
python3 -B -m xchain.review1.orders.check_sdk > "$E/sdk1.json"
git show fbb1a41:xchain/m2/sdk/sdk.py > "$LAB/old.py"
BASE_SDK="$LAB/old.py" python3 -B -m xchain.review2.sdk.check > "$E/sdk2.json"
(
  # 合成指纹仅用于离线用例，绝对不能作为现场证明。
  export XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)"
  python3 -B -m unittest -v xchain.review3.ops.test_field
  python3 -B -m unittest -v xchain.round4.backup_test xchain.round6.backup_test
  python3 -B -m unittest -v xchain.review1.ops.test_start xchain.round3.test_genesis xchain.round4.field_tests xchain.round5.clock_tests xchain.round5.identity_tests xchain.round6.time_tests xchain.round3.field.test_field.OfflineTests.test_stratum_loopback_mock_rpc_and_journal
  python3 -B -m xchain.round6.pool_window
)
python3 -B -m xchain.review1.ops.test_channel
python3 -B -m xchain.review1.ops.exercise --daemon "$DAEMON" --scratch "$LAB"
for VARIANT in m2 m4; do
  export VARIANT EXTENSION="$LAB/joint-$VARIANT"
  node "xchain/$VARIANT/wallet/build.mjs" "$NODE_MODULES" "$EXTENSION"
  if [ "$VARIANT" = m4 ]; then export DELAY=1; else export DELAY=0; fi
  python3 -B -m xchain.review1.wallet.acceptance
done
unset DELAY
python3 -B -m xchain.review3.joint.order > "$E/order.jsonl"
```

主单用 M4 真实扩展内页签字和卖家本地程序，同一快测节点、两个独立数据库。原索引关闭后另起进程，从空库重建并对照。两笔对照单用 Python 工具在同一条快测链上签字。对照分账按已有规则平分扣费后金额，奇数余一个最小单位。验收输出只记公开测试编号、金额、指纹、步骤与状态。关闭后不要上传临时目录。

## 早期验签上限与接入回归

使用前两轮的本机编译目录和已核验的两版程序。`BEFORE` 为第一轮修复前的对照程序，`AFTER` 为本轮复用的 `DAEMON`，`BUILD` 为其构建目录，`LAB` 使用新的空目录。环境需可用 Ninja、编译器、OpenSSL 及原构建依赖。原生检查使用独立临时路径。仅以进程环境选择既有压力测试链，未调整任何上限。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export AFTER="$DAEMON"
shasum -a 256 "$BEFORE" "$AFTER"
python3 -B xchain/review1/limit/checks.py --build "$BUILD" --scratch "$LAB"
for n in 0 1; do
  XCHAIN_BENCH8336="$n" python3 -B xchain/review1/limit/limits.py --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
for sample in 1 2 3; do
  python3 -B xchain/review1/limit/pressure.py --before "$BEFORE" --after "$AFTER" --scratch "$LAB"
done
python3 -B xchain/m1/isolation.py --daemon "$AFTER" --scratch "$LAB"
for check in check_peer joint_peer; do
  python3 -B "xchain/review2/peer/$check.py" --build "$BUILD" --scratch "$LAB"
done
```
