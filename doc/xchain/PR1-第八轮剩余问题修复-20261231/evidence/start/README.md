# 启动、设备核对和加入已有链

**私链未验收，禁止合并。F-04、F-24、F-34 涉及创世身份、登录凭据、脚本、对时及防拥堵，均需独立专家审查。**

本机模拟 22 项通过。另用两个实际快测节点验证了空白目录加入和停机重启。真实封闭网、跨机、新机器、真实设备地址冒用、真实矿机、Linux 现场和连续 24 小时运行均没有数据。

| 项目 | 改了什么、为什么 | 本机结果和边界 |
|---|---|---|
| F-04 已修，限规定入口 | 防止矿池套用另一次启动、误接直接启动的节点。专用账号为本次进程留下私有记录。矿池启动、领取任务、发给矿机、预检查和交块前都重查。只读命令能查程序、目录、凭据权限及是否由规定程序启动。 | 正常模拟能取任务和提交。超出首块窗口、对时偏差或过期、缺记录、凭据更换、进程号复用、父进程变化、监督退出、程序或文件权限过宽均拒绝。拒绝场景中交块调用为 0。机器最高权限持有人、能直接执行节点或取得节点登录凭据者仍可能绕开外围程序。节点共识没有改。 |
| F-24 已修，限本机可见信息 | 每台只登记另一台节点。名称、地址、线下核实的硬件地址必须一起登记。保留原来的逐地址名单。运行中不一致即停矿报警。 | 正确登记通过。漏登、重复、额外地址、硬件地址不符、查不到、运行中变化均拒绝。模拟任务已组好、尚未发出时更换设备，也未发给矿机。原有名单与同网段未列名测试通过。硬件地址仍可冒用，必须使用可信私有通道。 |
| F-34 已修，限本机及模拟 | 从空白目录加入已有链只同步，不提前给矿池许可。同步结束停掉本次进程，人工核对双方链头后按正常流程重启。 | 模拟创世已过 86,401 秒，能加入已有链。同期首次起链且无首块、加入中开矿、创世身份不符、对方没首块、同步中断均未放行。顺利同步后重启、对时、开矿前检查通过。实际快测节点也验证了原目录重启和取下一块任务。 |

## 证据和第一次失败

- [实际结果](start.jsonl)及[22 项逐条记录](start.err)来自第八轮统一入口最后一次启动组。A 在没有对端时先出 6 块。B 随后才使用空白目录进入，只连本机 A。B 自启动到核对完毕为 0.398 秒，双方创世、首块、链头一致，已验 6 块、6 个区块头。只读核实了两个真实节点的父进程与可执行文件。B 停机后从原目录启动，取到接在同一链头上的第 7 块任务。两节点共 3 个进程正常退出。该耗时只对应这组本机小样本。
- [历次结果和日志指纹](attempts.json)保留首次故障和重测。第一次 19 项模拟通过，沙箱内等待快测首节点 45 秒超时。根因没有数据。核准本机回环与读取本次子进程后复测通过，加入耗时 0.39 秒。补测发任务前最后一次核对、矿池实际入口停工、启动器发现对时过期和快测原目录重启后，最终整组通过，耗时 8.177 秒。未降低验证标准。
- 定向回归第一次漏写测试类名的后半段，第二次遇到四个旧模拟连接不支持新接口和一个无现场检查时误记停工。修正测试命令、传输替身和记录条件后，该组 5 项及包含它的 24 项通过。原有 55 项和节点名单回归归入总报告的原始回归组与节点组，不与这里相加。
- [连接复用观察](reuse.json)使用现有模拟传输，从规定的矿池入口发起 100 次连续开工检查。共 117 次请求，连接建立和关闭各 1 次。这里没有真实网络连接，真实高并发结果看专项验收。
- 原始名单测试由统一入口的节点组运行。核对了 `check_peer` 和 `joint_peer` 两项均退出 0。回环连接中，未列名来源在握手前被断开，列名来源成功交入一笔快测交易。本机回环不能证明真实局域网设备身份。

## 技术附录

### 启动与交块入口盘点

以下路径相对 `xchain/`。盘点包括程序实际入口、共用连接、测试工具和当前作业说明。封闭网业务路径只有第一行与第二行。

| 范围 | 代码及处理 |
|---|---|
| 封闭网节点 | `review1/ops/start.py` 的 `node → supervise → node_command`。只有此处按认证对时结果和设备表组装真实封闭网命令。普通与 `--join-existing` 分开。只读核验用 `check`。 `round4/field.py` 的 `preflight` 只预检，不启动。 `round3/genesis.py` 求解的是创世证明，不是向运行中的节点交块。 |
| 封闭网矿池 | `review1/ops/start.py pool` 与旧 `m2/mining/stratum.py --field` 都进入 `round3/field/pool.py:launch`。 `stratum.py` 的 `PoolServer` 要求现场检查回调，`Session.update` 发出前核对，`Session.submit` 的预检查与正式提交均交由 `guarded_mining_rpc`，不自动重发。 `round3/field/common.py` 只提供本机连接，`collect.py` 只采集。 |
| 本机快测或压测 | `m1/accept.py` 拒绝封闭网和局域网参数。其余启动或交块工具包括 `m1/{authorization,budget}.py`、`m2/tests/joint_node.py`、`m3/tests/acceptance.py`、`m4/{load/run,r8/browser_qa}.py`、`pr1/chain/check_chain.py`、`tests/cosign-lock-20261230/scenarios.py`、`round3/bench.py`、`round6/{chronicle_node,verify_bench}.py`、`round7/pool_bench.py`、`review1/limit/{limits,pressure}.py`、`review1/ops/exercise.py`、`review1/orders/check_node.py`、`review3/index/heads.py`、`review5/blocks.py`、`review6/large_pool.py`、`review7/core/full_route.py`、`review8/start/run.py`。使用隔离测试节点或固定快测参数，不能作为封闭网启动器。 |
| 拒绝场景、隔离核对与模拟 | `m1/isolation.py`、`round3/isolation.py`、`round4/identity.py`、`round5/startup.py` 和同名测试源文件、`round7/peers.py`、`review2/{field/check,peer/check_peer}.py` 含缺证明、错误网络或测试夹具，不能当作现场起链。 `round3/field/test_field.py`、`round5/identity_tests.py`、`round6/{pool_window,sdk_networks}.py`、`review6/{test_routes,test_sessions}.py` 和 `review8/start/checks.py` 使用测试替身或回环。 |
| 作业说明 | `m2/mining/README.md` 原来笼统要求启动带参数的节点再用旧入口开矿，已改为统一入口。 `round3/field/README.md`、`review1/ops/README.md` 用 `node → check → pool`，`review1/ops/HANDOFF.md` 补交换机防冒用、只接授权设备、矿机不入名单。 `review2/peer/README.md` 与 `round6/time.md` 同步运行时要求。快测专用命令保留。 |

### 现场核验边界

- 只接受专用低权限账号。节点程序为 0500 或 0700，目录 0700，凭据及记录 0600。检查真实路径、属主、链接、节点进程和父进程、可执行文件、启动时间、凭据文件标识及启动器持有的锁。就绪记录绑定角色、对端、创世指纹、设备及启动时对时结果。只读核对不改权限，不杀进程。系统额外访问控制及账号使用权限仍需现场核查。
- 保持原有时差加误差界不超过 2 秒、记录未满 30 分钟、首块未满 86,400 秒的规则。已有首块不受首次窗口限制。启动器每 5 秒复查。运行中可在同目录使用新编号和新记录续测。测量进行中或失败暂停开工，不退回旧结果。不能证明两次测量之间没有漂移，也无法撤销已发送的调用。
- 设备表与本机缓存只读核对。只允许唯一指定对端，缺失或歧义不放行。没有扫描局域网、设置防火墙或安装服务。节点和矿池的停工记录只使用固定原因类别。专用账号或管理员被攻破、物理替换设备及整机回滚仍需独立控制。
- 全网停机超过 24 小时后的恢复只核对源码。`src/validation.h` 的 `DEFAULT_MAX_TIP_AGE` 是 86,400 秒。重新启动时若最新区块时间早于当前时间减该上限，`src/validation.cpp:IsInitialBlockDownload` 仍可能认定在初始同步。`src/rpc/mining.cpp` 在该状态下拒绝模板。通用 `src/init.cpp` 读取 `-maxtipage`，但 `src/bitcoind.cpp:ConfigureIsolatedPQ` 不允许此参数。此次未改节点，也未使用此参数绕过。真实旧链头恢复没有数据。

### 复验命令

仓库根目录使用已核验的本机快测程序 `DAEMON`、本地依赖 `XCHAIN_DEPS` 和新建的 0700 绝对目录 `LAB`。先按工作区要求完成空间核验。第一条测试命令包含合成现场与本机双节点。第二条是纯模拟定向回归，合成创世指纹只传给这一个测试进程。

```bash
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE
python3 -B -m xchain.review8.regress --scratch "$LAB" --groups start
TMPDIR="$LAB" XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest \
  xchain.review1.ops.test_start xchain.review3.ops.test_field.Join \
  xchain.review6.test_routes.FieldWaits xchain.round5.identity_tests
```

离线查看 `attempts.json` 中第三次启动组的 `stdout` 和 `stderr`，分别与 `start.jsonl` 和 `start.err` 的 SHA-256 核对。重跑时临时测试地址、链头、耗时都会变化，应核验判断结果和相互关系。
