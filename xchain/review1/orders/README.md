# 共签订单与卖家后台

仅限本机隔离快测网或已指定创世指纹的第 4 版封闭网、临时测试钥匙和无价值测试币。私链未验收，禁止合并。创世身份、资金、钥匙、签字、脚本、持久化与重发规则均**需独立专家审查**。

**提前发出不等于保证到账。** 卖家领款与买家退款花同一笔钱。交易池会丢失，谁先进有效块才算谁花掉。补签过的旧小额单不会因另一张单金额更高而自动失效。

## 如何使用

从仓库根目录运行，使用项目已有的 Python 与支持 ML-DSA-44 的 OpenSSL。卖家后台由本人运行，只连接本机节点，不监听端口。以下变量由操作员设置，`ROOT` 是全新卖家私有目录的绝对路径，父目录已存在，不经过软链接。`DATA` 是本机节点数据目录，`PORT` 是该节点管理端口。文件均在受限本地目录内，`REPLY` 须为尚不存在的绝对路径。密码仅在终端提示中输入。

`RECEIPT` 是卖家**另行保管的最新结账回执文件**的绝对路径。提前在账本目录及其备份范围以外准备一个本账号独占的目录，权限 0700，建议放在独立本地盘。文件首次创建时须不存在，后续始终传入同一份最新文件，权限 0600，不用软链接或硬链接。该盘须支持文件锁、原子改名和文件及目录同步。不能确认哪一份最新时，停止运行并人工核对，不要从账本补造回执。

默认快测网使用 `xchain-pq-fast-v4`，不设置 `XCHAIN_FIELD_GENESIS`。封闭网须以专用低权限账号 `xchain-pool` 操作，按创世准备手册将独立核实的创世指纹设置为 `XCHAIN_FIELD_GENESIS`，并在下列命令的 `--root` 前加 `--network xchain-pq-v4`。封闭网初始化时也要在 `init` 后加 `--data "$DATA" --port "$PORT"`。程序核对网络名和创世块。禁止跨链复用账本，压测网和未知网络不支持。

1. 首次使用[卖家控制台](../wallet/seller_console.py)创建测试身份、私有账本和零次结账的独立回执，记录地址。已有身份须使用唯一原账本和最新回执，禁止为重试重新初始化。第一轮旧账本缺少独立身份和回执，拒绝自动升级，保留原件人工核账。
2. 买家一次确认锁款与退款。卖家只获得 `REQUEST`，内容为锁款计划、退款计划和买家退款签字。不要接收买家的锁款原文或锁款签字。卖家核对原始资金、共签地址、费率和有效窗口，输出双方签好的退款 `REPLY`。买家本机验签并保存后才发出原始锁款。
3. 另开一个本机终端运行 `watch`，保持卖家解锁和节点在线。每张 `BID` 只包含买家的累计付款计划和签字，完整交易字段为空。每次收到后运行 `accept`。至少六次确认，金额须严格大于上一张。交付中不会给付款单补签。
4. 结账时使用 `checkout`。输入文件只指定锁款。后台冻结后只选账本已验收的最高金额，准备一次签字并立即尝试发出。若未手工结账，在线且已解锁的后台将尝试提前自动结账。已经冻结的单由 `watch` 继续处理。

```sh
umask 077
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" init
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" prepare --data "$DATA" --port "$PORT" --input "$REQUEST" --output "$REPLY"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" watch --data "$DATA" --port "$PORT"
# 另一个本机终端按实际业务顺序执行
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" accept --data "$DATA" --port "$PORT" --input "$BID"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" checkout --data "$DATA" --port "$PORT" --input "$BID"
```

无需再次签字时，可以只用本机卖家公开地址 `SELLER` 启动查链与原文重发。去掉 `--once` 会每隔 5 秒轮询一次。到期尚未签字时会显示 `UNLOCK_REQUIRED`，须用原账本在卖家控制台解锁。重启后先核查链上锁款和收款状态，池中已有原单则等待，缺失则重发原文。手工重试也使用相同入口。不要从正在运行的另一份副本签字。

```sh
python3 -m xchain.review1.orders --root "$ROOT" --receipt "$RECEIPT" --datadir "$DATA" --port "$PORT" --address "$SELLER" --once
```

Python 集成首次初始化使用 `Seller.initialize(root, receipt=receipt)`，每次打开使用 `Seller(root, wallet, rpc, pause=30, receipt=receipt)`。调用 `prepare(lock_plan, refund_plan, buyer_share)` 获得退款包，`accept(plan, buyer_share)` 验收付款单，`freeze(source)` 冻结，`checkout(source)` 结账，`tick(source)` 核账并在需要时重发，`watch(emit)` 持续处理全部订单。`status(source)` 只读上次记录。`source` 是原共签输出，固定第 0 项。库不托管资金，生产环境不得直接使用此试验程序。

## 执行规则和恢复边界

- 最早退款块 F 等于预计入块高度加余量再加 37，输入标记固定为 `0xfffffffe`，写入 F−1。余量默认 6。首次收单时预计高度不晚于当前链头的下一块，若预计时间已过，按下一块计算窗口，余额不足 30 块或不超过 6 块则拒绝。已保存的同一请求取回原退款。锁款确认后重算实际剩余窗口，低于暂停线停止新交付，不改变已签高度。暂停线由 `--pause` 调整，默认 30。所有卖家进程应使用同一配置。
- 锁款首次入块 H 即第一次确认。最早 H+5 验收累计付款。领取截止取 H+31 和 F−6 的较早者。自动结账提前一块尝试，离线恢复时尽快补发，逾期保留 `missed` 记录。真实机器排队与掉线耗时没有数据。
- `SENT`、`QUEUED` 都是等待确认。`PAID` 表示卖家领款已进块，`REFUNDED` 表示退款已进块。`RETRY` 等待下次按原文重发。遇到 `SPENT_UNKNOWN` 或 `CHECK_REQUIRED` 必须停止该单交付，核对原锁款、双方回执和有效链。收款输出再次被花时最多回查近 128 块，查不到则不声称到账。锁款所在块变化会暂停。
- 本机进程共享一个排他文件锁。`orders/` 存放私有订单与签字原文，仅卖家本人可读。`guard/` 单独保留每单最新摘要和不可重复创建的结账锁。签字前先独占创建锁文件，刷新文件和目录并回读。签后保存完整原文，回读成功才能送往节点。公开状态只含交易号、金额与进度，不返回领款签字或完整付款单。交易广播后链上信息公开。
- 每次占用结账锁后、补签前，后台更新外置回执并回读。它包含随机账本身份、网络、创世指纹、最近锁款标识、已占用结账次数和累计摘要。次数包含中断的结账，不能证明签字完成、已发送或到账。卖家自行保管，平台不留存。
- 启动、恢复、每次取写锁和结账前，按顺序从所有结账锁重算摘要并核对回执。回执缺失、过旧、超前或不匹配，均拒绝运行，保留现场只读核对。锁已写入而回执未完成时整本停用。回执已写好但签字或保存中断时，该笔订单停止，禁止补签。单笔订单记录损坏且全局结账锁仍完整时，其他可核账订单可继续重发。
- 卖家只保留一份活动账本，不允许用订单备份覆盖 `guard/`。禁止删除结账锁、回退整个账本、复制出两个可签字实例。状态不明时核对原始文件、最新独立回执和链上结果，禁止试签。独立回执只覆盖结账锁，尚未结账的收单进度须另行核对。
- **回执和账本同时退回相同旧状态，软件仍无法识别。** 同权限恶意改写、另开独立账本或绕开程序直接使用私钥也无法防御。没有多机一致性保证，涉及真实资金前须评估硬件防回滚。突然断电、真实磁盘故障和长时间重组没有数据。这里的签字前后故障为本机故障注入。

## 本机复测

沿用项目既有的 `XCHAIN_DEPS`、`NODE_MODULES`，`S` 指向本次独立临时目录，`DAEMON` 指向本轮编译的节点程序。不要关闭 Python 断言。节点测试使用随机回环端口、内存临时钥匙、空目录和测试币，结束时关闭进程。命令仅在标准输出写入脱敏摘要，临时节点和私有订单只留在 `S` 下，不进入交付包。

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 xchain/m2/sdk/check_interop.py --scratch "$S"
python3 -m xchain.review1.orders.check_sdk
python3 -m xchain.review1.orders.check_node
python3 -m xchain.review2.seller.check_receipt
```
