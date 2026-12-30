# 第 8、9 项本机核查记录

**私链未验收，禁止合并。** 基于 `75ed493a89b57b1266d96af2cadf7027b590e618` 在 `dev/minimal-pq-bsv` 开始。结束提交号和逐项提交说明以本次统一报告为准。创世身份、启动流程、脚本、凭据、签字、节点接口和防拥堵均需独立专家审查。

## 第 8 项 · 谁能启动、何时停机

节点和矿池改用同一个操作入口。封闭网专用账号固定为 `xchain-pool`，每台机器各有独立账号和数据。启动前复查双方认证测量、角色、地址、最新尝试、30 分钟时效和 2 秒误差预算。凭据变更后拒绝沿用旧会话。创世证明和身份记录导出会自动等待，并保留纸面双人签字。

| 验收项 | 实际结果与证据 |
|---|---|
| 1. 对时不合格 | 通过。模拟偏差超过 2 秒、误差字段不一致、来源不符、过期和后续重测失败，拒绝启动。输入矿机口令时记录过期也不能继续。[启动专项](field.log) |
| 2. 超时无首块 | 通过模拟。创世后 86,401 秒，高度 0，旧目录节点核实时停机，矿池未取模板。[七组时间边界](windows.jsonl) |
| 3. 已有首块 | 通过模拟。相同时间下，高度 1 能进入监听调用。实际监听由模拟对象拦截。[启动专项](field.log) |
| 4. 凭据权限 | 当前普通账号直接调用读取工具访问独立的 0600 合成凭据，被程序拒绝，未替换用户身份。另测权限过宽、软链接、模拟属主不符均拒绝。真实快测节点两个目录与凭据实测 0700、0700、0600。另一个系统账号实际读文件**没有数据**。仅在子进程尝试切到现有 nobody 读取空文件，系统返回 EPERM，未请求密码，未调整系统权限。[尝试记录](cross-uid.json) |
| 5. 自动等待 | 两处均通过。合成身份和合成证明使用真实单调时钟，分别测得 4,007,221,708 和 4,015,572,625 纳秒。[启动专项第 9、10 行](field.log) |
| 6. 共识保持 | 第 8、9 项只改节点外层。本机运行 34 项既有回归和 7 组时间边界。未修改区块有效性、创世参数或验签上限。真实封闭网创世、双物理机、自然运行与全共识重验没有数据。[回归结果](regression.log) |

风险仍在。管理员、能执行原节点二进制的人及同一专用账号的其他进程可绕过外层。本机测量文件和手签依赖可信保管。运行中每 5 秒复查高度和时间，每次模板、预审、提交前另查，无法证明对方机器持续无漂移，也不能撤回已发往节点的调用。实机账号、额外访问控制列表、现场交接和矿机运行没有数据。

## 第 9 项 · 只做接入准备

| 验收项 | 实际结果与证据 |
|---|---|
| 1. 仅回环 | 通过。用本次完整编译件，按本次进程号实查 39673、39672、39568、39772 仅监听 127.0.0.1。[快测第 1–4 行](fast.jsonl) |
| 2. 限制查账与广播 | 通过。原代理与网关查账一致，新签的无价值测试交易经网关进池并进入第 505 块，回读 1 次确认。缺失或错误令牌 401，管理路径 404，夹带方法或伪造转发头 400，超额 429。单实例每 60 秒查账 30 次、广播 5 次，仅为演练值。[快测记录](fast.jsonl) |
| 3. 来源白名单 | 本机 OpenSSH 对真实配置样例离线求值通过。两组正确成员和来源只允许转发至 127.0.0.1:39772。错配、白名单外、新账号及其他 IPv6 来源均禁止转发。未登录或启动 SSH，跨机加密隧道实测和服务器防火墙没有数据。[六种条件](channel.log) |
| 4. 十条清单 | 仓库 `xchain/review1/ops/CHECKLIST.md` 保留附件原文，已逐项标记和比对，实际服务器状态全部没有数据。接入说明、离线网页及网关响应核对警示文字一致。 |
| 5. 不连公网、不部署 | 本项只做本机演练，未联系指定服务器，未改变系统防火墙、账号或服务。节点进程退出码 0，凭据已由节点移除，四个监听全部关闭。[收尾](fast.jsonl) |

代码和说明集中在 `xchain/review1/ops/`。另修改 `xchain/round3/GENESIS.md`、`round3/genesis.py`、`round3/field/{README.md,common.py,pool.py}`、`round4/field{,_tests}.py`、`round5/{CLOCK.md,identity_tests.py}`、`round6/{time.md,time_wait.py}`。未改旧钱包、真实密钥、资金或其他仓库。正式系统权限、日志轮换、告警、资源限额、灾备和独立专家签字没有数据。

## 复查命令

在链仓库根目录运行，设置 LOCAL_DEPS 为本地依赖前缀、PRIVATE_SCRATCH 为独立临时目录、AFTER 为本轮编译的节点程序。沿用本机已有依赖，无需联网。快测演练使用专用临时数据目录和内存测试钥匙。通道复查只在本地调用配置解析模式，临时测试密钥通过 0600 命名管道流转，不存密钥文件。

```bash
umask 077
export XCHAIN_DEPS="$LOCAL_DEPS"
S="$PRIVATE_SCRATCH"
mkdir -p "$S/ops"
export TMPDIR="$S/ops"
unset XCHAIN_BENCH8336
export XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)"
python3 -B -m unittest -v xchain.review1.ops.test_start
python3 -B -m unittest -v xchain.round3.test_genesis xchain.round4.field_tests xchain.round5.clock_tests xchain.round5.identity_tests xchain.round6.time_tests xchain.round3.field.test_field.OfflineTests.test_stratum_loopback_mock_rpc_and_journal
python3 -B -m xchain.round6.pool_window
unset XCHAIN_FIELD_GENESIS
python3 -B -m xchain.review1.ops.test_channel
python3 -c 'import sys,os,fcntl; f=open(sys.argv[1],"a"); fcntl.flock(f,fcntl.LOCK_EX);os.set_inheritable(f.fileno(),True);os.execvp(sys.argv[2],sys.argv[2:])' "$S/ports.lock" python3 -B -m xchain.review1.ops.exercise --daemon "$AFTER" --scratch "$S/ops"
```

本轮最终快测编译件 SHA-256 为 `08a18eb4dbc38ce06c090452e46f31a40b81f6752ba42aed728d6b70ed548bde`。启动专项 8 项、原有回归 34 项、通道配置 1 项含 6 个条件均通过。早期复用构建件与中间版本的演练日志只存于任务 `scratch/ops`。未获清理授权，没有删除历史文件。
