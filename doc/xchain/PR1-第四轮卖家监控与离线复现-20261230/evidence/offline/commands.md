# 第 2 项复测记录

**私链未验收，禁止合并。资金、签字、钥匙、脚本、验签上限、创世身份需独立专家审查。** 使用 Python 3.9.6、OpenSSL 3.6.5，在本机离线环境运行。原件与随附校验清单的 SHA-256 一致，复验后未变。原件不作为当前版本的验收入口。

## 命令

在仓库根目录准备原有离线依赖前缀和仅本用户可访问的独立空目录。以下两次运行使用相同脚本，第二次另建临时测试身份、账本、索引与钱包。不要覆盖已有证据。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
: "${XCHAIN_DEPS:?请设置本机依赖前缀}"
export XCHAIN_DEPS PATH="$XCHAIN_DEPS/bin:$PATH"
export TMPDIR="$(mktemp -d)"
python3 -B -m xchain.review4.offline.review_v4 > "$TMPDIR/run.out" 2> "$TMPDIR/run.err"
python3 -B xchain/review4/offline/review_v4.py "$PWD" > "$TMPDIR/repeat.out" 2> "$TMPDIR/repeat.err"
test ! -s "$TMPDIR/run.err"
test ! -s "$TMPDIR/repeat.err"
cmp "$TMPDIR/run.out" "$TMPDIR/repeat.out"
shasum -a 256 "$TMPDIR/run.out" "$TMPDIR/repeat.out"
```

## 结果

- **2.1 通过。** 适配副本首次整跑正常退出，十个分段均通过，没有首次失败。独立复跑也正常退出，两次标准错误均为空，脱敏输出逐字节相同。只归档首次输出 `review-v4.jsonl`。两次 SHA-256 均为 `ad2300e55888be15bc8053b527d20988dcf2aa738fc1c873294db2d1d7eab0f0`。
- **2.2 通过。** 末段 `complete` 与第三轮对应证据核对通过。逐段观察如下。

| 分段 | 结果 |
| --- | --- |
| offline | 快测网模拟，预计 508、最早退款 551。 |
| M3_index | 部分实收 6,000,000，退 3,992,375。全额实收 9,992,421。均入索引并接受已付款声明，拒绝数为零。 |
| not_quotable | 逐个核对 9,992,366 至 9,992,420 共 55 个不可签金额，前后相邻金额可报价。 |
| windows | 508 至 516 分别有 9 至 1 个可签高度。517 至 522 均拒签并拦截提交，模拟提交次数为零。 |
| receipt_history | 用无签字钥匙的卖家监控重开账本，收款、退款再花出后第 1、127、128、129 块仍报告原结论并标记再次花出。 |
| direct | 拒绝售价 9。902,123、902,124、902,132 的找零不足以留出 1,599，902,133 恰好够。900,527 无找零，另选资金后仅付一次并写凭证。 |
| natural_extension | 双模拟节点 110 至 111 追平后继续，索引同步期间长到 112，先保存 111，再补 112。空库重建一致。 |
| operator | 模拟无首块超时仍拒绝首次起链，加入已有链可仅同步。完整初始备份导出后恢复只读，未认证的直接空导出被拒。 |
| r8_earlier_sample | 读取历史样本，8 笔共 85,314 字节。吞吐仅为旧公式估算，实际矿机没有数据。 |
| complete | 对照第三轮第 4 至 13 项在原脚本覆盖的结果，真实封闭网没有数据。 |

没有启动节点、使用真实资产或连接外部网络。全网长停恢复未执行。实际节点的交易准入和浏览器行为不由本离线脚本认定。
