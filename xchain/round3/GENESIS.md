# 封闭调难网创世准备

**私链未验收，禁止合并。** 本页供负责人将来在物理隔离现场使用。本轮仅做离线检查，未启动现场服务。有效创世证明、实际创世哈希、跨机互联、真矿机、连续 24 小时自然出块和独立专家签字均没有数据。由现场文件确定、启动时固定预期指纹的创世身份机制，以及创世参数、工作量校验、密钥、签名和防堵设计**需独立专家审查**。

第七轮封闭网为 `xchain-pq-v4`，创世文案为 `xChain PQ V4 | closed | 2026-12-29`。须重新求解，旧证明、预期指纹、双人核对记录不能复用。保留旧资料原件，使用全新目录。

## 1　准备单台矿机与临时端口

先完成[联调手册第 1、2 节](field/README.md)的离线构建和对时，在同一终端保留最新的 CLOCK 路径，保留两台机器的全新工作目录，先不要启动节点。以下命令均在仓库根目录用 Bash 执行。示例使用 A 的 `192.168.50.10/28`、B 的 `192.168.50.11/28` 和矿机的 `192.168.50.12/28`。现场应替换为负责人确认的真实地址。

- 仅在创世期间允许这台矿机向 A 的 TCP 3332 发起连接。禁止公网路由、端口映射、第三方矿池和备用外部地址。创世时暂不开正式矿池 3333，也不开放节点 RPC。
- 只用一台计划算力 234 TH/s 的设备。若台数或实际计划算力更改，停止本流程，先用 `difficulty.py` 复算难度并由团队同步更新网络标识与创世参数。不得在原网络下用不同目标求解。
- A 的输出目录须归当前用户所有、权限 0700，输出文件必须尚不存在。创世程序一次只接受指定矿机。先准备本次临时口令，建议 16 至 32 位不含空格的可打印 ASCII 字符，仅交互输入，不能沿用正式联调矿池或钱包的口令。

在 A 前台执行，最长运行 1,800 秒，等待真实矿机找到符合完整难度目标的结果。

```bash
set -eu
umask 077
export RUN="$HOME/xc-field-01"
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
[[ -d "$RUN" && ! -L "$RUN" && ! -e "$RUN/seal.txt" && ! -L "$RUN/seal.txt" ]] || exit 1
python3 -B -m xchain.round3.genesis serve \
  --pqlan 192.168.50.10/28 --peer 192.168.50.11 --record "$CLOCK" --miner 192.168.50.12 \
  --worker lab.genesis01 --port 3332 --seconds 1800 --out "$RUN/seal.txt"
```

服务提示已开始等待后，在矿机管理页按下表填写。固件是否兼容尚未经过真机验证。

| 设置 | 创世阶段取值 |
|---|---|
| 矿池地址 | `stratum+tcp://192.168.50.10:3332` |
| 工人名 | `lab.genesis01` |
| 密码 | 本次在 A 输入的临时口令 |
| 协议 | Stratum V1，固定区块版本，不开启版本滚动 |

创世提交和最终写文件前都按本机时钟检查，未来容差为 0 秒。时间刚好相等可继续检查，超前 1 秒就拒绝本次提交，不写证明。若矿机时间早于任务发布时间也会拒绝。两机时差在允许范围内，仍可能导致落后的机器短暂拒绝。请事先离线对时，若有超前只等待本机时钟自然追上，禁止改系统时间或证明内容。

设备提交的普通有效份额只能用于确认有提交到达。即使看到 `accepted partial share`，也要等待完整创世工作量通过校验。只有输出证明文件并通过下节核验，才能进入后续步骤。程序超时、拒绝连接、提交异常或现场隔离条件失效时，先暂停矿机，按 Ctrl+C 结束仍在运行的临时服务，关闭 3332，保留记录供人工核对。不得写占位证明、降难度、替换成快测网结果或覆盖已有文件。

## 2　A 核验，B 接收同一份证明

服务完成后暂停矿机，取消临时指向，关闭 A 的临时 3332 放行规则。A 执行以下核验，记录输出的完整创世哈希及文件 SHA-256。前者标识区块，后者用于核对文件是否逐字节相同。

```bash
set -eu
umask 077
export RUN="$HOME/xc-field-01"
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
python3 -B -m xchain.round3.genesis verify --fresh "$RUN/seal.txt"
shasum -a 256 "$RUN/seal.txt"
```

核对[对时记录](../round5/CLOCK.md)有效，过期先重测。A 机创世服务在写完原件后自动等待 4 秒并复查对时记录。服务成功返回且两人完成核验后，用负责人批准的离线介质把这一个 `seal.txt` 原样传递给 B。不要复制钱包、临时口令、节点数据目录或日志。B 不另行挖创世块。以下只读介质路径按现场替换，目标已存在时停止。

```bash
set -eu
umask 077
export RUN="$HOME/xc-field-01"
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS
SOURCE="/Volumes/XC-OFFLINE/seal.txt"
[[ -f "$SOURCE" && ! -L "$SOURCE" && ! -e "$RUN/seal.txt" && ! -L "$RUN/seal.txt" ]] || exit 1
python3 -B -m xchain.round3.genesis verify --fresh "$SOURCE"
( set -C; cat "$SOURCE" > "$RUN/seal.txt" )
python3 -B -m xchain.round3.genesis verify --fresh "$RUN/seal.txt"
shasum -a 256 "$RUN/seal.txt"
```

两名现场人员逐字核对两台机器的完整创世哈希与原件文件 SHA-256。两项都要相同。将最终创世哈希作为这条链的固定身份，连同文件指纹、时间和两人确认记录离线留存。上面 `--fresh` 按首次起链检查，超前或已满 86,400 秒均停止。已出过第 1 块的原链重启用[联调手册第 2 节](field/README.md)检查现有文件和高度，不重新执行创世流程。

从两人确认的独立记录分别录入两台机器，**不得从本机证明自动截取哈希充当预期值**。以下命令仅在第一次固定身份时执行。录入错误或文件已存在立即停止，保留现场记录核对。

```bash
set -eu
umask 077
read -r -p '请输入两人确认并独立留存的完整创世指纹 ' EXPECTED
[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]] || exit 1
[[ "$(python3 -B -m xchain.round3.genesis verify --fresh "$RUN/seal.txt")" == "$EXPECTED" ]] || exit 1
[[ ! -e "$RUN/expected.txt" && ! -L "$RUN/expected.txt" ]] || exit 1
( set -C; printf '%s\n' "$EXPECTED" > "$RUN/expected.txt" )
chmod 400 "$RUN/expected.txt"
```

创世块是高度 0，实际输出为 0。目标 `nBits=0x1a0290ef`。证明是 96 个小写十六进制字符，依次为 8 位时间、8 位区块随机数、16 位附加随机数和 64 位完整创世哈希。节点启动时会自己重建创世交易、区块头并核验哈希与工作量。请在创世时间起算 24 小时内按[联调手册第 2 节及后续步骤](field/README.md)完成双机启动、互联和首次出块。正式出块使用端口 3333 和全新的矿工口令。创世求解时长不计入 24 小时自然出块验收。

## 3　本轮已做的离线检查

```bash
python3 -B -m unittest -v xchain.round3.test_genesis
```

11 项检查通过。测试用固定未求解区块头、真实双 SHA-256 与内存协议消息，核对序列化、任务拼装、无效证明、工作量不足、错误授权、过期任务、错误时间、畸形消息和无效局域网参数。测试禁止创建套接字，不修改工作量目标，没有生成有效创世证明，也没有验证实际设备或跨机流程。
