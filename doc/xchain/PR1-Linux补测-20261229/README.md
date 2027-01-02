# xChain PR #1 · Linux 正式构建补测

**私链未验收，禁止合并。**　2026 年 12 月 29 日（北京时间） · [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)

**方案 B 编出了三个版本的 Linux 节点。12 项主回归全部重跑，最终结果在第四轮 macOS 已测范围内一致。** 奖励、费用、区块预算、签署授权和软件出块重组也通过。单列的 P2 仍没有数据。现场联调和独立审查尚未完成。

原构建方式再次失败。方案 A 换用 Clang 后遇到另一处编译错误。方案 B 回到 GCC，保留系统函数地址检查的警告，允许编译继续。没有改动源码、构建文件、测试脚本、手册或旧报告。**编译办法、共识、资金、密钥、签名、脚本、防堵和创世身份均需独立专家审查。**

## 1　与第四轮逐项对照

“一致”指表中检查的行为和设置。跨系统的程序指纹、运行时间、浏览器补丁版本和加固宏值有差别，详见附录。[对比表下载](evidence/comparison.tsv) · [核对明细](evidence/behavior-comparison.json) · [全部测试调用](evidence/logs/commands.txt)

| 序号 | 检查项 | 第四轮 macOS | Linux 实测 | 是否一致 |
| --- | --- | --- | --- | --- |
| 1 | 起步难度 | 0x1a0290ef，234 TH/s 下期望 120.000317 秒 | 0x1a0290ef，234 TH/s 下期望 120.000317 秒 | 一致 |
| 2 | 调难 | 前 147 块固定，第 148 块起滚动 144 块，4 档各 1,200 块共 4,800 次吻合 | 第 148 块起滚动调难，4 档共 4,800 次吻合，完整序列也与 macOS 相同 | 一致 |
| 3 | 正式构建和调试开关 | 正式构建成功，优化与加固开启，两项运行自检关闭 | 方案 B 正式构建成功。优化、加固已核实，第四轮节点库运行探针读得两项均为关 | 一致（构建方法有差异） |
| 4 | 验签上限 | 单笔 128 通过、129 拒绝。封闭网和快测网 1,024，压测网 8,336。1,025 和 8,337 被拒，封闭网或带局域网参数不能启用压测 | 单笔 128 通过、129 拒绝。快测 1,024、压测 8,336 到限通过，各超 1 次被拒。封闭网默认 1,024，两个违规启动均被拒 | 一致 |
| 5 | 断线取回 | 五种操作各取回一次，原文和交易号一致。25 次篡改无弹窗、无提交 | 五种原文和交易号均相同，25 次篡改无弹窗、无提交。首次端口占用，分开运行通过 | 一致（复测） |
| 6 | 签字日志 | 两条路径各签 5,001 笔，恢复后逐笔验签并拒绝重签 | 两条路径各签 5,001 笔，各复验 5,001 笔，各拦截重签 5,001 笔，均未广播 | 一致 |
| 7 | 信用索引 | 27 项通过，含大计数、拒绝非最短编码和保留双方共同签字付款索引 | 同名 27 项全部通过，大计数、编码边界和共同签字付款索引均覆盖 | 一致 |
| 8 | 局域网地址拦截 | 拒绝网段首地址、广播地址和保留目标，显示中文提示 | 两种网段的首地址和广播地址、保留目标均被拒，中文提示保留 | 一致 |
| 9 | 网络隔离 | v2 两网及压测网向快测网的连接断开，同网新节点同步 | v2 两网和压测网共三次跨网握手断开，新版同网节点同步成功 | 一致 |
| 10 | 创世时间 | 高度 0 时 −1 秒拒绝，0、300、86,399 秒通过，86,400、86,401 秒拒绝。86,401 秒高度 1 和 172,800 秒高度 720 通过 | 模拟时钟 8 组时间、高度和消息逐条相同 | 一致（模拟） |
| 11 | 唯一创世身份 | 缺失、格式错误或不符时不写目录。不同身份、缺指纹和旧 v3 断开，同身份可连 | 三种启动负例均不写目录，身份不同或缺失会断开并记日志，旧 v3 断开，同身份连接 | 一致 |
| 12 | 旧备份拒绝 | 扩展和现场钱包拒绝只有种子的旧备份。新钱包可签，完整恢复后拒绝重签 | 扩展和现场钱包均拒绝旧备份。新钱包可签，完整恢复后拒绝重复签字 | 一致 |
| 附 | 奖励、费用等 | 总量差额 0，按字节计费，区块预算、签署授权和软件出块重组通过 | 总量差额 0，按字节计费、预算、签署授权和重组通过 | 一致 |
| P2 | 节点拒绝未来创世时间 | 没有数据 | 没有数据。缺少真实封闭网创世证明，快测网不执行这一条件 | 无法判断 |

## 2　关键证据

- **难度与调难。** [节点库计算](evidence/sim/summary.json)和[轻客户端独立复算](evidence/sim/compare.json)覆盖四档算力。[完整序列](evidence/sim/series.txt)与 macOS 逐字节相同。使用合成时间和未求解的模板，不能据此推算真机表现。
- **验签上限。** [单笔边界](evidence/chain/accept.jsonl)、[区块预算](evidence/chain/budget.jsonl)、[快测网](evidence/bench/xchain-pq-fast-v3.jsonl)和[压测网](evidence/bench/xchain-pq-load-v3.jsonl)均通过。每网全单签、全双签、混合各 1 块，[共 6 块、21,060 笔交易](evidence/bench/summary.json)均入池，两端一致。封闭网的 1,024 次仅核实参数，没有封闭网实块。未调整上限或重算性能结论。
- **网络和创世身份。** [启动拒绝与中文提示](evidence/chain/isolation.jsonl)、[旧网与压测网断开](evidence/chain/peers.jsonl)、[指纹与握手](evidence/chain/identity.jsonl)、[同网区块同步与重组](evidence/chain/check_pool.jsonl)均有 Linux 节点记录。不同和缺失指纹使用回环消息，旧版本使用实编程序。没有使用两份真实封闭网证明。
- **取回与防重签。** [两端浏览器](evidence/r8/browser.json)完成 2 次付款请求、24 次弹窗确认、15 笔交易、13 条记录。直付、付款凭证、履约、好评和指控均取回原文。损坏文件没有引发付款。回退 3 块并接入 4 块后双方停止，重复付款为 0。[内存恢复](evidence/wallet/capacity.json)与[真实表单导入](evidence/wallet/full-import.json)分别核对 5,001 笔。[五个浏览器配置](evidence/wallet/wallet.json)、[模拟后台](evidence/wallet/worker.json)、[第三轮完整备份](evidence/wallet/previous-v3.json)及[现场钱包](evidence/tests/backup.txt)均按预期处理新旧备份。
- **单元测试。** [创世服务 11 项](evidence/tests/genesis.txt)、[时间与身份 5 项](evidence/tests/time_identity.txt)、[现场脚本 8 项](evidence/tests/pool.txt)、[备份 6 项](evidence/tests/backup.txt)、[信用索引 27 项](evidence/tests/compactsize.txt)，共 57 项通过。逐一核对用例名称和 8 组模拟时钟输出。
- **附项。** [奖励差额](evidence/sim/rewards.json)为 0。[费用检查](evidence/chain/policy.jsonl)中两个节点对同一笔 3,839 字节交易采用不同的打包费率，选入结果不同，最终认可同一区块。[签署授权](evidence/chain/authorization.jsonl)拒绝四种错误输入，接受正确的双输入交易。目标出块间隔为 120 秒，1 测试币等于 100,000,000 最小单位。

## 3　失败、差异与未测范围

1. **两次编译失败。** GCC 基线在校验库停止，方案 A 在锁注解停止。原始错误与方案 B 的影响范围见附录 A。未修改源文件。
2. **R8 第一次未能启动。** [错误原文](evidence/logs/r8-browser.log.stderr)为 `OSError: [Errno 98] Address already in use`。[首次事件](evidence/r8/launch-attempt.jsonl)只有版本和启动停止，没有进入付款流程。[随后检查](evidence/host/11-browser-check.txt)发现回环端口仍有等待关闭的连接，与前一组浏览器测试刚结束的情况相符，无法确认报错瞬间的占用者。[一次端口预检](evidence/host/11b-r8-separate.log)也阻止了启动。等三个端口自然空闲后，用全新目录和浏览器配置[独立运行成功](evidence/host/11c-r8-separate.log)，未重发付款。共记录 29 次测试命令，唯一非零退出是第一次启动 R8，核对明细中保留该项。
3. **运行提示。** 部分隔离检查打印 [外连上限从 8 降至 0](evidence/logs/accept.jsonl.stderr) 的警告。与[未启用对等连接时上限设为 0](../../../src/bitcoind.cpp#L189)及[启动时限制外连数](../../../src/init.cpp#L2275-L2279)相符。相关测试均正常结束。
4. **P2 没有数据。** [节点启动](../../../src/bitcoind.cpp#L161-L180)先核对[有效创世证明](../../../src/chainparams.cpp#L1564-L1584)和预期指纹，再检查未来时间。快测网不执行该条件。没有真实封闭网证明，仅调整测试进程的时钟也无法到达此处。未改系统时间、未伪造证明。首次使用真实证明时仍需记录。8 组模拟结果仅覆盖现场脚本。
5. **现场仍没有数据。** 包括真实创世证明与正向启动、首块、两台物理机同步与传播、S21 Pro 真机兼容和份额、连续 24 小时自然出块、孤块数与孤块率、真实奖励成熟后花费与确认、独立专家签字。

## 4　隔离与清理

准备阶段仅获取指定仓库、Ubuntu 官方镜像及编译和测试依赖。随后在虚拟机防火墙中只保留回环和对 Mac 管理连接的应答。所有构建和测试另在只有回环网卡的网络空间中运行。测试前后两层外网访问检查均失败。未连接公网节点或 67.21.76.232，未对外开放测试端口，未使用真实密钥、资金或矿机。Mac 上的仓库同步与报告交付独立于虚拟机。

**环境已删除。** 导出、校验并打开报告后，删除了本次新建的虚拟机、虚拟磁盘、临时管理密钥和 Ubuntu 镜像。Lima 2.2.0 保留，未操作其他实例。[清理与复查记录](evidence/host/cleanup.txt)

## 附录 A　构建过程和错误原文

本机为 Apple M3 Ultra，32 核、512 GiB 内存，检查时可用约 5.95 TB。Lima 2.2.0 初始没有实例。新实例 `xchain-linux-retest-20261229` 设在独立临时目录，使用 Apple 虚拟化框架、16 核、48 GiB 内存、54 GiB 虚拟盘。Ubuntu 24.04.5 LTS，aarch64，内核 6.8.0-155-generic。未挂载 Mac 目录，未转发代理或服务端口。

[本机检查原文](evidence/host/00-mac.txt) · [镜像与虚拟机配置](evidence/host/ubuntu.yaml) · [启动记录](evidence/host/03-vm.log) · [Linux 环境](evidence/build/environment.txt) · [构建汇总](evidence/build.json)

| 先后 | 编译设置 | v4 结果与原始证据 |
|---|---|---|
| 基线 | GCC 13.3.0，沿用上次参数 | [失败](evidence/build/baseline-v4/build.log)。系统函数地址判空警告被当成编译错误，复现上轮问题 |
| 方案 A | Ubuntu Clang 18.1.3，单独指定 C 和 C++ 编译器 | [失败](evidence/build/A-v4/build.log)。线程安全注解不接受参数包展开，未改代码 |
| 方案 B | GCC 13.3.0，在 C 与 C++ 的 Release 参数末尾加 `-Wno-error=address` | [成功](evidence/build/B-v4/build.log)。保留该类警告。再用相同方案编译 [v3](evidence/build/B-v3/build.log) 和 [v2](evidence/build/B-v2/build.log) 均成功 |

基线与方案 A 各自的首个编译错误如下。每次都使用空的独立构建目录。未将 GCC 失败后留下的对象文件交给 Clang 或方案 B。

```text
src/leveldb/crc32c/src/./crc32c_arm64_check.h:43:37: error: the address of ‘long unsigned int getauxval(long unsigned int)’ will never be NULL [-Werror=address]
src/sync.h:413:41: error: attribute 'acquire_capability' does not support argument pack expansion
```

**来源判断。** [CRC32C 的头文件](../../../src/leveldb/crc32c/src/crc32c_arm64_check.h#L43)和[该库构建文件](../../../src/leveldb/crc32c/CMakeLists.txt#L53-L56)与官方 BSV v1.2.3 的 Git 对象相同。[三版与上游的对象比对](evidence/host/source-origin.txt)及[上轮 Linux 记录](../PR1-Linux-20261229/evidence/host/18-node-only.log)表明，问题位于原版已有的 ARM64 编译路径，三个版本在上次 GCC 构建时都复现。本次基线只重编 v4。[Clang 报错位置](../../../src/sync.h#L413)及[注解宏](../../../src/threadsafety.h#L32)也[与上游相同](evidence/host/clang-source.txt)。没有单独构建官方原版，也没有 x86_64 Linux 数据。

**方案 B 的实际影响。** 这是针对整类地址诊断的例外，范围不限于某一行。每版 CMake 生成 440 条编译命令，全部带这个参数。只有 4 条同时使用 `-Werror`，都属于 CRC32C，且例外出现在 `-Werror` 后面，包含 ARM64 目标。其余 436 条没有 `-Werror`。这 440 条是配置生成的命令数，构建仅执行两个指定目标及其依赖。每版正式编译前，均用实际参数对报错文件作语法检查，警告仍显示为 `[-Waddress]`，退出码为 0。未全局关闭警告或停用 ARM64 校验代码。

[第四轮范围核对](evidence/build/B-v4/scope.log) · [完整相关命令](evidence/build/B-v4/scope-commands.json) · [v3 范围核对](evidence/build/B-v3/scope.log) · [v2 范围核对](evidence/build/B-v2/scope.log)

例外只改变该类编译诊断是否导致失败，没有改写判断、签字算法或网络规则。三版命令行程序的指纹分别与上轮 GCC 的对应产物相同。上次未生成 Linux 节点，无法据此证明节点机器码相同。跨平台按设置与行为对照，**编译办法及其影响需独立专家审查**。

### 构建参数与程序检查

编译时使用 CMake 3.31.10、Ninja 1.11.1、OpenSSL 3.6.5（确认 ML-DSA-44 可用）、Boost 1.83、libevent 2.1.12。回归使用 Python 3.12.3、Node v22.23.2、Playwright 1.60.0、Chromium 148.0.7778.0。第四轮 macOS 使用 Apple Clang 21.0.0、Python 3.9.6 和 Chrome 148.0.7778.96。以下为 v4 方案 B 的关键命令。基线移除两处地址警告例外。方案 A 在基线配置中增加 `-DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++`。

```bash
export XCHAIN_DEPS="$HOME/xc-deps" CPATH="$HOME/xc-deps/include"
export PATH="$XCHAIN_DEPS/bin:$HOME/py/bin:$HOME/node-v22.23.2-linux-arm64/bin:$PATH"
cd "$HOME/v4"
BUILD="$HOME/xc-B-v4"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" \
  -DCMAKE_C_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF -DBUILD_BITCOIN_UPNP=OFF \
  -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF -DUSE_HARDENING=ON -Denable_debug=OFF
cmake --build "$BUILD" --target bitcoind --target bitcoin-cli --parallel 16
```

六个入口的编译命令均有 `-O2`、`-g0`、`-UNDEBUG` 和 `-fstack-protector-all`。按各入口实际参数预处理，均得到 `_FORTIFY_SOURCE=3`，macOS 显式指定 2。六个产物都能查到栈保护符号，`readelf -h -d` 均显示 DYN 和 PIE。[v4 预处理输出](evidence/build/B-v4/preprocess.txt) · [节点 ELF](evidence/build/B-v4/bitcoind-elf.txt) · [命令行 ELF](evidence/build/B-v4/bitcoin-cli-elf.txt)

| 版本与提交 | bitcoind SHA-256 | bitcoin-cli SHA-256 |
|---|---|---|
| [v4](evidence/build/B-v4/programs.sha256) `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f` | `cdd354d6940f8aa8054bb144220514c84abb7842d583f9ead4c8fdb0a2323cfc` | `79a48d95abb417d52b4e87cab92c3145705db63d3aa8d44fb53c7504b29456a3` |
| [v3](evidence/build/B-v3/programs.sha256) `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` | `0243063cf50fd0106c1b51ac7f576b0f02a3964d27bfe3c6055bf87b612c8a35` | `d88f3b2eae7c38dc5782cf84aa00a0ce69c0fcab8827b25ddf8dfc0e7f32791d` |
| [v2](evidence/build/B-v2/programs.sha256) `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa` | `f5aed710f0cac05df7e3cb9ed3a783fb3a0187f671e14df07bf45eeb8b8940de` | `240d66ebf914f8085bea6a6700b4e062859182c64a47dbc7afe1bcb5c4426319` |

三版编译开关均为 `enable_debug=OFF`。链参数里的两项默认自检另行核对，依次为 `fDefaultConsistencyChecks` 和 `fTestBlockCandidateValidity`。

| 版本 | 源码值 | 同版节点库运行结果 |
|---|---|---|
| [第四轮](evidence/build/B-v4/source-flags.txt) | 关、关 | [0、0](evidence/sim/summary.json) |
| [第三轮](evidence/build/B-v3/source-flags.txt) | 关、关 | [0、0](evidence/logs/v3-probe.txt) |
| [上一代](evidence/build/B-v2/source-flags.txt) | 开、开 | 没有数据，该版本没有同一套探针 |

v4 与 v3 使用各自源码中的[原版难度探针](../../../xchain/round3/difficulty.cpp#L38-L51)，执行与各自节点相同的库代码并读取链参数。未找到可从节点接口同时读出这两个内部值的命令，三版进程直读均没有数据。旧 v2 仅用于隔离对照。


## 附录 B　环境、版本与证据复核

- [准备记录与命令](evidence/commands/setup.txt) · [隔离与源码核验](evidence/host/07-isolation-and-source.log) · [测试前断网检查](evidence/host/09-before-tests.log) · [结束复查](evidence/host/13-final-net.log)
- [构建过程](evidence/host/08-build.log) · [构建与范围检查命令](evidence/commands/build.txt) · [回归与完整性核对命令](evidence/commands/regression.txt) · [执行状态](evidence/logs/status.tsv)
- [旧 Linux 报告](../PR1-Linux-20261229/README.md)提交为 `f715499ff297f220fbf7c0a8d87fdc240f61ca62`，第四轮 [macOS 报告](../PR1-第四轮-20261229/README.md)提交为 `6cd103e596d3a676d16094fd018c6d1b0ba4251a`。开工时两份报告的 70 和 34 份证据均通过校验。旧证据只用作对照。官方 BSV v1.2.3 对照提交为 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a`。
- [归档指纹](evidence/host/archives.sha256)在传入虚拟机后复核。结束时逐文件比对原归档，并再次校验六个程序。[原始文件均未改变](evidence/host/12-final-source.log)。每份虚拟机副本仅多出 CMake 自动创建的三个调试器辅助链接。没有运行禁止的生成或更新脚本。[仓库检查](evidence/host/repository-scope.txt)以提交前的分支顶端为基准，只有本报告目录为新增。
- [Linux 原始证据包](evidence/raw/linux-outputs.tar.gz)按[导出清单](evidence/raw/guest.sha256)保存 123 个原始文件，包括各次构建的 `compile_commands.json.gz`、`ninja-commands.txt.gz`、原始输出和空的标准错误文件。[Mac 端逐项检查](evidence/host/14-export-check.txt)已通过。网页阅读版的主机日志隐藏了 Mac 工作目录前缀，清理了行尾空白和终端控制字符。没有提交节点目录、浏览器配置、临时密钥或钱包备份。

核验命令从本报告目录运行。

```bash
shasum -a 256 -c SHA256SUMS
checkdir="$(mktemp -d)"
tar -xzf evidence/raw/linux-outputs.tar.gz -C "$checkdir"
(cd "$checkdir" && shasum -a 256 -c -) < evidence/raw/guest.sha256
```

**私链未验收，禁止合并。**
