# 共签订单与卖家后台

仅限本机隔离快测网或已指定创世指纹的第 4 版封闭网、临时测试钥匙和无价值测试币。私链未验收，禁止合并。创世身份、资金、钥匙、签字、脚本、持久化与重发规则均**需独立专家审查**。

**已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。**

**提前发出不等于保证到账。** 卖家领款、分账与买家退款花同一笔钱。交易池会丢失，谁先进有效块才算谁花掉。补签过的旧小额单不会因另一张单金额更高而自动失效。

## 如何使用

从仓库根目录运行，使用项目已有的 Python 与支持 ML-DSA-44 的 OpenSSL。卖家后台由本人运行，只连接本机节点，不监听端口。以下变量由操作员设置，`ROOT` 是全新卖家私有目录的绝对路径，父目录已存在，不经过软链接。`DATA` 是本机节点数据目录，`PORT` 是该节点管理端口。文件均在受限本地目录内，`REPLY` 须为尚不存在的绝对路径。密码仅在终端提示中输入。

`RECEIPT` 是卖家**另行保管的最新结账回执文件**的绝对路径。提前在账本目录及其备份范围以外准备一个本账号独占的目录，权限 0700，建议放在独立本地盘。文件首次创建时须不存在，后续始终传入同一份最新文件，权限 0600，不用软链接或硬链接。该盘须支持文件锁、原子改名和文件及目录同步。不能确认哪一份最新时，停止运行并人工核对，不要从账本补造回执。

默认快测网使用 `xchain-pq-fast-v4`，不设置 `XCHAIN_FIELD_GENESIS`。封闭网须以专用低权限账号 `xchain-pool` 操作，按创世准备手册将独立核实的创世指纹设置为 `XCHAIN_FIELD_GENESIS`，并在下列命令的 `--root` 前加 `--network xchain-pq-v4`。封闭网初始化时也要在 `init` 后加 `--data "$DATA" --port "$PORT"`。程序核对网络名和创世块。禁止跨链复用账本，压测网和未知网络不支持。

1. 首次使用[卖家控制台](../wallet/seller_console.py)创建测试身份、私有账本和零次结账的独立回执，记录地址。已有身份须使用唯一原账本和最新回执，禁止为重试重新初始化。第一轮旧账本缺少独立身份和回执，须按下文单独迁移，禁止运行 `init`。
2. 买家一次确认锁款与退款。卖家只获得 `REQUEST`，内容为锁款计划、退款计划、买家退款签字和本单暂停线。不要接收买家的锁款原文或锁款签字。卖家核对原始资金、共签地址、费率和有效窗口，输出双方签好的退款 `REPLY`。买家本机验签并保存后才发出原始锁款。
3. 本机只保留一个可签字的卖家实例。单独运行 `watch`，保持卖家解锁和节点在线。需要执行其他签字命令时，先停下该实例，完成后立即恢复监控。每张 `BID` 包含买家的累计付款计划、原交易签字和绑定设备的付款消息 `message`，完整交易字段为空。每次收到后运行 `accept`。至少六次确认，金额须严格大于上一张。交付中不会给付款单补签。
4. 发起冻结。卖家输入任一付款单定位订单，后台停止收新单，按已收最高金额生成不能花钱的冻结消息 `FREEZE`。买家钱包先保存冻结状态再回复 `ACK`。若买家还有更高的原单，卖家导入带原单的回复后会生成新冻结消息。把新消息再交给买家，直到双方核对到同一张最高单。冻结请求和确认丢失时重新取回原消息，暂停交付。不要根据冻结或确认消息认定已经收款。
5. 只有收到对应的买家确认并成功保存，才允许 `checkout` 或解锁的 `watch` 给这一张付款单补签一次，提交原文。没有买家确认时不能跳过。截止前五块，监控会为有付款单的订单自动发起冻结，仍需双方通过文件或原网页交接消息。最终截止时仍未完成，停止结账，等待到期按原单退款。交易已经发出但尚未确认时，仍可能与退款竞争。收到消息前无法判断另一台设备是否正在等候，请以原消息和查链结果为准。

```sh
umask 077
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" init
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" prepare --data "$DATA" --port "$PORT" --input "$REQUEST" --output "$REPLY"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" watch --data "$DATA" --port "$PORT"
# 停止上述解锁监控，再按实际业务顺序执行。每次操作后恢复监控
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" accept --data "$DATA" --port "$PORT" --input "$BID"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" freeze --data "$DATA" --port "$PORT" --input "$BID" --output "$FREEZE"
# 将 FREEZE 交给买家，导入买家回复。若报告 WAIT_ACK，换新文件名再运行 freeze，交接新请求。
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" acknowledge --data "$DATA" --port "$PORT" --input "$ACK"
# 仅当报告 ACKED 并且还没有自动结账时才执行
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" checkout --data "$DATA" --port "$PORT" --input "$BID"
```

无需再次签字时，可以只用本机卖家公开地址 `SELLER` 启动查链与原文重发。去掉 `--once` 会每隔 5 秒轮询一次。截止前需要卖家解锁以生成冻结消息或完成已确认的结账时会显示 `UNLOCK_REQUIRED`，须用原账本在卖家控制台解锁。重启后先核查链上锁款和收款状态，池中已有原单则等待，缺失时只在截止前重发原文。手工重试也使用相同入口。不要从正在运行的另一份副本签字。

```sh
python3 -m xchain.review1.orders --root "$ROOT" --receipt "$RECEIPT" --datadir "$DATA" --port "$PORT" --address "$SELLER" --once
```

Python 集成首次初始化使用 `Seller.initialize(root, receipt=receipt)`，每次打开使用 `Seller(root, wallet, rpc, pause=30, receipt=receipt)`。调用 `prepare(lock_plan, refund_plan, buyer_share, pause=30)` 获得退款包，暂停线须取自本单退款请求，`accept(plan, buyer_share, message)` 验收付款单，`freeze(source)` 冻结，`freeze_request(source)` 读取原冻结，`acknowledge(source, message, higher=None)` 输入买家的冻结确认或更高原单，`checkout(source)` 结账，`tick(source)` 核账并在需要时重发，`watch(emit)` 持续处理全部订单。`status(source)` 只读上次记录。`source` 是原共签输出，固定第 0 项。库不托管资金，生产环境不得直接使用此试验程序。

## 分账时由卖家在本机确认

买家和卖家各自确认同一份计划。买家先签，再交给卖家以下文件 `PROPOSAL`。沿用累计付款包的 `plan`、`share`、`transaction` 字段，另须验证 `message` 中买家已保存分账冻结的签字。`frozen` 只用于显示，单独提供不能通过。计划类型为 `proportional`，必须保留买家签字中的比例确认，完整交易字段为 `null`。锁款至少六次确认，订单仍须开放。后台不会自动批准分账。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" split --data "$DATA" --port "$PORT" --input "$PROPOSAL"
```

控制台显示本机网络、锁款编号、锁款总额、已经收到的最高付款单、双方地址和所得、手续费、截止及退款高度。先从锁款扣除手续费。卖家得净额乘双方约定的卖家万分比再除以 10000，向下取整，买家拿剩余全部。卖家万分比须由双方指定为 1 到 9999 的整数，双方所得均至少 10 个最小单位。没有默认比例。输入「分账」才会签字并尝试广播，其他输入取消。原退款单继续保留，若未成交，买家仍可在到期且锁款未花费时提交原退款。

Python 集成由卖家本机调用 `preview = service.preview_split(plan, share, frozen=message)`，向卖家展示上述信息。仅在卖家明确确认后，将原始参数和本机确认指纹传入 `service.split(plan, share, frozen=message, confirmation=preview['confirmation'])`。不要给网页提供该指纹或代替卖家作决定。已收最高付款单或分账内容变化后，须重新核对。分账与累计付款使用同一把不可重复占用的结账锁，签字前核查所剩时间，发送前再查链头。链头变化或写盘中断后若已有占用但未封存原文，应停止该单并人工核账，禁止另签。返回值只有公开状态。在截止前可用 `tick` 核账并重发已保存的原文。

**谈不拢，保留到期全退。** 取消分账不会自动替卖家放弃已收到的付款单。若此前已有付款单，卖家决定放弃结账时，先停下自动监控，使用开单时已保存的完整退款单 `REPLY`，核对本机显示的最高收款金额、原退款去向和手续费，再手动输入「仅退款」。该决定只允许在结账锁未占用时作出，一旦保存，重启也不再收单、结账或分账。恢复监控后仍能查询退款结果。这个操作不签字、不发款。没有卖家确认时，买家发来分账提议并不能取消卖家已收到的付款单。未收到任何付款单且未签分账时，后台不会自动生成付款或分账。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" refund-only --data "$DATA" --port "$PORT" --input "$REPLY" --output "$REFUND_NOTICE"
# 卖家先提出时，买家保存仅退款后会交回确认。
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" refund-ack --data "$DATA" --port "$PORT" --input "$REFUND_ACK"
```

买家先提出时，将上面第一条命令的 `REPLY` 换成买家发来的 `refund-request` 文件。卖家保存仅退款并交回通知后，买家导入通知。卖家先提出时，保存后就永久停止该订单收款，不会等到对方回复才停。未收到对方确认前显示「等待对方确认仅退款」，已收到买家请求并同意，或收到匹配的买家确认，才会显示双方同意。两种流程都要停止交付。已在等待冻结回复的订单也能转为仅退款，迟到的冻结确认不能再触发签字。买家已经提出但消息没到卖家时，卖家无法知道，尤其要在确认冻结之后立即核账，不能承诺一定退款。

下列命令使用 `ID_FILE` 指向只包含锁款交易号的 JSON 文件，例如 `{"lockId":"对应的64位小写十六进制交易号"}`。查询显示最近一次保存的核账结果。通知丢失时取回原通知。只有原始完整退款单可以交给买家到期使用，不能拿仅退款消息代替退款单。补签中断或状态不明时暂停交付，无法确定交易编号时保留现场并核对链上结果。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" status --data "$DATA" --port "$PORT" --address "$SELLER" --input "$ID_FILE"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" refund-message --data "$DATA" --port "$PORT" --address "$SELLER" --input "$ID_FILE" --output "$RECORD"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" refund-copy --data "$DATA" --port "$PORT" --address "$SELLER" --input "$ID_FILE" --output "$REFUND_COPY"
```

卖家程序使用本机快测配置 `TEST_RATE=1000`，单位是每 1000 字节的最小单位。需要调整时用控制台各子命令的 `--rate` 或 `Seller(..., rate=新费率)` 配置有效整数，范围 1 至 100000000。按完整交易大小计算，向上取整。新开单、新收单和分账须与卖家本机配置一致。费率变化不能改写已签退款、已验收付款或已封存结算。调整新付款费率时，卖家先确认本机配置，买家再逐张确认实际金额和手续费。

## 通知买家已封存结账单

卖家补签领款单或分账单时，程序同时生成一份单独的结账通知，与交易原文一起保存并核对独立回执，再尝试广播。普通状态和日志不返回通知签字。卖家可在 `checkout` 或 `split` 后加 `--output "$NOTICE"` 一并另存，也可在自动结账、重启、超时后用公开地址取回。不需要再次解锁。目标文件须在账本外、由本人独占的目录中，且尚不存在。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" closure --data "$DATA" --port "$PORT" --address "$SELLER" --input "$REPLY" --output "$NOTICE"
```

把这份通知交给对应买家核验。它只证明卖家已签字，不能证明交易已入池或已进块，也不能代替买家保留的退款。没有自动外发服务。卖家通知未送达且交易还未进入买家所查节点的交易池，买家可能尚不知道卖家已签字，但买家的冻结状态会阻止继续签新付款或分账。应先核对卖家结账状态和链上结果。老单缺少原通知时拒绝补签。

Python 通过 `service.closure(source)` 取得原始 `{lockId, claimId, proof}`。签字域名固定为 `https://checkout.xchain.invalid`，仅用作签字标记，不发网络请求。签字字符串按 `网络名/创世指纹/closed/锁款交易号/结账交易号` 组成。买家必须同时核验当前订单、卖家公钥对应的地址和原文签字。通知不含付款或分账交易原文。

## 新设备、旧订单和开单中断

买家更换设备时，向每个卖家交接新设备的 `device` 消息。卖家在同一本账中按买家和卖家地址组合维护最新代次，覆盖这两个人的所有订单。新登记后拒绝旧代次的付款、分账与冻结确认，未结账的旧冻结请求要由新设备按原最高付款单重新确认。离线时无法知道另一设备的变化。旧设备仍持有同一把钥匙，代次不能销毁旧钥匙或对抗绕过软件直接签字的行为。必须停用旧设备。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" device --data "$DATA" --port "$PORT" --input "$DEVICE_NOTICE"
```

升级前先停用旧进程并保留原件。使用与最新独立回执完全匹配的工作副本。旧订单第一次更新时，原始字节保存到 `orders/*.before-handshake`，新记录中的 `upgrade` 列出原始指纹、阶段与冻结确认要求。旧版已经补签的领款或分账只按原文查链和重发，不补做冻结或签字。旧版尚未签成的领款，即使原先已冻结，也要取得买家的新确认。上一版已停收但缺少双方通知的订单继续停收，再次运行 `refund-only` 并确认后可交接消息。不要同时运行两个副本。早期没有完整独立回执的账本另见下节。

首次签退款之前，卖家保存买家请求、原签字、条件、双方地址、暂停线和阶段，并回读独立回执。开单中断，先检查原请求。新记录能证明未交出签字时，使用原来的 `prepare` 命令，输出文件换用未占用的路径。若已有完整退款单，程序只返回原文。若已有可验证的中间签字，复用该签字。只有私有待签记录且原文尚未保存时，程序重新核对资金、费率及时间条件后继续原步骤。旧版只剩指纹的标记无法证明没有交过签字，不能试签。已找不到原退款单时请先查原设备和对方的记录，无法凭空取回。

`AUDIT` 是含 `request` 的文件，该字段保存原开单请求。只查询时不会签字或广播。若要核实原资金已被另一笔交易花费，再提供 `spent` 和 `height`。前者为已确认的其他交易包，含计划、签字和原文，后者为确认块高。程序验证所有签字、原输入、交易号及有效块，证据成立才记录 `SOURCE_SPENT`，终止该订单。另一条路径是从原设备找到原始完整退款单。将 `lockPlan`、`refund` 和原 `pause` 放入 `MATCH`，运行核账导入。两种路径均不补签，不自动广播。

```sh
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" audit-refund --data "$DATA" --port "$PORT" --input "$AUDIT"
python3 -m xchain.review1.wallet.seller_console --root "$ROOT" --receipt "$RECEIPT" reconcile --data "$DATA" --port "$PORT" --input "$MATCH"
```

新阶段保存在 `orders/<锁款编号>-0.json`，包括 `preparation`、`freeze`、`higher`、`ack`、`split.frozen`、`refundOnly`、`refundRequest`、`refundMessage`、`refundAck` 和结账原文。每单头指纹及 `guard/*.device` 均由外置回执绑定。首次退款的私有过渡文件为 `orders/*.refund-write`，仅当现有独立回执恰好核准新文件、前一阶段与指纹也一致时，才会继续本地写入。不会用本机订单重建独立回执。后续合并防回退记录时，需要覆盖上述状态和每次更高收单、设备接替、首次签退款、结账锁、封存与重发结果。建议保留 `agreement.FREEZE_LEAD=5`，若自动结账改为提前三块，仍须先有对应的买家确认，最终截止不变。

## 旧回执和第一轮迁移的区别

新建账本和下方第一轮迁移工具生成 `xchain-checkout-v2` 回执。已有 `xchain-checkout-v1` 回执只证明当时占用的结账锁，无法证明卖家是否漏掉较新的未结账付款单。新版拒绝直接使用该回执，不能把旧账本重新算一遍就批准。保留原件、停止旧实例，独立核对最新完整收单历史、结账原文及链上状态。缺少证据时只读核对，保持原退款路径。此版未提供将旧 v1 回执升级为 v2 的自动工具，禁止以 `init` 或下方第一轮迁移命令跳过核对。

## 第一轮卖家旧账本只迁移一次

第一轮卖家后台只支持本机快测网。迁移工具在本机离线运行，不签字、不广播。原目录保留原样，独立保存并停用。新版只能打开新目录。旧版程序仍可能打开原件，卖家须确保没有旧进程和其他可签字副本。

1. 停止卖家所有进程。确认 `LEGACY` 是唯一、完整、最新的第一轮账本，保留其中的 `identity`、`guard/`、`orders/` 和原有的加密钱包文件。核对本人登记的卖家地址 `SELLER`。准备不存在的 `ROOT` 和 `RECEIPT` 绝对路径，两者都在原目录外，父目录均由本人独占、权限 0700。最新结账回执另放在新账本及其备份范围外。原目录旁须能创建一次性迁移标记。
2. 运行第一条命令，只读检查清单。逐单与独立记录核对锁款交易号、最高金额、结账阶段、已签领款交易号及总数，并核对链上结果。第一轮没有外置回执，工具无法识别整套旧文件已同步回退或某单全部文件都被拿走。没有把握时停止，禁止补签。若有加密钱包，仅在本机终端按提示输入旧测试口令核对地址。
3. 确认无误后把清单的 `digest` 填入 `DIGEST`，执行第二条命令。仅当命令成功并显示 `migrated` 为真才使用新账本。清单属于本人账务资料，勿外传。

```sh
umask 077
python3 -m xchain.review1.orders.migrate --legacy "$LEGACY" --address "$SELLER"
python3 -m xchain.review1.orders.migrate --legacy "$LEGACY" --address "$SELLER" --confirm "$DIGEST" --root "$ROOT" --receipt "$RECEIPT"
```

程序在旧写锁内复核文件权限、网络、摘要、签字、交易原文和结账锁，再为新账本生成独立身份。旧锁未记录先后时间，按锁款交易号从小到大编号，保留每个原始锁指纹并按此顺序计入回执。这个编号只用于复算摘要，实际历史先后没有数据。新结账从已有次数往后追加。

先用上面的公开地址命令运行一次 `--once`。它可以在截止前按原文重发已签但未到账且已离开交易池的领款单。已结账订单不能再签。开放订单继续验收，已冻结未签订单核对无误后恢复解锁监控。原本由程序在内存管理钥匙、没有加密钱包文件的卖家，继续使用原签字程序和原身份。

缺件、签字不符、已有迁移标记、原件变化或中断时，保留原目录、标记、新目录以及可能已写出的回执，只读人工核对。不要删除标记、补造回执、重跑迁移或在旧版继续签字。标记仅约束同一路径，无法防止人为复制或搬走整套旧账本。

## 执行规则和恢复边界

- 最早退款块 F 等于预计入块高度加余量再加 37，输入标记固定为 `0xfffffffe`，写入 F−1。余量默认 6。卖家首次签退款和买家提交锁款时，都按下一块 H 算到 H+5。若那时距离 F 少于本单暂停线，或只剩 6 块及以下，立即停止并显示最早退款高度。已经签过的同一请求只能取回原退款。
- 买家在新请求顶层传入 `pause`，卖家首次签退款时将其记入本单，后续变更被拒绝。旧请求和旧账本没有此项时一律按 30。启动参数 `--pause` 仅为兼容保留，不覆盖每单设置。暂停线是订单约定，未写入链上交易签字，首次交换时双方应核对原请求。余量和暂停线都可配置，6 和 30 是暂定值。
- 预计第 508 块进块、余量 6、暂停线 30 时，最早退款块是 551。若预计下一块是 516，满六次确认时在第 521 块，还可签一次。到了 517 就不能新签退款或提交锁款。已提交但实际进块太晚时，停止收新付款单，继续跟踪原锁款，保留原退款单到期提交。不得重签锁款移动退款高度。
- 锁款首次入块 H 即第一次确认。最早 H+5 验收累计付款。领取截止取 H+31 和 F−6 的较早者。自动冻结提前五块尝试。链头达到截止高度时，下一块已过截止，停止补签、分账和重发，尚未补签时等待到期退款。已补签未到账时显示 `CLAIM_UNRESOLVED`，保留 `missed`，不能承诺一定退款。先前发到交易池的原单无法撤回，仍以实际进块为准。真实机器排队与掉线耗时没有数据。
- `SENT`、`QUEUED` 都是等待确认。`PAID` 表示卖家领款已进块，`SPLIT` 表示双方分账已进块，`REFUNDED` 表示退款已进块。`RETRY` 等待下次按原文重发。链上锁款尚未花费、计入交易池后已不可用时，己方原单在池内则等待，其他情况记为 `CONFLICT_PENDING`，暂停收单、补签和重发。遇到 `SPENT_UNKNOWN` 或 `CHECK_REQUIRED` 必须停止该单交付，核对原锁款、双方回执和有效链。历史到账和当前是否仍可用分开显示。
- 首次确认时核对双方签字和交易所在块，保存 `settlement` 中的交易号、高度和区块指纹。后续核对原块仍在当前主链，输出再次花出后仍显示曾经已收款或曾经已退款，并另标 `spentAgain`。这项对分账核对第二个收款输出，即卖家所得，对领款或退款核对第一个收款输出。错过首次确认时，即使没有领钱单也会从最早可能的高度开始分批回查，每次最多 128 块，后续从上次位置继续，要求本机节点仍保留对应区块。查不到证据时不声称到账。
- 锁款、结算所在块被撤销或证据矛盾时撤回历史结论，持久保留 `CHECK_REQUIRED`，暂停重发和补签，需人工核对。查询中链头变化或节点暂时不可用时，保留上次持久记录，待重新核账。
- 本机进程共享一个排他文件锁。`orders/` 存放私有订单与签字原文，仅卖家本人可读。`guard/` 单独保留每单最新摘要和不可重复创建的结账锁。签字前先独占创建锁文件，刷新文件和目录并回读。签后保存完整原文，回读成功才能送往节点。公开状态只含交易号、金额与进度，不返回领款签字或完整付款单。交易广播后链上信息公开。
- 每次记账更新、占用开单退款位置和结账锁，后台都会更新外置回执并回读。它包含随机账本身份、网络、创世指纹、最近锁款标识、已占用结账次数和累计摘要。次数包含中断的结账，不能证明签字完成、已发送或到账。卖家自行保管，平台不留存。
- 启动、恢复、每次取写锁和结账前，从所有结账锁和按交易号排序的每单内容指纹重算摘要并核对回执。回执缺失、过旧、超前或不匹配，均拒绝运行，保留现场只读核对。锁已写入而回执未完成时整本停用。回执已写好但签字或保存中断时，该笔订单停止，禁止补签。单笔订单记录损坏但所有记录指纹与结账锁仍和独立回执匹配时，其他可核账订单可继续重发。
- 卖家只保留一份活动账本，不允许用订单备份覆盖 `guard/`。禁止删除结账锁、回退整个账本、复制出两个可签字实例。状态不明时核对原始文件、最新独立回执和链上结果，禁止试签。独立回执同时绑定已收最高付款单、分账确认和已封存的准确交易原文。任何写入都可能改变回执，恢复时必须核对最新独立文件。
- **回执和账本同时退回相同旧状态，软件仍无法识别。** 同权限恶意改写、另开独立账本或绕开程序直接使用私钥也无法防御。没有多机一致性保证，涉及真实资金前须评估硬件防回滚。突然断电、真实磁盘故障和现场重组没有数据。这里的签字前后故障为本机故障注入。

## 监控异常怎么查

逐单核账遇到异常时，监控仍对外返回「需要人工核对」，并继续核对其他订单。本机标准错误单独输出一行 JSON。只记录事件名 `watch_error`、锁款编号 `lockId`、错误类别 `error`、仓库内最接近异常的业务代码文件 `file` 和行号 `line`。不打印异常原话、完整调用栈、交易原文、签字、口令或节点凭据。日志写入失败不会改变核账结果。标准输出仍是原来的逐单状态，不要合并两个输出流。

遇到状态不符，保留当次状态、同一锁款编号的诊断和准确代码版本，在本机核对原交易、所在块和活动链。诊断只说明异常发生位置，不能证明已经到账或未到账。状态变化不一定伴随异常，日志缺失也不能推定原因。不要据此补签、手工重发或恢复旧账本。独立回执或整本校验失败仍按原规则停止。只在本机保留必要信息，日志按私有文件保管，不向网页转发。

第一轮订单回归在断言前输出 `watch_sample`，按锁款编号查看该次实际状态与已过滤的错误记录。测试故意造成的写盘中断、订单损坏、订单缺失会留下独立诊断，不能混作重启订单漏报。[第四轮复测方法](../../review4/README.md)

## 本机复测

沿用项目既有的 `XCHAIN_DEPS`、`NODE_MODULES`，`S` 指向本次独立临时目录，`DAEMON` 指向已核验的本机快测节点程序。旧账本回归需本地 Git 已有第一轮提交 `fbb1a415`。不要关闭 Python 断言。节点测试使用随机回环端口、内存临时钥匙、空目录和测试币，结束时关闭进程。命令仅在标准输出写入脱敏摘要，临时节点和私有订单只留在 `S` 下，不进入交付包。

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 xchain/m2/sdk/check_interop.py --scratch "$S"
python3 -m xchain.review1.orders.check_sdk
python3 -m xchain.review1.orders.check_split
python3 -m xchain.review1.orders.check_agreement
python3 -m xchain.review1.orders.check_node
python3 -m xchain.review2.seller.check_receipt
python3 -m xchain.review1.wallet.test_console
python3 -m xchain.review2.field.check
python3 -m xchain.review3.seller.check_migration
python3 -m xchain.review3.seller.check_history
```
