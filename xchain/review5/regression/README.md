# 十进制 1G 配置的限额回归

**私链未验收，禁止合并。区块上限、交易规则、签字、资金、脚本、防拥堵和创世身份检查均需独立专家审查。**

## 新旧结果怎样读

- [旧测试](../../round6/policy.py)和[旧验收](../../round6/verify.py)针对当时的快测配置。原有 130 笔共 8,950,500 字节，约 8.54 MiB。当时模板只能选 116 笔共 7,986,600 字节，随后用程序另组包含全部 130 笔的区块，以验证接收能力。[历史结果](../../../doc/xchain/PR1-第六轮-20261229/evidence/policy6/after.jsonl)及对应校验不变。第四轮离线复现的吞吐数字沿用旧历史样本，未改成当前估算。
- 本轮在独立的 [policy.py](policy.py) 重跑原七组交易池及区块检查。保留超限单笔、单份和拆分数据、过小输出、边界数据、单笔普通付款、过量输出。只为核对节点现有入池策略，压测网仍测 9,000 的历史特殊边界，快测网测 2,048。前者不用于评估正式容量，当前外围矿池一律限制每笔合计 2,048 个输出。另验恰好等于上限的输出数、1,000,000 和 1,000,001 字节的交易。最后两笔故意使用超长数据输出，前者通过大小检查、被输出格式拒绝，后者先被交易大小拒绝，不把前者列为成功入池。
- 两种模式都要求节点模板实际选中全部 130 笔。逐笔核对交易编号和原文，以模板顺序在首节点出块，第二节点仅通过回环通信同步，再比较原始区块并检查第 1 块仍能读取。旧模板中的 `sizelimit` 只记录，不作为生效配置。该组只证明新旧样本差异，200–300 兆的传播验收另测，满 1G 的结果没有数据。
- [compare.py](compare.py) 读取原证据并执行原 `xchain.round6.verify.check_changes()`，再对照新结果。旧整套归档入口还固定了旧节点源文件指纹，仅适用于对应旧版本。此处不将它当作新版本整套验收。
- 旧 `xchain/m1/accept.py` 只核对高度 127、128、129 的模板字段一致，保留原检查。旧订单测试中的 8,000,000 为付款金额，非区块容量。旧压测目录保护值不变，本轮不借用它存放大块。

## 复测

在仓库根目录设置 `BUILD` 指向已编译的本轮 Ninja 构建目录，`BEFORE` 指向原验签限速测试一直使用的第一轮之前对照程序，`XCHAIN_DEPS` 指向本地依赖前缀。以下命令依赖 Python 3、Ninja 和对应编译工具。给 `LAB` 和 `E` 各准备一个新的 0700 空目录，所有变量均为绝对路径。仅用本机回环和临时测试钥匙、测试币。不要把节点数据、进程日志和凭据纳入共享结果。原生探针读取 Ninja 构建命令，另编在独立目录，不替换节点。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 PATH="$XCHAIN_DEPS/bin:$PATH" TMPDIR="$LAB/tmp"
mkdir "$TMPDIR"
DAEMON="$BUILD/src/bitcoind"
shasum -a 256 "$DAEMON" "$BEFORE"
test_run() {
  local label regression_exit
  label="$1"; shift
  regression_exit=0
  python3 -B "$@" > "$E/$label.jsonl" 2> "$LAB/$label.err" || regression_exit=$?
  printf '{"test":"%s","exit":%s}\n' "$label" "$regression_exit" |tee -a "$E/exit.jsonl"
  if [ "$regression_exit" != 0 ]; then tail -7 "$LAB/$label.err" |cut -c1-173;fi
}
for n in 0 1;do
 XCHAIN_BENCH8336="$n" test_run policy-$n xchain/review5/regression/policy.py --daemon "$DAEMON" --scratch "$LAB"
done
python3 -B xchain/review5/regression/compare.py "$E" > "$E/policy-comparison.jsonl"
test_run checks xchain/review1/limit/checks.py --build "$BUILD" --scratch "$LAB"
for n in 0 1;do
 XCHAIN_BENCH8336="$n" test_run limits-$n xchain/review1/limit/limits.py --before "$BEFORE" --after "$DAEMON" --scratch "$LAB"
done
for n in 1 2 3;do
 test_run pressure-$n xchain/review1/limit/pressure.py --before "$BEFORE" --after "$DAEMON" --scratch "$LAB"
done
for name in isolation accept budget policy authorization;do
 test_run m1-$name xchain/m1/$name.py --daemon "$DAEMON" --scratch "$LAB"
done
test_run joint_node xchain/m2/tests/joint_node.py --daemon "$DAEMON" --scratch "$LAB"
for name in check_peer joint_peer;do
 test_run "$name" xchain/review2/peer/$name.py --build "$BUILD" --scratch "$LAB"
done
shasum -a 256 "$DAEMON" "$BEFORE"
python3 -B - "$E" <<'PY'
import json, sys
from pathlib import Path
assert __debug__
out = Path(sys.argv[1])
exits = [json.loads(line) for line in (out/'exit.jsonl').read_text().splitlines()]
assert len(exits) == len({row['test'] for row in exits}) == 16
for row in exits:
    assert row['exit'] == 0, row
    events = [json.loads(line) for line in (out/(row['test']+'.jsonl')).read_text().splitlines()]
    assert events and all(x.get('passed', True) is not False for x in events), row
PY
```

每项记录退出码，逐条核验关键输出。原生接入检查使用本机测试适配器。含外部地址的输入只用于启动参数拒绝检查，不向该地址发起连接。缺少独立核实的创世证明，真实封闭网运行结果没有数据。启动检查维持对不合格证明的拒绝。
