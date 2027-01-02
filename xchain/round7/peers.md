# 第七轮本机回环握手与旧目录复验

**私链未验收，禁止合并。创世身份、连接管理和防堵需独立专家审查。**

[复验程序](peers.py)只用本机临时目录、回环地址和原版构建。未用旧链资料或现场数据。快测和压测各以一个同网双节点连接作为正例，双方均完成握手，分别查到一个有效对端及相同创世身份。在独立的失败用例中，每个目标接收下列 13 份真实版本报文。

| 来源 | 构建提交 | 发送的网络 | 每个目标收到的份数 |
|---|---|---|---:|
| M1 | `91d69a8` | 早期本机网 | 1 |
| M2 | `9345d1b` | 早期本机网 | 1 |
| v2 | `9301b8b` | 封闭、快测 | 2 |
| 第三轮 | `e7afdba` | 快测、压测 | 2 |
| 第四轮 | `91e121b` | 快测、压测 | 2 |
| 第五轮 | `ad31ba2` | 快测、压测 | 2 |
| 第六轮 | `21a9d37` | 快测、压测 | 2 |
| 本轮 | 见第七轮报告 | 另一个 v4 测试网 | 1 |

- 来源进程实际发出 `version`，程序核对长度、魔数、校验和、是否附有预期创世指纹，原样转发首帧。每个目标使用独立空目录。转发前查无封禁且没有对端，转发后连接关闭且没有回复，最终对端数为零，记录了来源地址的禁止连接状态。两个目标各拒绝 13 份，合计拒绝 24 份历史报文和 2 份 v4 跨网报文。每条保存实际报文的 SHA-256。测试期间只转发公开握手帧，不导出节点凭据。
- 第三轮旧帧长度 146 字节，末尾无创世指纹。第四至第六轮旧帧长度 178 字节，附 32 字节创世指纹。第四与第五轮的节点源码没有差异，两份已存构建指纹相同。[网络魔数比对](../../src/net/net_processing.cpp)先于对端创世指纹核对。此处错误魔数沿用 BSV 对错误消息头的处理，与同魔数错报创世指纹时的 15 秒限流分开验证。
- 实读来源及目标的首个区块文件，核对磁盘魔数及首个 80 字节区块头的双 SHA-256。第六轮快测、压测节点正常退出后，将各自当次测试的临时目录交给对应 v4 节点。两次都拒绝，目录内相对路径、权限、修改时间和文件内容的汇总指纹前后一致。封闭网仅用合成旧目录与标记文件验证相同拒绝条件。
- 第三至第六轮及本轮的封闭网正式程序均实测在缺少证明时拒绝启动，空目录未写入，无法取得这些封闭网的真实握手帧。封闭网正向启动、封闭网同网握手、涉及这些封闭网的跨网握手和真实封闭网数据目录均没有数据。v2 封闭网当时无需现场封印，可在回环环境采集真实报文。没有降低难度、伪造证明或向外部地址发起连接。
- 预采样时，第三轮进程收到关闭信号后 30 秒内未退出，该次测试停止并终止对应临时进程。正式复验等待本机服务就绪，核实节点报告的网络和创世后调用正常关闭命令，逐个检查返回码。旧节点代码和判断条件未修改。

## 复验命令

从仓库根目录运行，使用本机事先保留的可信构建。`M1`、`M2`、`OLD_DAEMON`、`PREV`、`FOURTH`、`DAEMON` 依次指向 M1、M2、v2、第三轮、第四轮及本轮可执行文件。`BASELINE` 和 `SIX` 分别指向第五、六轮构建根目录。每份输出的 `binary` 行列出本次实际文件指纹，历史样本的指纹须与程序预定义的归档值逐一相同。重建程序的字节可能不同，应单独核实来源，不得混用成历史样本。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS
lab=$(mktemp -d)
for mode in 0 1; do
  XCHAIN_BENCH8336="$mode" python3 -B -m xchain.round7.peers \
    --scratch "$lab" --daemon "$DAEMON" --m1 "$M1" --m2 "$M2" \
    --v2 "$OLD_DAEMON" --third "$PREV" --fourth "$FOURTH" \
    --fifth "$BASELINE/src/bitcoind" --sixth "$SIX/src/bitcoind" \
    > "$lab/target-$mode.jsonl"
  tail -1 "$lab/target-$mode.jsonl"
done
```

## 第八轮补跑时使用本平台的构建记录

默认不加参数，仍逐一核对上表七份旧程序的 Mac 归档指纹。仅当本次从已核实的源码独立重建旧程序时，才加 `--build-manifest FILE`。不能直接对待测程序现算指纹填入清单。这会让错误的程序也通过核对。清单应取自可信的构建记录，程序只能验证文件与记录一致，无法独立证明记录的来源。

**第五轮要用 `ad31ba2`。** 第七轮 Linux 归档的 [fifth/commit.txt](../../doc/xchain/PR1-第七轮-Linux-20261229/evidence/build/fifth/commit.txt) 记录的是 `b7127c0`。即使两版节点源码相同，也必须按 `ad31ba2` 在新目录构建，保留新记录。不得改写原提交号、原报告或清单中的提交号来通过检查。第四、五轮即便指纹相同，也要分别使用各自构建路径。

每次构建前确认源码目录干净，用 `git rev-parse HEAD` 记录完整提交号。构建成功后，在对应构建目录用 `sha256sum src/bitcoind src/bitcoin-cli` 记录指纹，Mac 可用 `shasum -a 256`。两份原始记录分别保存到同一轮构建证据的 `<版本>/commit.txt` 和 `<版本>/programs.sha256`。保留构建日志、平台和工具链信息。第七轮用过的[构建步骤](../../doc/xchain/PR1-第七轮-Linux-20261229/evidence/commands/build.txt)可参考，不能拿上次的指纹替代这次记录。

清单采用 UTF-8 JSON。顶层仅含 `platform`、`machine` 和 `binaries`，前两项分别取当前 Python 的 `sys.platform` 和 `platform.machine()`。`binaries` 以七个版本名为键。每项仅含完整 40 位源码提交号 `commit`、可执行文件绝对路径 `path`、64 位小写十六进制指纹 `sha256`。缺项、多项、重复键、平台或架构不符、提交号不符、路径不符、重复真实路径、指纹不符均在启动节点前停止。不会回退到默认模式。

从仓库根目录运行，先按上节设置所有程序路径和 `XCHAIN_DEPS`。另设 `BUILD_RECORDS` 指向本次七组独立构建记录所在目录。先核对构建日志中的平台、路径和来源，再用下列命令汇总。

```bash
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS
lab=$(mktemp -d)
export MANIFEST="$lab/old-builds.json"
export BUILD_RECORDS M1 M2 OLD_DAEMON PREV FOURTH BASELINE SIX
python3 -B - <<'PY'
import json, os, platform, re, sys
from pathlib import Path
from xchain.round7.peers import OLD

records = Path(os.environ['BUILD_RECORDS'])
binaries = {}
variables = dict(m1='M1', m2='M2', v2='OLD_DAEMON', third='PREV',
                 fourth='FOURTH', fifth='BASELINE', sixth='SIX')
for key, variable in variables.items():
    path = Path(os.environ[variable])
    if key in ('fifth', 'sixth'):
        path /= 'src/bitcoind'
    source = records / key
    commit = (source / 'commit.txt').read_text().strip()
    if commit != OLD[key][0]:
        raise SystemExit('unexpected build commit for ' + key)
    lines = (source / 'programs.sha256').read_text().splitlines()
    digest, = [line.split()[0] for line in lines if line.split()[1:] == ['src/bitcoind']]
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise SystemExit('invalid build digest for ' + key)
    binaries[key] = dict(commit=commit, path=str(path.resolve(strict=True)), sha256=digest)
data = dict(platform=sys.platform, machine=platform.machine(), binaries=binaries)
with Path(os.environ['MANIFEST']).open('x', encoding='utf-8') as stream:
    print(json.dumps(data, indent=2), file=stream)
PY

for mode in 0 1; do
  XCHAIN_BENCH8336="$mode" python3 -B -m xchain.round7.peers \
    --scratch "$lab" --daemon "$DAEMON" --m1 "$M1" --m2 "$M2" \
    --v2 "$OLD_DAEMON" --third "$PREV" --fourth "$FOURTH" \
    --fifth "$BASELINE/src/bitcoind" --sixth "$SIX/src/bitcoind" \
    --build-manifest "$MANIFEST" \
    > "$lab/target-$mode.jsonl" 2> "$lab/target-$mode.stderr"
  cat "$lab/target-$mode.stderr"
  tail -1 "$lab/target-$mode.jsonl"
done
```

保留清单、两份标准错误输出和两份 JSONL。标准错误中的 `fingerprint_source=mac-archive` 表示使用 Mac 归档指纹，`fingerprint_source=platform-build` 表示使用本平台构建指纹，后者同时记录清单原始字节的 SHA-256。JSONL 格式不变，`binary` 行保留原短提交号和实际程序指纹。两组都要核对 `complete` 行的 `foreign_rejected` 为 13、`passed` 为真，并逐项核对同网正例和旧目录指纹前后一致。
