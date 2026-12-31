# 共签订单的本机操作与复验

**私链未验收，禁止合并。资金、钥匙、签字、脚本、恢复和原文提交均需独立专家审查。** 浏览器扩展和下方操作示例只在第 4 版快测网验证过，测试币无价值。买卖双方使用不同的临时身份。普通共同存款没有预签退款，不能替代共签订单。

## 先核对网络和独立回执

卖家后台、控制台及买家本机提交工具支持第 4 版快测网和封闭网。压测网和未知网络一律拒绝。每次切换网络都须重启工具，严禁跨网复用账本、身份或交易包。

- 快测按下文操作，先取消 `XCHAIN_BENCH8336` 和 `XCHAIN_FIELD_GENESIS`。卖家按[账本手册](../orders/README.md)先准备目录外的独立回执位置，所有命令都带 `--receipt`。
- 封闭网按[现场手册](../../round3/field/README.md)使用专用账号和本机节点，先独立核实创世证明，把该指纹设置为 `XCHAIN_FIELD_GENESIS`，不得直接信任节点自报的值。卖家控制台在子命令前加 `--network xchain-pq-v4`，初始化也须提供节点目录和端口。买家在下方两条 `relay` 命令末尾加 `--network xchain-pq-v4`。只接收同网、同创世身份的已签订单。指纹缺失、无效或核对不符时停止。
- 封闭网实机订单没有数据。按[第三轮钱包说明](../../review3/wallet/README.md)单独构建封闭网扩展。构建时设置独立核验的 `XCHAIN_FIELD_GENESIS` 并加 `--network xchain-pq-v4`。同一身份环境的查询代理显式选择 `network='xchain-pq-v4'`。快测扩展与封闭网扩展不能互导备份。卖家程序自己不监听端口，下面的只读代理仅供本机买家扩展查询。

## 启动和核账

从仓库根运行。先按 [M2](../../m2/wallet/README.md) 或 [M4](../../m4/wallet/README.md) 构建测试扩展，使用支持 ML-DSA-44 的 OpenSSL 和装有 Playwright 的 Python。先核对隔离快测节点与创世指纹，`DATA` 指向本账号独占的快测节点根目录，`PORT` 为本机管理端口。将 `CHROME` 指向 Chrome for Testing 可执行文件，`EXTENSION` 指向刚构建并核对的扩展目录，`PROFILE` 指向新的专用目录，不与日常浏览器混用。路径均为绝对路径，目录权限为 0700。

```sh
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
python3 -B -m xchain.review8.wall.launch browser --network xchain-pq-fast-v4 \
  --data "$DATA" --port "$PORT" --chrome "$CHROME" --extension "$EXTENSION" --profile "$PROFILE"
```

启动程序检查本机节点后打开专用浏览器，在扩展页自动配对并核对只读查账。核对页面所示完整指纹，只在钱包内页发起订单。关闭时先锁定再按 Ctrl+C。查账服务每次重启都要重新配对，重新运行同一命令即可。不要将查账口令交给普通网页。详见[隔离启动、备份和手工核对](../../review8/wall/README.md)。

## 一份锁款原文，分两次交接

1. 卖家先按[卖家手册](../orders/README.md)初始化私有账本并运行解锁的监控。买家选择「共签订单 · 一起签锁款和退款」，填写已确认的单签来源、卖家地址、总额、费率和当前高度加一。奖励要求 500 次确认。余量默认 6 块，暂停线默认 30 块，双方事先约定同一参数。暂停线随退款请求交接并固定到该笔订单，重复请求不允许改变。旧订单缺该字段时取 30。预计锁款满 6 次确认后至少要留下一个可签高度。实际进块太晚时暂停交付并保留原退款，禁止另签锁款改变退款时间。
2. 核对独立弹窗中的锁款、手续费、最早可退款块和退回自己的净额。一次确认只授权这组锁款和对应退款。先签锁款并加密落盘，再签固定退款。仅交给卖家 `xchain-refund-request.json`。里面有计划、交易号和买家的退款签字，不含锁款原文或锁款签字。
3. 卖家运行 `prepare`。买家展开「收到卖家签好的完整退款单」，导入回复并验签。钱包核对锁款引用、签字、退款去向、金额、费率、版本、标记和高度，保存成功才允许导出 `xchain-sealed-pair.json`。这份文件只归买家保管，不能发给卖家。每步更新加密备份和回执。
4. 买家核对本机状态后用下方 `lock` 命令提交原始锁款。程序只原样发送经双方退款保护的交易。先查是否已进池或进块，若结果未知则停止并核账。锁款块算首次确认，达到 6 次后，选择「新增累计付款单」，来源填共同锁款第 0 个输出，收款人和费率必须相同。填累计总额，每次均需确认。收款和找零至少 10 个最小单位，过小会拒绝，不会自动加费。
5. 每份累计付款文件仅给卖家运行 `accept`。卖家按实际入块高度更新剩余时间。低于暂停线就停止交付。结账、监控、掉线恢复见卖家手册。卖家已签的旧单不能靠新序号作废。**提前发出不等于保证到账。**
6. 若锁款仍未花费，最早退款块为预计高度加余量再加 37。程序核验退款单及已确认的共同输出，下一块达到最早高度才允许 `refund`。条件满足也可能有冲突，最终以链上确认和实际收款为准。

```sh
python3 -B -m xchain.review1.wallet.relay lock "$PAIR" --data "$DATA" --port "$PORT"
# 只有到期且该锁款仍未花费时才使用。REFUND 可以是钱包取回的完整退款单或本人的订单包
python3 -B -m xchain.review1.wallet.relay refund "$REFUND" --data "$DATA" --port "$PORT"
```

## 中断和恢复

**原设备与下载副本的区别**　原机的加密记录保留最初签好的锁款。退款封存前，新下载的备份保留订单标识、退款计划和历史记录，省去对应锁款原文和锁款签字。在空白环境恢复后先只读。确认独立回执后，只有缺原文的订单继续受限。原来源禁止重签，其他余额和已封存订单可以正常使用。请保留原设备，每笔封存完成后单独保存完整订单包和退款单。所有订单都封存后重新下载完整备份，分开保管它对应的回执。完整备份须用另一空白配置核对恢复，不能直接覆盖只读副本。

每次下载使用该次生成的序号和指纹。相同序号的两次过滤下载也可能有不同指纹，文件和回执不得混用。旧版已下载的文件可能仍有原文，升级不会抹去旧文件。退款未保存前切勿广播锁款，卖家失联可能使钱被锁住。详见[新版备份规则](../../round6/backup.md)。

- 刷新、超时、重启均从「查看已签记录」取回。锁款已保存但退款请求尚未存好时，仅继续原确认授权的退款步骤。未验收卖家退款时只导出退款请求。双方退款已保存且输入未花费时才取回完整订单包。锁款确认后可凭仍未花费的共同输出，独立取回已签退款单，无须再找卖家或重签。
- 加费不能改原计划。必须先通过独立核账确认原资金来源已由另一笔有效交易花掉、旧锁款不可能成立，然后使用新的已确认来源成对签署。本工具不提供强行解锁、删除记录或冲突加费操作。若来源无法另行处置，停止并人工复核。
- 每次更新后下载加密备份，点「另存独立回执」并分开保管。更换设备后，须从独立回执手输最新序号和完整 64 位指纹。不能从正在恢复的备份计算。无法独立确认时保持只读。没有硬件防回滚，备份和回执共同回退仍可能无法识别。旧版扩展不认识新增订单记录，不得降级使用。
- 卖家账本不能与其他实例共用测试身份。订单原文、签字、备份、凭据和浏览器目录不进入公开日志。

## 复验

在独立目录指定 LAB、TMPDIR、E，分别放测试构建、临时数据与脱敏输出。使用本机依赖 NODE_MODULES、XCHAIN_DEPS、Chrome for Testing 的 CHROME、带 Playwright 的 Python 3 和本轮 DAEMON。两版顺序运行，避免争用端口。下列脚本只用测试身份，终端口令交互与写入故障分别采用模拟输入和故障注入。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_PATH="$NODE_MODULES" LAB TMPDIR E CHROME DAEMON XCHAIN_DEPS
for VARIANT in m2 m4; do
  export VARIANT EXTENSION="$LAB/$VARIANT"
  node "xchain/$VARIANT/wallet/build.mjs" "$NODE_MODULES" "$EXTENSION"
  if [ "$VARIANT" = m4 ]; then export DELAY=1; else export DELAY=0; fi
  python3 -B -m xchain.review1.wallet.acceptance
done
python3 -B -m xchain.review1.wallet.test_console
"$NODE_PATH/esbuild/bin/esbuild" xchain/review1/wallet/faults.mjs --platform=node --bundle --format=esm --outfile="$LAB/faults.mjs"
node "$LAB/faults.mjs"
```

另见[原有浏览器回归](../../pr1/wallet/README.md)与[旧备份兼容回归](../../round6/backup.md)。工单中的测试币数量均以最小单位记录。
