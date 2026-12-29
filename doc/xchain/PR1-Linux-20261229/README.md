# xChain PR #1 · Linux 正式构建与回归

**私链未验收，禁止合并。**　2026 年 12 月 29 日（北京时间） · [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1) · [第四轮 macOS 对照](../PR1-第四轮-20261229/README.md)

**Linux 节点正式构建失败，无法确认与 macOS 全部一致。** 第四轮及两个旧版都卡在同一处编译错误。三个版本的命令行工具均能单独生成，不能用它们替代节点。没有改源码、测试脚本、构建文件或旧报告，也没有关闭出错的检查。

按 12 项主检查计，**3 项在规定范围内一致，4 项只完成部分核对，1 项构建不一致，4 项没有数据**。另列的奖励等检查和节点未来时间拒绝也没有数据。共识、资金、密钥、签名、脚本、防堵上限和创世身份相关结论均**需独立专家审查**。

## 1　逐项对照

“部分一致”只覆盖已实际运行的部分。没有生成节点的项目不能算通过。[可下载对比表](evidence/comparison.tsv) · [逐项核对结果](evidence/independent-comparison.json) · [原始运行状态](evidence/logs/status.tsv)

| 序号 | 检查项 | 第四轮 macOS | Linux 实测 | 是否一致 |
| --- | --- | --- | --- | --- |
| 1 | 起步难度 | 0x1a0290ef，234 TH/s 下期望 120.000317 秒 | 没有数据。节点未生成，无法执行难度探针 | 无法判断 |
| 2 | 调难 | 前 147 块固定，第 148 块起滚动 144 块，4 档各 1,200 块共 4,800 次吻合 | 没有数据。未生成 Linux 时间序列 | 无法判断 |
| 3 | 正式构建和调试开关 | 正式构建成功，优化与加固开启，两项运行自检关闭 | 节点编译失败。命令行工具成功。两项自检只有源码值，运行值没有数据 | 不一致 |
| 4 | 验签上限 | 单笔 128 通过、129 拒绝。封闭网和快测网 1,024，压测网 8,336。1,025 和 8,337 被拒，封闭网或带局域网参数不能启用压测 | 没有数据。未跑节点、满额块或超限拒绝 | 无法判断 |
| 5 | 断线取回 | 五种操作各取回一次，原文和交易号一致。25 次篡改无弹窗、无提交 | 模拟后台五种取回通过，离线取回 3 例通过、19 例拒绝。真实双节点浏览器与 25 次篡改没有数据 | 部分一致 |
| 6 | 签字日志 | 两条路径各签 5,001 笔，恢复后逐笔验签并拒绝重签 | 两条路径均签 5,001 笔，各验签并拦截重签 5,001 笔，广播均为 0 | 一致 |
| 7 | 信用索引 | 27 项通过，含大计数、拒绝非最短编码和保留双方共同签字付款索引 | 同名 27 项全部通过 | 一致 |
| 8 | 局域网地址拦截 | 拒绝网段首地址、广播地址和保留目标，显示中文提示 | 现场脚本地址测试通过。节点参数及中文提示没有数据 | 部分一致 |
| 9 | 网络隔离 | v2 两网及压测网向快测网的连接断开，同网新节点同步 | 没有数据。新旧节点均未生成 | 无法判断 |
| 10 | 创世时间 | 高度 0 时 −1 秒拒绝，0、300、86,399 秒通过，86,400、86,401 秒拒绝。86,401 秒高度 1 和 172,800 秒高度 720 通过 | 8 组模拟时钟的时间、高度和判定逐条相同 | 一致（模拟） |
| 11 | 唯一创世身份 | 缺失、格式错误或不符时不写目录。不同身份、缺指纹和旧 v3 断开，同身份可连 | 模拟现场核对通过。节点启动、目录、日志与握手没有数据 | 部分一致 |
| 12 | 旧备份拒绝 | 扩展和现场钱包拒绝只有种子的旧备份。新钱包可签，完整恢复后拒绝重签 | 命令行钱包、模拟后台、旧版完整备份和浏览器大文件恢复通过。真实扩展旧版导入与节点联调没有数据 | 部分一致 |
| 附 | 奖励、费用等 | 总量差额 0，按字节计费，区块预算、签署授权和软件出块重组通过 | 没有数据。缺少节点及完整链接库 | 无法判断 |
| P2 | 节点拒绝未来创世时间 | 没有数据 | 没有数据。缺少 Linux 节点与有效封闭网证明 | 无法判断 |

## 2　失败点和仍然缺少的证据

三个版本都通过了构建配置。编译内置的校验库时，编译器判断一个系统函数的地址不可能为空。库把这条警告当作错误，构建随即停止。按现场手册改为只编译节点、并行数降到 2 后，三个版本仍在同一位置失败。**原因判断限于这套 Ubuntu、ARM64 和编译器组合。** 未测试其他 Linux 架构或编译器。详见[第四轮日志](evidence/build/v4-build.log)和[三版单独复验](evidence/host/18-node-only.log)。

- **没有运行节点。** 起步难度、滚动调难、两项运行自检、交易与区块验签上限、节点地址拦截、旧新版握手、双节点同步、奖励、费率、区块预算、签署授权和出块重组都缺少 Linux 节点数据。没有跑满额块，也没有重算或外推性能。
- **真实浏览器只完成了独立的签字容量和恢复测试。** 需要节点的五配置钱包联调与双节点交易流程没有运行。五类取回的模拟结果不能证明真实网页在 25 次篡改时均无弹窗、无提交。
- **P2 的节点启动记录仍没有数据。** 当前没有节点程序，也没有经过真实求解和核对的封闭网创世证明。快测网不走这条未来时间检查。只在进程里改变时间也无法满足前置条件。未改系统时间，未伪造证明。首次使用真实证明时仍需独立记录节点表现。
- **现场项目均没有数据。** 包括真实创世证明、指纹、封闭网正向启动与首块，两台物理机的同步、传播延迟和资源消耗，S21 Pro 真机兼容性与份额，连续 24 小时自然出块及平均间隔，孤块数与孤块率，真机奖励满 100 块后的签字花费与确认，以及独立专家签字。

## 3　已跑完的部分

五组单元测试共 **57 项全部通过**。逐一比对测试名称，忽略两个 Python 版本显示类名和方法名的格式差别。第四轮原有 34 份材料也在 Linux 上通过只读核验，原有的 4,800 次调难结果仍归属 macOS。

| 本轮原始结果 | 检查内容 | 结果 |
|---|---|---|
| [创世服务](evidence/tests/genesis.txt) | 模拟请求、时间和拒绝条件 | 11 项通过 |
| [时间和身份](evidence/tests/time_identity.txt) | 8 组模拟时钟逐条核对，模拟两端身份文件 | 5 项通过 |
| [现场脚本](evidence/tests/pool.txt) | 地址范围、软件模拟、授权与记录 | 8 项通过 |
| [命令行钱包](evidence/tests/backup.txt) | 拒绝旧备份、正常签字和完整恢复后拒绝重签 | 6 项通过 |
| [信用索引](evidence/tests/compactsize.txt) | 索引、编码边界及共同签署付款记录 | 27 项通过 |

| 浏览器路径 | 签字 | 恢复后逐笔验签 | 拦截重签 | 广播 |
|---|---:|---:|---:|---:|
| [扩展签字，独立内存恢复](evidence/wallet/capacity.json) | 5,001 | 5,001 | 5,001 | 0 |
| [独立生成，扩展文件表单恢复](evidence/wallet/full-import.json) | 5,001 | 5,001 | 5,001 | 0 |

两份备份各 113,158,258 字节。只用新建的临时身份、合成输入和测试币。[第三轮完整备份](evidence/wallet/previous-v3.json)恢复后地址、签字结果相同，拒绝重复签字。[模拟扩展后台](evidence/wallet/worker.json)记录 95 次拒绝，覆盖旧版导入、解锁和恢复后重签。直付、付款凭证、履约、好评和指控均可在模拟中取回。

[离线取回](evidence/r8/recovery.json)和[合成文件传输](evidence/r8/transfer.json)均通过。六份独立结果与 macOS 的字段差异仅见于浏览器版本、耗时和随机文件指纹。两端使用各自随机生成的文件，各次传输前后的内容一致。没有分发测试密钥、备份、用户配置或节点数据。

## 4　本机和隔离范围

本机为 Apple M3 Ultra、32 核、512 GiB 内存，检查时可用磁盘约 5.95 TB。新建一台独立的 Ubuntu 24.04.5 虚拟机，分配 16 核、48 GiB 内存和 54 GiB 虚拟磁盘。未挂载 Mac 用户目录，未转发用户代理或应用端口。[Mac 原始清点](evidence/host/00-mac.txt) · [创建记录](evidence/host/04-creation.log) · [Linux 机器与工具版本](evidence/build/environment.txt)

仅在准备阶段联网取得指定仓库、虚拟机工具、系统镜像及依赖。之后虚拟机阻断外联，仅保留回环和与本机管理连接相关的应答。编译和测试另在只有回环网卡的环境内运行。两层访问外网都失败，测试前后均已记录。没有连接指定禁用地址 67.21.76.232，没有连接公网节点、接入矿机、部署或使用真实资金。Mac 上的仓库核对和报告交付与测试网络分开。[断网验证](evidence/host/08b-offline.log) · [结束复查](evidence/host/20-final-net.log)

**清理完成。** 在 Mac 校验导出材料并打开报告后，已删除本次新建的虚拟机、虚拟磁盘和下载的 Ubuntu 镜像。本次新装的 Lima 2.2.0 保留，未卸载。没有改动其他实例。[清理命令和复查结果](evidence/host/cleanup.txt)

## 附录 A　构建和差异

| 项目 | macOS 第四轮 | Linux 本轮 |
|---|---|---|
| 系统与编译器 | macOS 26.5 arm64，Apple Clang 21.0.0 | Ubuntu 24.04.5 aarch64，内核 6.8.0-155-generic，GCC 13.3.0 |
| 构建依赖 | CMake 3.31.10，Ninja 1.13.2 系列，OpenSSL 3.6.5 | CMake 3.31.10，Ninja 1.11.1，OpenSSL 3.6.5，Boost 1.83，libevent 2.1.12 |
| 回归依赖 | Python 3.9.6，Node v22.23.2，Playwright 1.60.0，Chrome 148.0.7778.96 | Python 3.12.3，Node v22.23.2，Playwright 1.60.0，Chromium 自报 148.0.7778.0 |
| 加固 | 编译命令含 `-D_FORTIFY_SOURCE=2`，节点确认 PIE | 命令没有显式指定该参数。按两个入口编译参数预处理均得到 `_FORTIFY_SOURCE=3`。仅命令行工具确认 PIE 与栈保护符号 |
| 调试 | 两项自检实际为关 | `enable_debug=OFF`。源码中两项均为假，运行值没有数据 |

[第四轮构建配置](evidence/build/v4-config.log) · [编译命令、预处理宏与 ELF 检查](evidence/build/v4-inspect.log) · [三版构建汇总](evidence/build.json) · [OpenSSL 与 ML-DSA-44 检测](evidence/host/09b-ssl.log)

编译命令含 `-O2 -g0 -UNDEBUG -fstack-protector-all -fwrapv`。链接计划含 PIE，节点没有成品可供验证。命令行工具通过 `readelf -h -d` 核查，显示 `DYN` 和 `NOW PIE`，符号表含 `__stack_chk_fail`。源码 [chainparams.cpp 第 1635–1641 行](../../../src/chainparams.cpp#L1635-L1641)中 `fDefaultConsistencyChecks` 与 `fTestBlockCandidateValidity` 均为假。

三个版本共同的错误原文见下。Linux 检出了 ARM64 指令与系统提供的函数声明。[校验库第 43 行](../../../src/leveldb/crc32c/src/crc32c_arm64_check.h#L43)判断函数地址是否为空，[库的构建配置](../../../src/leveldb/crc32c/CMakeLists.txt#L53-L56)启用了 `-Werror`。没有套用 macOS 的三项例外，也没有降低警告等级。

```text
crc32c_arm64_check.h:43:37: error: the address of ‘long unsigned int getauxval(long unsigned int)’ will never be NULL [-Werror=address]
cc1plus: all warnings being treated as errors
ninja: build stopped: subcommand failed.
```

| 版本与实际提交 | 节点程序 SHA-256 | 命令行程序 SHA-256 |
|---|---|---|
| [第四轮](evidence/build/v4-build.log) `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f` | 没有数据 | [`79a48d95abb417d52b4e87cab92c3145705db63d3aa8d44fb53c7504b29456a3`](evidence/build/v4-inspect.log) |
| [第三轮 v3](evidence/build/v3-build.log) `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` | 没有数据 | [`d88f3b2eae7c38dc5782cf84aa00a0ce69c0fcab8827b25ddf8dfc0e7f32791d`](evidence/build/v3-inspect.log) |
| [上一代 v2](evidence/build/v2-build.log) `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa` | 没有数据 | [`240d66ebf914f8085bea6a6700b4e062859182c64a47dbc7afe1bcb5c4426319`](evidence/build/v2-inspect.log) |

[第三轮报告](../PR1-20261229/README.md)记载以 `9301b8b` 起步。该提交定义了两种 v2 网络，标识 `c3b8da62` 和 `b6c2a375` 与隔离测试相符。旧版程序没有编出，无法验证其握手。P2 的条件见 [bitcoind.cpp](../../../src/bitcoind.cpp#L161-L180) 和 [chainparams.cpp](../../../src/chainparams.cpp#L1564-L1584)。

## 附录 B　命令与核验

[准备与断网命令](evidence/commands/preparation.txt) · [构建与检查命令](evidence/commands/build.txt) · [独立回归命令](evidence/commands/regression.txt) · [实际测试调用](evidence/logs/commands.txt) · [测试包构建记录](evidence/logs/packages.log)

在 `LIMA_HOME` 指向本次独立临时目录时，使用 `limactl start -y --name=xchain-linux-20261229 host/ubuntu.yaml`。使用 [Lima 配置](evidence/host/ubuntu.yaml) 和[官方镜像校验值](evidence/host/image.sha256)。原始归档由 `git archive` 生成，逐一核验提交号、文件内容和指纹。下列是构建主命令，分别在三个归档根目录执行。依赖在独立目录，`CPATH` 指向其头文件。

```bash
export XCHAIN_DEPS="$HOME/xc-deps" CPATH="$HOME/xc-deps/include"
export PATH="$XCHAIN_DEPS/bin:$HOME/py/bin:$HOME/node-v22.23.2-linux-arm64/bin:$PATH"
BUILD="$HOME/xc-linux-release-v4"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" \
  -DCMAKE_C_FLAGS_RELEASE="-O2 -g0" -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0" \
  -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF -DBUILD_BITCOIN_UPNP=OFF \
  -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF -DUSE_HARDENING=ON -Denable_debug=OFF
cmake --build "$BUILD" --target bitcoind --target bitcoin-cli --parallel 16
cmake --build "$BUILD" --target bitcoin-cli --parallel 16
cmake --build "$BUILD" --target bitcoind --parallel 2
```

首次设置防火墙时旧管理会话中断。重新建立本地会话并确认隔离仍有效。断网后 `sudo` 提示主机名无法解析，回环检查及命令仍可执行。初次清点依赖时找不到通用的 `libboost-dev` 包名，按实际安装的版本包名查询后成功，未改变依赖或编译参数。[初次清点](evidence/host/11-inventory-attempt.log) · [实际清点](evidence/build/environment.txt)

[分支核对](evidence/host/17-branch.txt)记录第四轮报告提交 `6cd103e596d3a676d16094fd018c6d1b0ba4251a`。官方 BSV v1.2.3 对照提交为 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a`。[输入归档及旧报告自检](evidence/host/10-sources.log)与[结束时逐文件比对](evidence/host/19-final-source.log)确认三份原始文件均未改变。CMake 在虚拟机副本各自新建 3 个调试器辅助链接，随环境清理。相对第四轮报告，只新增本报告目录。[仓库差异核对](evidence/host/repository-scope.txt)

[原始输出包](evidence/raw/linux-outputs.tar.gz)保留虚拟机导出的 33 份文件，包括空错误输出。[原包内文件校验值](evidence/raw/guest.sha256)已在 Mac 逐项核对。网页阅读用日志清理了行尾空白，主机镜像路径以 `<RUN>` 代替。测试结果文本和 JSON 逐字节保留。以下命令从本报告目录执行。

```bash
shasum -a 256 -c SHA256SUMS
checkdir="$(mktemp -d)"
tar -xzf evidence/raw/linux-outputs.tar.gz -C "$checkdir"
(cd "$checkdir" && shasum -a 256 -c -) < evidence/raw/guest.sha256
```

1 块目标为 120 秒，1 测试币为 100,000,000 最小单位。本次结果不支持合并、部署、接入真矿机或调整验签上限。**私链未验收，禁止合并。**
