# 第四轮卖家监控与离线复现

**私链未验收，禁止合并。** 资金核对、签字、脚本、钥匙和创世身份的相关结论需独立专家审查。

## 监控诊断

[卖家操作说明](../review1/orders/README.md)列明标准错误与状态输出的区别。异常类别使用固定名称。定位点优先保留触发错误的项目调用位置，跳过共用的条件检查函数和标准库，不读源码行文本。未识别的异常只归入已知父类。识别范围为监控逐单核账时向外抛出的异常，不包括正常状态变化、业务上已处理的冲突或整本账本拒绝启动。

订单回归故意在签字后模拟写入失败。此单已有结账锁，记录仍然冻结，每次重启必须只读核对。另有损坏和缺失记录各一次。四次监控子进程的状态分别按锁款编号核对，不能用一个订单的错误解释另一个订单。每次输出 `watch_sample` 后才断言。出现失败保留当轮输出和临时目录，另行只读核对，禁止对原单重复付款。

## 本机复测

从仓库根目录运行。`XCHAIN_DEPS` 指向本机已有依赖前缀，`DAEMON` 指向已核准的本机快测程序，`LAB` 指向全新 0700 空目录，均使用绝对路径。迁移测试需要本地 Git 对象 `fbb1a415`。使用支持 ML-DSA-44 的 OpenSSL 和启用断言的 Python。测试只用临时身份和测试币。各次使用独立空目录，节点限本机回环，禁止传入真实钱包和节点目录。下一组复测另选目录。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
export PATH="$XCHAIN_DEPS/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$LAB/tmp"
mkdir "$TMPDIR" "$LAB/series"
shasum -a 256 "$DAEMON"
python3 -B -m unittest -v xchain.review4.test_watch
for n in 01 02 03 04 05 06 07 08 09 10; do
    mkdir "$LAB/series/$n"
    code=0
    S="$LAB/series/$n" python3 -B -m xchain.review1.orders.check_node \
        > "$LAB/series/$n.jsonl" 2> "$LAB/series/$n.err" || code=$?
    printf '{"run": "%s", "exit": %s}\n' "$n" "$code" | tee -a "$LAB/series/results.jsonl"
done
for module in review3.seller.check_history review3.seller.check_migration review2.seller.check_receipt review1.wallet.test_console review2.field.check; do
    mkdir "$LAB/$module"
    code=0
    S="$LAB/$module" python3 -B -m "xchain.$module" \
        > "$LAB/$module.jsonl" 2> "$LAB/$module.err" || code=$?
    printf '{"module": "%s", "exit": %s}\n' "$module" "$code" | tee -a "$LAB/regressions.jsonl"
done
python3 -B xchain/review4/offline/review_v4.py > "$LAB/offline.jsonl"
```

逐条读取退出码和关键输出，任何非零退出或缺项均不能算通过。监控子进程的诊断在测试记录中按编号保存。外层标准错误、节点数据和私有账本只留在本机，不作为共享证据。离线副本从当前仓库读取第三轮的验收记录，末行 `complete` 要列出第 4–13 项并标记通过。历史样本只作复算，不是新的性能实测。离线模拟沿用空目录首次起链与已有链加入的预检，不做全网停机恢复。
