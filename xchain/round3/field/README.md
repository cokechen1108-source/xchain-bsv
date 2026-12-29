# 双机与 S21 Pro 封闭联调手册

**私链未验收，禁止合并。** 本轮只交准备材料。两台物理机联调、真实矿机、24 小时自然出块、传播延迟、孤块率、真实份额、实机性能和实机奖励花费均没有数据。现场文件确定创世身份、启动时固定预期指纹的机制，以及起链难度、共识、资金、密钥、签名、脚本和防堵设计需独立专家审查。

以下为负责人另行组织的现场步骤。仅限不接公网的物理隔离网、全新测试身份和测试币。没有厂商固件兼容性结论。先由现场人员确认设备、供电、散热、物理隔离、时钟和停机方式。真实矿机首次验证前禁止以此流程对外提供服务。

## 1　两台机器准备同版程序

示例用 Bash，A 为节点和矿池，B 为独立验证节点，矿机为一台 234 TH/s 机型。三者接同一隔离交换机，无公网默认路由、转发或端口映射。A 用 `192.168.50.10/28`，B 用 `192.168.50.11/28`，矿机用 `192.168.50.12/28`。替换为现场实际地址。`-pqlan` 和 `--pqlan` 只接受指定的有效私网主机地址和 /24 至 /30 前缀，排除网段首地址和广播地址。三台同网需考虑可用地址数量。节点间只放行 TCP 39663。创世准备期间仅向指定矿机临时开放 A 的 TCP 3332。创世完成后停掉临时服务，关闭 3332，矿机到 A 的矿池端口只留 TCP 3333。两台节点的 TCP 39662 只在本机使用。不要把 RPC、钱包或管理面板开放到局域网。两机先通过同一离线时源对时，记录开始与结束时 B 减 A 的时差及误差界。记录期间不手动跳时。

两机各准备同一已核验提交的源码、对应平台的离线工具链和依赖包。需要 CMake、Ninja、C++20、Python 3.9 以上、带 ML-DSA-44 的 OpenSSL 3.5 以上、项目构建要求的 Boost 和 libevent 等依赖。示例把依赖前缀设为 `$HOME/xc-offline/deps`，其中 `lib` 含本机对应的 `libcrypto.3.dylib` 或 `libcrypto.so.3`。在两台机器的仓库根目录分别执行一次，使用全新绝对路径。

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

按[创世准备手册](../GENESIS.md)处理。仅 A 用单台矿机解出一份证明并验证，使用离线介质将原件 `seal.txt` 交给 B，B 不重算。两人逐字核对创世指纹和证明文件 SHA-256，并将固定身份单独留存。双方都按手册从独立记录录入 `expected.txt`。这个值不能从各自的证明临时推导。

未来容差 0 秒，等于本机当前时间可通过。首次起链要求创世时间起算未满 86,400 秒就完成双机互联和第 1 块。旧目录重启若已满 24 小时，预检会提示仅可先启动原节点核实高度。未出第 1 块时禁止开矿池。已有第 1 块的链可正常重启，不再受 24 小时限制。此规则只用于现场启动与矿池操作，未改变区块有效性。

每个新终端都从仓库根目录执行这一段。A 的 `ROLE=A`，B 改为 `ROLE=B`。

```bash
set -eu
umask 077
export ROLE=A RUN="$HOME/xc-field-01" XCHAIN_DEPS="$HOME/xc-offline/deps"
export DATA="$RUN/data" LOG="$RUN/log"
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

两机人工核对完整创世哈希。首次各自创建一次钱包，按提示输入本机独立强口令并复验。重启禁止再次执行新建命令。只会显示公开单签地址。妥善保管本机钱包和口令，口令不出现在命令行。A 是奖励地址，B 是测试收款人。两人通过可信离线渠道核对公开地址。

```bash
python3 -B -m xchain.round3.field.wallet new --vault "$RUN/vault" > "$RUN/address"
cat "$RUN/address"
```

## 3　两台节点先互联

两机各执行一次。A 等待连入，B 仅主动连接 A。不要加 `-pqfast`、`-pqbench8336`、调试选项或任何自动预挖脚本。

```bash
case "$ROLE" in
  A) LAN=192.168.50.10/28; set -- ;;
  B) LAN=192.168.50.11/28; set -- -connect=192.168.50.10:39663 ;;
  *) exit 1 ;;
esac
"$RUN/bin/bitcoind" -xchainpq=1 -pqgenesis="$SEAL" -pqexpected="$EXPECTED" -datadir="$DATA" \
  -port=39663 -rpcport=39662 -pqlan="$LAN" "$@" \
  > "$RUN/node.out" 2>&1 &
echo "$!" > "$RUN/node.pid"
```

A、B 必须同时换用第四轮的程序。第三轮的同名 v3 节点没有在握手中提供创世指纹，新程序也会断开这类连接。网络名、魔数和签名域不变。

两机使用同一个 `-pqexpected`。缺项或本机证明与预期不同，节点拒绝启动。握手身份不一致时会断开连接并记录双方指纹。查看 `node.out` 和节点日志，按第 6 节停机核查，禁止用本机计算值覆盖固定身份。

两机正常启动后各执行以下命令。首次要求 `peers` 至少为 1，`genesis` 一致，高度 0，`bits` 为 `1a0290ef`。若节点重启则按实际链尖检查。没有对等节点或 RPC 尚未就绪时先检查连通、身份和日志。

```bash
python3 -B -m xchain.round3.field.collect status --data "$DATA"
python3 -B -m xchain.round4.field snapshot --role "$ROLE" --data "$DATA" \
  --seal "$RUN/seal.txt" --out "$LOG/identity-$ROLE.json"
```

只将 B 刚导出的 `identity-B.json` 用可信离线介质带给 A，禁止复制钱包、节点凭据和数据。A 将介质路径替换为实际路径后执行。脚本自动核对 A、B 的角色、原件指纹、节点创世指纹、创世时间、本机运行节点和独立预期。两端身份记录必须来自当次启动，文件本身未签字，依靠现场人员保管和可信交接。超前或已满 30 分钟即拒绝。任何不一致都停止，不开矿池，按第 6 节停机核查。需重新采集时保留旧记录，改用新日志目录并在各终端更新 `LOG`，不得复用旧快照。

```bash
SOURCE="/Volumes/XC-OFFLINE/identity-B.json"
[[ -f "$SOURCE" && ! -L "$SOURCE" && ! -e "$LOG/identity-B.json" && ! -L "$LOG/identity-B.json" ]] || exit 1
( set -C; cat "$SOURCE" > "$LOG/identity-B.json" )
python3 -B -m xchain.round4.field compare --data "$DATA" \
  --identity-a "$LOG/identity-A.json" --identity-b "$LOG/identity-B.json"
```

核对通过后，两端各自启动前台采集。两端均已运行再开矿池。每台机器独立查本机链尖、完整有效分支和进程 CPU、常驻内存。不跨机读取节点 RPC 或进程。

```bash
python3 -B -m xchain.round3.field.collect record --role "$ROLE" --data "$DATA" \
  --pid "$(cat "$RUN/node.pid")" --out "$LOG/$ROLE.jsonl"
```

## 4　A 启动正式联调矿池，现场人员接入矿机

确认创世服务已停、临时端口 3332 已关闭。在 A 另开终端，先执行第 2 节环境设置。口令使用本轮专用的 16 至 32 个不含空格的可打印 ASCII 字符，通过本地交互输入。用户名仅限 1 至 64 个 ASCII 字母、数字、点、下划线或短横线。矿池只读入公开奖励地址，不接触钱包文件。

```bash
python3 -B -m xchain.m2.mining.stratum --field --data "$DATA" \
  --identity-a "$LOG/identity-A.json" --identity-b "$LOG/identity-B.json" \
  --address "$(cat "$RUN/address")" --worker lab.s21pro01 \
  --pqlan 192.168.50.10/28 --port 3333 --log "$LOG/pool.jsonl"
```

矿池启动时和输入口令后分别核对两份记录、创世时间、节点高度和模板。运行期间每 5 秒复核当前高度与时间。若报「模板未就绪」，先看创世时间是否尚未到，等本机时钟自然追上，**不要改系统时间，也不要改证明内容**。时间正常再查链尖、节点连接和本机日志。首块超时则停止起链并人工核查。

矿机管理端将矿池设为 `stratum+tcp://192.168.50.10:3333`，矿工名 `lab.s21pro01`，填同一个本次矿机口令，清空所有外部备用矿池。V1 是明文协议，严禁复用系统或钱包口令。使用基础协议、4 字节第二额外随机数和节点模板版本，不协商版本滚动。同一任务中额外随机数、时间戳和随机数三者均相同才算重复提交。若固件强制要求未支持的扩展，停止并记录，不降低验证标准。份额难度固定 262144，按 234 TH/s 理论约 4.81 秒一份。区块难度由节点模板决定。两者不能混作一个指标。

在第三个终端查看 A 的份额日志和两机状态。两机 `height` 均达到 1 以上，`first_block` 相同且非空，才记录首块成功。首块至第 147 块沿用起链目标，第 148 块起按上游 144 块窗口滚动调整。区块 1 至 4 不发补贴，第 5 块开始首期补贴为 10 测试币。矿池无预挖功能。

```bash
# A 查看份额。不要传出矿机口令。
tail -n 5 "$LOG/pool.jsonl"
# A、B 分别查看
python3 -B -m xchain.round3.field.collect status --data "$DATA"
```

## 5　奖励成熟后由 A 本机签署，两机各自确认

第 5 块在高度 104 达到 100 次确认，最早支出入块高度 105。1 测试币 = 100,000,000 最小单位。下面示例支付 1,000,000 最小单位，费率按每 1,000 字节 1,000 最小单位，实际手续费按签署后的字节数向上取整。脚本检查当前主链奖励、锁定脚本、金额、确认数、未花费状态及找零。B 的公开地址通过人工核对后在 A 输入。

```bash
read -r -p 'B 的完整单签测试地址 ' TO
python3 -B -m xchain.round3.field.wallet pay --vault "$RUN/vault" --data "$DATA" \
  --height 5 --to "$TO" --amount 1000000 --rate 1000 --receipt "$LOG/receipt.json"
```

A 持钥人核对来源、目标、金额、费率和找零后输入 `PAY`。脚本仅向本机节点提交一次，签名前在本机钱包目录独占登记来源。提交结果不明、出现重组或已有登记时停止人工核账，不重复签字，不移除登记。仅把公开凭据 `receipt.json` 离线带到 B 的 `$LOG` 下。请勿复制 `vault`、签字原文、口令、RPC 凭据或数据目录。

每次签字后立即将最新完整记录导出到本人私有的新路径。下例文件名仅使用一次。尚无签字记录时不能导出签字备份。只导出完整的带签字历史的加密备份，不拷贝 `encrypted.json` 代替。旧版仅含种子的文件不允许恢复。密钥和防重签存储需独立专家审查。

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

出现误连外部网络、口令泄露、分叉后付款回滚、异常拒绝、采集断档、磁盘或设备告警时，立即停矿并隔离，依次停矿池、采集和节点。遇到 RPC 不可用，先核对 `ps -p "$(cat "$RUN/node.pid")" -o pid=,command=` 确为本次节点，再向该 PID 发 `kill -TERM`。禁止清库重试。故障前后日志分开保留，不把中断前后时长拼成连续试验。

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
