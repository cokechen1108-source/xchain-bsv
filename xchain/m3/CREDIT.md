# M3 身份、付款与信用声明

每条声明由钱包的持钥方签署。读者能核实签署地址、当时有效的付款以及前后引用关系。身份声明不证明自然人实名，履约声明不证明对方收到数据，曝光也不等于已经查实欺诈。平台不仲裁，不据此划款、冻结、扣分或退款。

公开记录只填写摘要、测试地址和必要的付款信息。勿填写可识别个人的信息、原始文件、明文证据或密钥。摘要也可能被外部资料关联。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

## 使用顺序

1. 双方分别声明自己的身份，唯一标识取通过验签的单签地址。可发布新的资料摘要，历史声明仍可查询。要关联另一身份，由一方发起，另一方引用原请求签字认可。只有邀请没有回应时，双方尚未建立确认关系。关联不转移权限，不共享账户，也不把关联方的评价合并到本人。
2. 卖方指定买方、数据原文的摘要和应付金额。声明上链后，买方直接向卖方付款，或由双方共同签字向卖方放款。买方再引用卖方承诺和实际付款输出签署付款声明。付款来源、去向、金额和先后顺序由已确认的链数据核验。即使该输出后来已花费，仍可验证历史付款。
3. 卖方引用已核验的付款声明，并再次签署相同的数据摘要。买方可据此签署诚实履约评价。若买方认为发生欺诈，可直接引用付款声明并附证据摘要，卖方未签署交付记录时也能提出。两者分别标示为买家评价与买家指控，展示时保留签署方及对应依据。
4. 同一笔承诺限一份付款，一笔付款输出限使用一次。每份付款声明最多产生一条买方评价或曝光。卖方可在收到曝光后补发履约声明，原指控仍保留。该版本没有追加评价或撤回机制，也不推定不同地址属于不同自然人。
5. 所有判断在本地索引中按活动链顺序执行。业务不合格的声明不会写进有效信用历史，底层节点仍然按正常交易规则工作。分叉后只保留当前分支可验证的历史。

## 附录 A　构建器和字段

命名空间为 `xchain.credit`。各构建器生成带 `namespace`、`type`、`ref` 和 `content` 的待签内容。由 M3 SDK 补充版本并签署。类型与 Python 函数同名。表中引用为被引用声明所在交易的编号，未使用时填空串。所有摘要均对原始字节做 SHA-256，交易编号与摘要均为 64 位小写十六进制。

| 构建器 | 签署身份 | 引用 | 正文字段 |
|---|---|---|---|
| `identity(profile_hash)` | 本人 | 空 | `profile_hash` |
| `link(other)` | 发起人 | 空 | `other`，另一单签地址 |
| `accept_link(request_txid)` | 受邀人 | 关联邀请 | `accept`，固定为整数 1 |
| `promise(buyer, data_hash, amount)` | 卖方 | 空 | `buyer`、`data_hash`、`amount`，金额为正整数最小单位 |
| `paid(promise_txid, payment_txid, vout=0)` | 买方 | 卖方承诺 | `payment_txid`、`vout`，付款交易及从 0 起算的输出序号 |
| `deliver(paid_txid, data_hash)` | 卖方 | 买方付款声明 | `data_hash`，须与承诺一致 |
| `honest(deliver_txid, evidence_hash)` | 买方 | 卖方履约声明 | `evidence_hash` |
| `fraud(paid_txid, evidence_hash)` | 买方 | 买方付款声明 | `evidence_hash` |

买卖地址必须不同，均须已有身份声明。付款交易与买方后续发表的付款声明是两笔交易，不能混用它们的编号。付款位置必须严格晚于承诺、早于付款声明，比较顺序为区块高度和块内序号。付款输出必须单独足额，收款人为卖方，金额完全等于承诺金额。业务规则不改变共识。

- 直付支持一个或多个原生单签输入。所有输入的签署地址都必须是承诺中的买方。混合不同地址的输入不计入信用付款。
- 共签放款限一个原生 2-of-2 输入、一个原生单签输出。共同签署人恰为承诺中的买卖双方。买方的 `paid` 必须引用实际放款给卖方的输出。存入共签地址、退回买方、引入第三人或拆分输出均不符合要求。核验通过后，付款和评价的 `details.joint_address` 留存共签地址。它证明双方签字同意放款，不能证明最初存款人身份或实际交付。
- 两种付款均可绑定 `honest` 或 `fraud`，下游评价的签署、履约和去重规则相同。声明交易本身仍要求单个单签输入。

## 附录 B　使用 SDK 查询

程序从可信的本地同步副本读取结果。以下只读示例适用于已经与本地节点同步的索引。将 `database` 和 `seller` 分别传入索引文件路径与卖方地址。

```python
from xchain.m3 import credit
from xchain.m3.sdk import Client

def inspect_history(database, seller):
    with Client(None, database) as client:
        return {
            "identity_events": client.identities(seller),
            "all_credit_events": client.history(address=seller, namespace=credit.NAMESPACE),
            "buyer_praise": client.reviews(seller, "honest"),
            "buyer_allegations": client.reviews(seller, "fraud"),
        }
```

`identities` 会返回发起和收到的邀请，展示已确认关联时要核对 `accept_link` 事件、`details.confirmed` 及其引用。`history` 按参与地址查两侧全部记录，`reviews` 只查作为被评价方的记录。每条评价的 `details` 含买卖双方、承诺、数据摘要、金额、付款交易及输出序号，可逐条复核。

独立单元测试从仓库根目录运行 `python3 -B -m unittest -v xchain.m3.tests.test_credit`。使用 M2 的 OpenSSL 依赖。单元测试使用合成地址和模拟付款视图，真实隔离节点上的签名、入块、撤块和重放由集成测试另行验证。
