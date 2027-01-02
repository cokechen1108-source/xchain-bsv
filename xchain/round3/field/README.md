# 双机与 S21 Pro 封闭联调手册

**私链未验收，禁止合并。** 本轮只交准备材料。两台物理机联调、真实矿机、24 小时自然出块、传播延迟、孤块率、真实份额、实机性能和实机奖励花费均没有数据。现场文件确定创世身份、启动时固定预期指纹的机制，以及起链难度、共识、资金、密钥、签名、脚本和防堵设计需独立专家审查。

以下为负责人另行组织的现场步骤。仅限不接公网的物理隔离网、全新测试身份和测试币。没有厂商固件兼容性结论。先由现场人员确认设备、供电、散热、物理隔离、时钟和停机方式。真实矿机首次验证前禁止以此流程对外提供服务。

## 1　两台机器准备同版程序

**使用[统一启动入口](../../review1/ops/README.md)，保留[双人交接单](../../review1/ops/HANDOFF.md)。** 两机各自须已备独立低权限账号 `xchain-pool`，下文节点、对时、矿池及直接查本机节点的命令都在该账号受控终端下操作。账号不具管理员权限，不向团队开放登录。数据目录及网络子目录须为该账号所有、无额外授权、0700，节点凭据为无链接的 0600 普通文件。钱包示例仅限原本的隔离测试身份，不导入生产资料。未备好账号及文件权限就停下。

示例用 Bash，A 为节点和矿池，B 为独立验证节点，矿机为一台 234 TH/s 机型。三者接同一隔离交换机，无公网默认路由、转发或端口映射。A 用 `192.168.50.10/28`，B 用 `192.168.50.11/28`，矿机用 `192.168.50.12/28`。替换为现场实际地址。`-pqlan` 和 `--pqlan` 只接受指定的有效私网主机地址和 /24 至 /30 前缀，排除网段首地址和广播地址。三台同网需考虑可用地址数量。节点间常规通信只放行 TCP 39663。启动前对时期间仅向 A 临时放行 B 的 TCP 39661，测完确认关闭。创世准备期间仅向指定矿机临时开放 A 的 TCP 3332。创世完成后停掉临时服务，关闭 3332，矿机到 A 的矿池端口只留 TCP 3333。两台节点的 TCP 39662 只在本机使用。不要把 RPC、钱包或管理面板开放到局域网。两机先通过同一离线时源对时，记录开始与结束时 B 减 A 的时差及误差界。记录期间不手动跳时。

两机各准备同一已核验提交的源码、对应平台的离线工具链和依赖包。需要 CMake、Ninja、C++20、Python 3.9 以上、带 ML-DSA-44 的 OpenSSL 3.5 以上、项目构建要求的 Boost 和 libevent 等依赖。示例把依赖前缀设为 `$HOME/xc-offline/deps`，其中 `lib` 含本机对应的 `libcrypto.3.dylib` 或 `libcrypto.so.3`。在两台机器的仓库根目录分别执行一次，使用全新绝对路径。

**Linux aarch64 + GCC 13** 请跳过下面的 macOS 命令，按 [Linux 正式构建说明](../../round5/BUILD-LINUX.md) 完成编译、安装和核验，再回到第 2 节。编译办法需独立专家审查。

以下命令仅在 macOS 使用。

```bash
set -eu
umask 077
export XCHAIN_DEPS="$HOME/xc-offline/deps"
export PATH="$XCHAIN_DEPS/bin:$PATH"
export RUN="$HOME/xc-field-01" BUILD="$HOME/xc-release-01"
mkdir -m 700 "$RUN" "$BUILD"
mkdir -m 700 "$RUN/data" "$RUN/log" "$RUN/bin"
git rev-parse HEAD
git status --short
df -k "$RUN"
set --
if [[ "$(uname -s)" == Darwin ]]; then
  set -- -DHAVE_ARM64_CRC32C=OFF \
    "-DEVENT_LIBRARY:STRING=$XCHAIN_DEPS/lib/libevent_core.dylib;$XCHAIN_DEPS/lib/libevent_extra.dylib" \
    "-DCMAKE_PROJECT_BitcoinSV_INCLUDE=$PWD/doc/xchain/M2/evidence/core/compat/apple-clang.cmake"
fi
cmake -S . -B "$BUILD" "$@" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" \
  -DCMAKE_C_FLAGS_RELEASE="-O2 -g0" -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0" \
  -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF -DBUILD_BITCOIN_UPNP=OFF \
  -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF -DUSE_HARDENING=ON -Denable_debug=OFF
cmake --build "$BUILD" --target bitcoind --parallel 2
install -m 700 "$BUILD/src/bitcoind" "$RUN/bin/bitcoind"
shasum -a 256 "$BUILD/src/bitcoind" "$RUN/bin/bitcoind"
```

核对两机提交号与各自构建记录，安装件应与本机编译件哈希一致。操作系统或工具链不同，二进制可能不同。工作树夹带改动、依赖不全、磁盘不足或构建失败时先停下。不得临时联网下载。节点、采集器和矿池全程留在各自终端，禁止合盖休眠。

## 2　先核对同一份创世结果

两机按[设备登记要求](../../review1/ops/README.md#设备与运行检查)分别在 `$RUN/devices.json` 登记唯一的另一台节点，权限 0600。节点程序、目录和登录凭据仅供专用账号使用，程序为 0500 或 0700。按[交接单](../../review1/ops/HANDOFF.md)完成线下核对及防冒用检查，无法核对时不得启动。矿机不进入节点名单。

**两台节点每次启动前先对时。** 首次准备创世证明前也必须测一次。按[对时说明第 1、2 节](../../round5/CLOCK.md)操作。接入隔离网前完成一次校准，断开外部连接。只在隔离局域网测量。双方设置 `export CLOCK="$RUN/clock-01.json"`，按[统一时间规则](../../round6/time.md)准备临时对时密钥。两端分别执行自己的命令并在隐藏提示中手工输入同一份密钥，双方都准备好后，B 先按回车，A 立即跟上。用完立即清除，任何重试均换新密钥。替换为现场地址。B 最多监听 8 秒。

```bash
# 只在 B 上
python3 -B -m xchain.round5.clock measure --role B --pqlan 192.168.50.11/28 --peer 192.168.50.10 --record "$CLOCK"
```

```bash
# 只在 A 上
python3 -B -m xchain.round5.clock measure --role A --pqlan 192.168.50.10/28 --peer 192.168.50.11 --record "$CLOCK"
```

确认 B 端口已关闭并撤掉放行，两端对照时间、B 减 A 的时差、误差界和结果。只有两端都成功且时差绝对值加误差界不超过 2 秒才能继续。每端记录保存在本机 `$CLOCK`。测量不可信、任一端失败、结果不一致或到启动时已满 30 分钟，双方停下，按对时说明排查，保留原目录和记录，改用下一个编号（如 `clock-02.json`）一起重测。对时后到起链结束不要手动跳时，禁止修改证明。2 秒只用于对时，创世时间仍不能在未来，落后就等本机时间自然追上。

现场首次用真实证明启动时，两机分别留存本机 UTC、创世时间、程序和证明指纹、启动输出与日志，记录节点通过或拒绝及原文。不要用测试程序的结果代替。

按[创世准备手册](../GENESIS.md)处理。仅 A 用单台矿机解出一份证明并验证。核对对时记录仍有效，确认创世导出命令自动等待 4 秒且正常退出后，使用离线介质将原件 `seal.txt` 交给 B，B 不重算。两人逐字核对创世指纹和证明文件 SHA-256，并将固定身份单独留存。双方都按手册从独立记录录入 `expected.txt`。这个值不能从各自的证明临时推导。

未来容差 0 秒，等于本机当前时间可通过。首次起链要求创世时间起算未满 86,400 秒就完成双机互联和第 1 块。旧目录重启若已满 24 小时，预检会提示仅可先启动原节点核实高度。未出第 1 块时禁止开矿池。已有第 1 块的链可正常重启，不再受 24 小时限制。此规则只用于现场启动与矿池操作，未改变区块有效性。

每个新终端都从仓库根目录执行这一段。A 的 `ROLE=A`，B 改为 `ROLE=B`。

```bash
set -eu
umask 077
export ROLE=A RUN="$HOME/xc-field-01" XCHAIN_DEPS="$HOME/xc-offline/deps"
export DATA="$RUN/data" LOG="$RUN/log"
export CLOCK="$RUN/clock-01.json"  # 重测后务必换为本次有效编号
unset XCHAIN_BENCH8336
unset XCHAIN_FIELD_GENESIS
[[ -f "$RUN/expected.txt" && ! -L "$RUN/expected.txt" ]] || exit 1
EXPECTED="$(cat "$RUN/expected.txt")"
[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]] || exit 1
export XCHAIN_FIELD_GENESIS="$EXPECTED"
python3 -B -m xchain.round4.field preflight --seal "$RUN/seal.txt" --data "$DATA"
SEAL="$(cat "$RUN/seal.txt")"
[[ "$SEAL" =~ ^[0-9a-f]{96}$ ]] || exit 1
printf '本机 %s，创世 %s\n' "$ROLE" "$XCHAIN_FIELD_GENESIS"
```

加入已经运行的链时，先读[加入与停机恢复清单](../../review1/ops/README.md)。上面的预检和第 3 节的节点启动都要显式加 `--join-existing`，只做同步核对。首次起链和正常重启不加该参数。

若发现第三轮格式的旧钱包目录，禁止覆盖、迁移、删除或修改。发现 `*.reserved` 或 `*.signed` 先停下交人工核对。旧目录不能恢复签字。下列新建命令仅用于确认尚未建钱包的全新目录。

两机人工核对完整创世哈希。首次各自创建一次钱包，按提示输入本机独立强口令并复验。重启禁止再次执行新建命令。只会显示公开单签地址。妥善保管本机钱包和口令，口令不出现在命令行。A 是奖励地址，B 是测试收款人。两人通过可信离线渠道核对公开地址。

```bash
python3 -B -m xchain.round3.field.wallet new --vault "$RUN/vault" > "$RUN/address"
cat "$RUN/address"
```

**开矿前先做零记录备份复验。** 双方各自用下面的命令导出自己的初始加密备份。独立保存收款地址、序号 0 和历史指纹，口令单独保管。本人在另一台受控隔离机器的全新目录执行下方恢复命令，保持只读，核对双方公开地址，不把钱包或回执交给对方。未核对不得开矿。真实跨机恢复没有数据。

```bash
python3 -B -m xchain.round3.field.wallet export --vault "$RUN/vault" --backup "$RUN/initial-00.json"
# 在本人的隔离复验机，使用同一独立核验的网络身份及本人带入的文件
python3 -B -m xchain.round3.field.wallet restore --vault "$RUN/read-only" --backup "$RUN/initial-00.json"
```

只读复验不要运行 `confirm-latest`。真正换机前须停用其他可签字实例，核实独立记录的本人地址和最新回执。已有签字时必须使用最新完整备份。丢失独立记录后无法证明零记录备份最新，禁止凭备份自身猜测和激活。

## 3　两台节点先互联

两机各执行一次。A 等待连入，B 仅主动连接 A。先检查各自的对时记录，双方均通过后再启动。任一方失败均停止，按第 2 节重新对时。不要加 `-pqfast`、`-pqbench8336`、调试选项或任何自动预挖脚本。

```bash
case "$ROLE" in
  A) LAN=192.168.50.10/28; PEER=192.168.50.11 ;;
  B) LAN=192.168.50.11/28; PEER=192.168.50.10 ;;
  *) exit 1 ;;
esac
python3 -B -m xchain.round5.clock check --role "$ROLE" --pqlan "$LAN" --peer "$PEER" --record "$CLOCK" || exit 1
```

两人核对两端对时检查均通过，确认临时密钥已清除，记录双方角色、复查时间和两人签字后，再在各自同一终端立即执行以下启动命令。禁止绕过对时复查单独启动。

```bash
python3 -B -m xchain.review1.ops.start node --role "$ROLE" --data "$DATA" \
  --seal "$RUN/seal.txt" --log "$LOG" --pqlan "$LAN" --peer "$PEER" --record "$CLOCK" \
  > "$LOG/node.out" 2>&1 &
```

使用带[点名准入](../../review2/peer/README.md)的配套节点和启动器。两端将已核对的 `--peer` 传为 `-pqpeer`，仅列明另一台节点。矿机地址不加入节点名单。仅配置 `-pqlan` 将拒绝启动。核对地址归属并在隔离交换机限制冒用，地址名单无法验证设备身份。

启动器会再次查时，按 A 等待、B 主动连 A 的固定配置启动并持续监督。首次运行核实本机实际高度后才会生成 node.ready。等本次日志目录出现该文件并核对 node.out，失败立即停机。每次重启改用全新 0700 日志目录，所有终端更新 LOG。切勿复用 PID、就绪文件或身份记录。登记的 node.pid 是节点子进程号。看到本轮就绪记录后，每机用同一终端执行以下只读核验。只有正常启动才能通过，加入模式不签发就绪记录。异常时本命令只报错，不修改权限，也不停止任何进程。

```bash
python3 -B -m xchain.review1.ops.start check --role "$ROLE" --data "$DATA" \
  --log "$LOG" --pqlan "$LAN" --peer "$PEER" --record "$CLOCK"
```

运行期间要在原有 30 分钟有效期内按[对时说明](../../round5/CLOCK.md)重新测量。两端用新密钥、原目录和新文件名，保留旧记录和隐藏编号，复核新结果并更新各终端的 `CLOCK`。启动器和矿池自动查同目录最新尝试。重测中暂不发任务、不提交，失败不沿用上次结果。记录过期或超差、设备变化、首块超窗等异常立即停矿核查。运行中检测不等于持续证明两机同步。

A、B 必须同时换用第七轮 v4 的整套程序。三网的网络名、网络和磁盘魔数、创世内容、签名域及数据子目录均已更换。重新计算封闭网创世证明、核对预期指纹和双方最终指纹。仅用全新目录，原网目录、备份和已签原件留在原处，不导入或重发。地址开头区分网络用途，不能据此判断新旧版本。

两机使用同一个 `-pqexpected`。缺项或本机证明与预期不同，节点拒绝启动。握手身份不一致时会断开连接并记录双方指纹。查看 `node.out` 和节点日志，按第 6 节停机核查，禁止用本机计算值覆盖固定身份。

两机正常启动后各执行以下命令。首次要求 `peers` 至少为 1，`genesis` 一致，高度 0，`bits` 为 `1a0290ef`。若节点重启则按实际链尖检查。没有对等节点或 RPC 尚未就绪时先检查连通、身份和日志。

```bash
python3 -B -m xchain.round3.field.collect status --data "$DATA"
python3 -B -m xchain.round4.field snapshot --role "$ROLE" --data "$DATA" \
  --seal "$RUN/seal.txt" --out "$LOG/identity-$ROLE.json"
```

身份导出命令末尾会自动等待 4 秒。双方都看到成功结果后再交接。等待不延长 30 分钟有效期，若仍报未来时间就停下排查并重新对时。

**先独立留存，再交接文件。创世身份需独立专家审查。**

1. 甲、乙两人分别直接查看 A、B 两个导出终端，按机器角色各自抄下两行“记录 SHA-256”的完整值，分别保管纸条或独立离线介质。另从第 2 节各自留存的原始记录取证明文件 SHA-256 和预期创世指纹。所有指纹均为 64 位小写十六进制，不得截短。
2. 甲、乙各自在可信终端执行下方命令一次，从自己的记录按 **A 记录、B 记录、证明文件、预期创世** 的顺序手工输入四个值。各自独立写下程序显示的最终指纹。禁止抄另一人的结果、从交换文件回填或把独立记录放在交接盘上。

```bash
python3 -B -m xchain.round5.identity
```

**固定计算规则**

- 记录按 `role,network,genesis,stamp,height,seal_sha256,observed` 顺序编码为单行 ASCII JSON 对象。字段名和字符串使用双引号，时间为 UTC 整秒，高度为整数，十进制无前导零，无空白。对这七项组成的对象逐字节计算一次 SHA-256，不含末尾换行。将其小写十六进制值作为末项 `record_sha256` 附在同一个 JSON 对象内，文件结尾加一个 LF。不要对整份文件再做哈希来代替记录指纹。
- 最终指纹为以下五行 ASCII 文本的一次 SHA-256。首行为固定字符串 `xchain-pq-v4/identity-pair/v1`，后四行按上述顺序逐行写入四个指纹。每行末尾均带一个 LF（`0x0a`），包括最后一行。不加标签、空格、空行或回车。证明文件指纹覆盖 `seal.txt` 原始全部字节，保留原有换行。

**A 接收并核对**

只将 B 刚导出的 `identity-B.json` 用可信离线介质带给 A，禁止复制钱包、节点凭据和数据。A 将介质路径替换为实际路径后执行下方命令。甲、乙按提示分别从自己的独立记录手工输入最终指纹，不回显。脚本重算 A、B 记录指纹，分别与各自附带值核对，再将重算的最终指纹与两人录入值核对。同时检查角色、网络、证明文件指纹、节点创世指纹、创世时间、高度、导出时间、本机运行节点和独立预期。

两端记录必须来自当次启动。超前、已满 30 分钟、缺少任何指纹或核对不一致都停止，不开矿池，按第 6 节停机核查。旧版无指纹记录不可补填。需重新采集时保留旧记录，改用新日志目录并在各终端更新 `LOG`，重新导出、独立抄录和计算。

该流程没有数字签名或新密钥。两人各自的纸面记录可信，才能发现交接途中连同附带指纹一起修改文件的情况。程序不能证明两人确实独立抄录，不能代替启动时的 `-pqexpected` 核对和节点握手检查。

```bash
SOURCE="/Volumes/XC-OFFLINE/identity-B.json"
[[ -f "$SOURCE" && ! -L "$SOURCE" && ! -e "$LOG/identity-B.json" && ! -L "$LOG/identity-B.json" ]] || exit 1
( set -C; cat "$SOURCE" > "$LOG/identity-B.json" ) || exit 1
python3 -B -m xchain.round4.field compare --data "$DATA" \
  --identity-a "$LOG/identity-A.json" --identity-b "$LOG/identity-B.json" || exit 1
```

核对通过后，两端各自启动前台采集。两端均已运行再开矿池。每台机器独立查本机链尖、完整有效分支和进程 CPU、常驻内存。不跨机读取节点 RPC 或进程。

```bash
python3 -B -m xchain.round3.field.collect record --role "$ROLE" --data "$DATA" \
  --pid "$(cat "$LOG/node.pid")" --out "$LOG/$ROLE.jsonl"
```

## 4　A 启动正式联调矿池，现场人员接入矿机

只能使用现场矿池，禁止绕开它直接通过节点 RPC 取模板或交块。两人核实节点高度、时间、对时记录与身份并签字保留结果。普通节点 RPC 本身不强制现场门禁。确认创世服务已停、临时端口 3332 已关闭。在 A 另开终端，先执行第 2 节环境设置。口令使用本轮专用的 16 至 32 个不含空格的可打印 ASCII 字符，通过本地交互输入。用户名仅限 1 至 64 个 ASCII 字母、数字、点、下划线或短横线。矿池只读入公开奖励地址，不接触钱包文件。

```bash
python3 -B -m xchain.review1.ops.start pool --data "$DATA" --record "$CLOCK" --peer 192.168.50.11 \
  --identity-a "$LOG/identity-A.json" --identity-b "$LOG/identity-B.json" \
  --address "$(cat "$RUN/address")" --worker lab.s21pro01 \
  --pqlan 192.168.50.10/28 --port 3333 --log "$LOG/pool.jsonl"
```

启动器先核对本次节点就绪文件、凭据归属和对时记录，再由甲、乙从各自保管的独立记录再次手工输入最终指纹。矿池在提示输入矿机口令前和输入后分别重读两份记录，按第 3 节重新计算并与同一组人工录入值核对，同时检查创世时间、节点高度和模板。任一轮失败均不启动监听。运行期间每 5 秒复核当前高度与时间。若报「模板未就绪」，先看创世时间是否尚未到，等本机时钟自然追上，**不要改系统时间，也不要改证明内容**。时间正常再查链尖、节点连接和本机日志。首块超时则停止起链并人工核查。

矿机管理端将矿池设为 `stratum+tcp://192.168.50.10:3333`，矿工名 `lab.s21pro01`，填同一个本次矿机口令，清空所有外部备用矿池。V1 是明文协议，严禁复用系统或钱包口令。使用基础协议、4 字节第二额外随机数和节点模板版本，不协商版本滚动。同一任务中额外随机数、时间戳和随机数三者均相同才算重复提交。若固件强制要求未支持的扩展，停止并记录，不降低验证标准。份额难度固定 262144，按 234 TH/s 理论约 4.81 秒一份。区块难度由节点模板决定。两者不能混作一个指标。

在第三个终端查看 A 的份额日志和两机状态。两机 `height` 均达到 1 以上，`first_block` 相同且非空，才记录首块成功。首块至第 147 块沿用起链目标，第 148 块起按上游 144 块窗口滚动调整。区块 1 至 4 不发补贴，第 5 块开始首期补贴为 10 测试币。矿池无预挖功能。

```bash
# A 查看份额。不要传出矿机口令。
tail -n 5 "$LOG/pool.jsonl"
# A、B 分别查看
python3 -B -m xchain.round3.field.collect status --data "$DATA"
```

## 5　奖励成熟后由 A 本机签署，两机各自确认

第 5 块在高度 504 达到 500 次确认，最早支出入块高度 505。备份与恢复先读[防旧备份回退说明](../../round6/backup.md)。1 测试币 = 100,000,000 最小单位。下面示例支付 1,000,000 最小单位，费率按每 1,000 字节 1,000 最小单位，实际手续费按签署后的字节数向上取整。脚本检查当前主链奖励、锁定脚本、金额、确认数、未花费状态及找零。B 的公开地址通过人工核对后在 A 输入。

```bash
read -r -p 'B 的完整单签测试地址 ' TO
python3 -B -m xchain.round3.field.wallet pay --vault "$RUN/vault" --data "$DATA" \
  --height 5 --to "$TO" --amount 1000000 --rate 1000 --receipt "$LOG/receipt.json"
```

A 持钥人核对来源、目标、金额、费率和找零后输入 `PAY`。脚本仅向本机节点提交一次，签名前在本机钱包目录独占登记来源。提交结果不明、出现重组或已有登记时停止人工核账，不重复签字，不移除登记。仅把公开凭据 `receipt.json` 离线带到 B 的 `$LOG` 下。请勿复制 `vault`、签字原文、口令、RPC 凭据或数据目录。

每次签字后立即将最新完整记录导出到本人私有的新路径。下例文件名仅使用一次。未签字时导出带加密认证的零条记录备份。只导出完整的带签字历史的加密备份，不拷贝 `encrypted.json` 代替。旧版仅含种子的文件不允许恢复。密钥和防重签存储需独立专家审查。

```bash
python3 -B -m xchain.round3.field.wallet export --vault "$RUN/vault" --backup "$RUN/full-01.json"
```

**仅需恢复时执行**。先停止原钱包，核实最新备份文件归本人所有，权限 0600，目录 0700。恢复到全新目录。后续使用恢复目录替换命令中的 `"$RUN/vault"`。不得同时启用两份钱包或回滚到旧备份。

```bash
python3 -B -m xchain.round3.field.wallet restore --vault "$RUN/restored" --backup "$RUN/full-01.json"
```

下一次自然出块后，A、B 各运行一次。未入块时仅重试以下只读核对。保留测试输出未花费，直至结束核账。核对交易号、金额、手续费及所在区块一致。两机必须分别使用第 2 节本机钱包生成的公开地址文件。A 核对奖励来源，B 独立核对收款地址，不能将 A 的凭据作为 B 的地址来源。

```bash
python3 -B -m xchain.round3.field.wallet verify --role "$ROLE" --data "$DATA" \
  --address-file "$RUN/address" --receipt "$LOG/receipt.json" --out "$LOG/proof-$ROLE.json"
```

## 6　收尾与故障停机

从首个自然块开始连续运行至少 24 小时，预计约 720 块。等首块和末块的采集时间也跨满 24 小时。正常结束时先在设备管理端停止矿机工作，等待两台节点链尖一致，尽快在 A 的矿池终端按 Ctrl+C，再在两台采集终端分别按 Ctrl+C。保留已完成的日志。两机各自执行下列本机命令。

```bash
python3 -B -m xchain.round3.field.collect status --data "$DATA"
python3 -B -m xchain.round3.field.collect stop --data "$DATA"
```

出现误连外部网络、口令泄露、分叉后付款回滚、异常拒绝、采集断档、磁盘或设备告警时，立即停矿并隔离，依次停矿池、采集和节点。遇到 RPC 不可用，先核对 `ps -p "$(cat "$LOG/node.pid")" -o pid=,command=` 确为本次节点，再向该 PID 发 `kill -TERM`。禁止清库重试。故障前后日志分开保留，不把中断前后时长拼成连续试验。

## 7　只汇总脱敏记录

在 A 离线汇总，保留第 2 节环境。仅将 B 的 `B.jsonl` 和 `proof-B.json` 放到 A 的 `$LOG`。填入实测的 B 时钟减 A 时钟偏差及全程误差界，单位为毫秒。没有可信校时时去掉最后两个时钟选项，保留原始观测差，校正延迟记为没有数据。

```bash
read -r -p 'B 减 A 的实测时差（毫秒） ' OFFSET
read -r -p '时差的误差界（毫秒） ' BOUND
python3 -B -m xchain.round3.field.summary --a "$LOG/A.jsonl" --b "$LOG/B.jsonl" \
  --pool "$LOG/pool.jsonl" --proof-a "$LOG/proof-A.json" --proof-b "$LOG/proof-B.json" \
  --out "$RUN/report" --offset-ms "$OFFSET" --clock-bound-ms "$BOUND"
```

- `blocks.csv` 按哈希核对两机。出块间隔使用 A 的单调时钟，表内另记头部时间、难度及相对变化。传播样本取该块首次作为主链链尖被两机各自轮询到的时刻差，保留正负值并扣除实测时钟偏差。轮询间隔约 250 毫秒，另有 RPC、调度和时钟误差，不能当作精确的网络单向延迟。先在侧链见到再转为主链的区块、批量补读的历史块和最终不在主链的区块均不计算传播差。
- `resources.csv` 每约 5 秒记录两台节点的进程 CPU、内存和连接数。单核满载记作 100%，多核可以超过 100%。首条没有前值。CPU 从系统进程累计时间差得出，分辨率受系统工具限制。常驻内存单位为 KiB。
- `summary.json` 区分有效、过期和拒绝份额。孤块数按两机观测到且已通过完整验证、最终不在共同主链的区块哈希去重。孤块率为孤块数除以所有观测到的已验证非创世块数。无效块、仅有头部的分支和未观察到的块不计。链尖不一致时孤块率留空。没有孤块率通过门槛。
- `max_submit_gap_s` 只检查 A 首次和最后一次观测到最终主链区块之间的有效份额，计入窗口起点到首份、相邻份额之间和末份到窗口终点的空档。过期和拒绝份额不填补空档。超过 180 秒标记待查。矿池启动到首块、末块到矿池停止的等待分别记作 `pool_start_to_first_block_s` 和 `last_block_to_pool_stop_s`，不参与 180 秒判定。出现负值表示日志没有覆盖完整窗口。
- 人工判定要求连续自然出块至少 24 小时、平均间隔 96 至 144 秒、奖励成熟并花费确认、结束链尖一致，另须报告实际孤块率。脚本还会标记采集缺口、节点掉线、有效份额空档及份额日志未覆盖的区块。`ready_for_review` 仅表示资料可供人工复核。指标缺失或日志中断需单独说明，不可声称通过。

## 仅本机复查脚本

下列命令只用虚构创世哈希、模拟 RPC、合成事件、临时测试密钥和回环协议夹具，不启动任何节点。勿把这里的哈希用于现场。脚本的合成时间和合成份额不计入任何实测结果。

```bash
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v xchain.round3.field.test_field
```
