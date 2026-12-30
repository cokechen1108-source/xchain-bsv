# 卖家结账回执及第一轮回归

仅本机隔离快测网、临时身份和测试币。资金、签字、钥匙、创世身份和恢复逻辑需独立专家审查。私链未验收，禁止合并。

从链仓库根目录执行，使用第一轮已有依赖，`XCHAIN_DEPS` 指向支持 ML-DSA-44 的本机依赖目录，`DAEMON` 指向本轮新编译的节点程序。为本次复验设置全新私有目录 `S` 和脱敏结果目录 `E`，均使用绝对路径。节点程序 SHA-256 为 `d4e67092f01f56296a6ee8f8ed47aede19aa367c9edfad4329ad4de6d276313d`。只用随机回环端口，节点报告对端数量为 0。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export S E DAEMON XCHAIN_DEPS PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$S/tmp"
mkdir -p "$TMPDIR" "$E"
python3 -B -m xchain.review2.seller.check_receipt > "$E/check_receipt.jsonl" 2> "$S/final-check_receipt.jsonl.err"
python3 -B -m xchain.review1.orders.check_node > "$E/check_node.jsonl" 2> "$S/final-check_node.jsonl.err"
python3 -B -m xchain.review1.wallet.test_console > "$E/test_console.json" 2> "$S/final-test_console.json.err"
```

| 项目 | 实测结果 | 证据位置 |
|---|---|---|
| 4.1 | 通过。首次创建独立零回执，选定 50,000 后先写回执再签字，恢复后查到原单在池中。第二次结账后计数为 2，早期锁被改动仍可识别。 | `check_receipt.jsonl` 中的 `init`、`4.1`、`chain` |
| 4.2 | 通过。只回退订单、订单和本笔摘要同时回退都被拒绝，未补签。 | `4.2` |
| 4.3 | 通过。整个账本回退且保留最新回执时，重启、已打开的后台、自动监控均停止，未补签。 | `4.3` |
| 4.4 | 通过。无参数、文件缺失、过旧、改写、核账期间替换均拒绝。模拟结账锁创建后回执写盘失败，锁保留，未签字、未新增广播，重启仍拒绝。 | `4.4`、`interrupted` |
| 4.5 | 已复现剩余风险。账本和回执同时回退仍可重启，读到旧金额 20,000。仅查看状态，未重新签字。 | `4.5` |
| 4.6 | 第一轮卖家后台与控制台均通过。并发请求两次只签一次，节点重启重发相同原文，单笔损坏时其他可核账订单继续跟踪。控制台选择 20,000 的旧文件，实际入块收款为 50,000。 | `check_node.jsonl`、`test_console.json` |

金额单位均为最小单位，控制台口令输入为模拟。结账回执记录已占用的签字机会，不能证明实际到账。缺少独立回执的第一轮旧账本一律停用并保留原件，须人工核账。真实断电、独立物理盘故障、硬件防回滚和真实资金没有数据。
