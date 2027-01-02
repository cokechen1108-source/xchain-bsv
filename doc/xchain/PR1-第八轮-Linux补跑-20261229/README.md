# xChain PR #1 · 第八轮后 Linux 五项补跑

**私链未验收，禁止合并。**　2026 年 12 月 30 日（北京时间，目录沿用任务日期 20261229） · [草稿 PR #1](https://github.com/cokechen1108-source/xchain-bsv/pull/1)

**Linux 补跑 5 条，全部通过，逐项判定与第七轮、第八轮 Mac 留档一致。** 上次缺少的三网身份、异网握手、旧目录保护、两版签名判断和新版七网参数都已补齐。封闭网仍缺真实创世证明，无法据此判断现场能否启动。

本次仅补跑[上次 Linux 记录](https://github.com/cokechen1108-source/xchain-bsv/blob/133622b8a817135d475059b0c5ada4e029de8453/doc/xchain/PR1-第七轮-Linux-20261229/README.md)中退出码为 1 的五条命令。其余 71 条未重跑。已按第八轮报告附录 B 指定的提交分别构建八套程序。**资金、密钥、签名、脚本、防堵、创世身份和 Linux 编译办法均需独立专家审查。**

## 1　五条命令的结果

每行可打开本轮标准输出和标准错误。另附[完整命令](evidence/commands.tsv)、[退出码](evidence/status.tsv)、[起止时间](evidence/timing.tsv)、[对比表](evidence/comparison.tsv)和[逐项核对数据](evidence/analysis.json)。

| 序号 | 命令 | 退出码 | Linux 结果 | 第七轮 Mac | 第八轮 Mac |
| --- | --- | --- | --- | --- | --- |
| 1 | [round7.identity](evidence/identity.json) · [标准错误](evidence/identity.json.stderr) | 0 | 三网参数吻合，6 个新识别码无冲突 | 一致 | 一致 |
| 2 | [round7.peers · 快测](evidence/peers7/target-0.jsonl) · [标准错误](evidence/peers7/target-0.jsonl.stderr) | 0 | 拒绝并封禁 13/13，快测旧目录和模拟封闭目录均未改写 | 一致 | 一致 |
| 3 | [round7.peers · 压测](evidence/peers7/target-1.jsonl) · [标准错误](evidence/peers7/target-1.jsonl.stderr) | 0 | 拒绝并封禁 13/13，压测旧目录未改写 | 一致 | 一致 |
| 4 | [round7.regress eras before](evidence/chronicle/before.json) · [标准错误](evidence/chronicle/before.json.stderr) | 0 | 第五轮三网从第 15,000 块启用，核对 64 组 | 一致 | 一致 |
| 5 | [round7.regress eras after](evidence/chronicle/after.json) · [标准错误](evidence/chronicle/after.json.stderr) | 0 | 第七轮三网从第 1 块启用，成熟期 500 块，核对 64 组 | 一致 | 一致 |

**执行失败 0 条，判定不一致 0 条。** 旧目录和缺少创世证明的节点按预期拒绝启动，子进程的退出码 1 是这里要验证的结果。五条外层命令均正常完成，未做修复。

**单独列出的差异。** 两组各 8 个程序指纹、26 份报文指纹和 3 份目录快照指纹与 Mac 不同，详见[跨平台指纹对照](evidence/platform-digests.tsv)。程序各自按本平台构建记录核验。握手核对来源、目标、长度、拒绝和封禁结果。目录快照含权限和修改时间，分别比较同一次测试前后是否变化。临时路径随运行变化，见完整命令。

## 2　上次缺少的数据

| 核验内容 | 结论 | 证据和范围 |
| --- | --- | --- |
| 三条网络的正式库参数 | 已补齐 | 逐网读回名称、默认目录、端口、通信和磁盘识别码及创世头。6 个新码互异，也未命中 12 组历史网络的识别码。封闭网仅核对模板。 |
| 异网真实握手报文 | 已补齐 | 快测和压测各 13 份。每次都从未封禁变为封禁，连接断开，留下的对端数均为 0。两组同网对照均连接成功，双方各看到 1 个对端。 |
| 第六轮的快测和压测旧目录 | 已补齐 | 由本轮重建的第六轮节点分别生成，停机后交给新版。两次都被拒，两份目录各 34 项，各自的前后指纹相同。 |
| 模拟旧封闭目录 | 已补齐 | 快测组内模拟 2 项旧内容，新版拒绝使用，前后指纹相同。另有 5 次未提供创世证明的启动均被拒，空目录保持为空。 |
| 两版各 64 组抗量子判断 | 已补齐 | 两版逐行完全相同。每版分别有 16 组通过、24 组因签名被拒、24 组因编码被拒。[逐行核对](evidence/pq-rows.tsv) |
| 三网启用高度与新版七网成熟期 | 已补齐 | 第五轮三网均为第 15,000 块，第七轮均为第 1 块。新版的三条私链成熟期均为 500 块，main、test、regtest、stn 各为 100 块。 |
| 第五轮单独的七网成熟期读数 | 没有数据 | 历史脚本的成熟期列表为空，两轮 Mac 也为空。仅新版返回七网成熟期，未用新版值推算旧版。 |

### 三网读回值

| 网络名 | 默认目录 | 点对点 / RPC 端口 | 通信 / 磁盘识别码 | 创世指纹 |
| --- | --- | --- | --- | --- |
| xchain-pq-v4 | xchain-pq-v4 | 39663 / 39662 | 2d99c4ad / 37fc152b | 只有未求解模板头 |
| xchain-pq-fast-v4 | xchain-pq-fast-v4 | 39673 / 39672 | 87b28d6c / 03906aac | `071a2aca7be97cc7ac37533d3640a72d4acd9362d34a45cf5ce9a362d04b0908` |
| xchain-pq-load-v4 | xchain-pq-load-v4 | 39683 / 39682 | f2f93b1d / 1d235cde | `069d1ee389cd4a120b49c675a45eec7d5f6bd250aa3ebc01392cca8cf11441bd` |

### 如何复核上次的两类报错

- 上次临时核对程序找不到库里的函数。本轮从[身份核对](evidence/links/identity.json.commands.jsonl)、[第五轮](evidence/links/before.json.commands.jsonl)、[第七轮](evidence/links/after.json.commands.jsonl)三次实际链接命令中看到，每次 10 个静态库都放在同一组内，链接器可反复查找所需函数。三次都成功读回结果。
- 上次握手脚本在第一个旧程序的指纹检查处停止。本轮两组都按[本机七个旧程序清单](evidence/build-manifest.json)检查，并在标准错误中记录了相同的[清单指纹](evidence/manifest.sha256)。两组均核对了全部 8 个程序，随后实际执行握手和目录检查。

## 3　仍然没有数据

- 封闭网真实创世证明、成功启动、首次使用真实证明时对未来创世时间的处理，以及封闭网同网和跨网真实握手。模拟旧目录无法证明真实旧封闭网数据可以使用。
- 两台物理机的同步、传播、对时与运行时漂移，S21 Pro 兼容性和现场吞吐。
- 连续 24 小时自然出块、孤块率、真实奖励等满 500 块后的花费。
- 独立专家审查、签字和人工审计。现场联调仍暂停，未接矿机，未部署，未对外开放节点。

本次未测试付款地址兼容性。沿用已定的 B 方案，现场封存第 3 版测试钱包，只认新钱包现场导出的地址。本轮没有执行现场封存。1 块的目标间隔为 120 秒，1 测试币等于 100,000,000 最小单位。

## 4　环境清理

**本轮环境已删除。** 打开报告并核验导出证据后，删除了本次虚拟机、虚拟盘、独立管理目录及下载的 Ubuntu 镜像。Lima 已保留，未操作其他实例。[清理前校验](evidence/host/pre-clean-check.txt) · [删除命令](evidence/commands/cleanup.sh.txt) · [删除与复查记录](evidence/host/cleanup.txt)

## 附录 A　程序来自哪些提交

分支 `dev/minimal-pq-bsv` 的[实际检出提交](evidence/host/head.txt)为 `7d89635b1707eccb0d2deb3e456a158988813c11`。测试脚本来自该提交。上次 Linux 报告 `133622b` 之后的[修复提交](https://github.com/cokechen1108-source/xchain-bsv/commit/ecfbe2b2773bfbbdd1512d3e5e40ba9dfc0719e7)为 `ecfbe2b2773bfbbdd1512d3e5e40ba9dfc0719e7`，修改了三个测试入口、历史调用适配及配套辅助文件和说明。[六个文件的差异统计](evidence/host/01-scope.txt)可查。此后至检出点只增加了第八轮 Mac 报告。没有节点源码或构建文件差异。[检出与差异清单](evidence/host/01-repo.txt) · [范围复查](evidence/host/01-source.txt)

**本次按[第八轮报告附录 B](https://github.com/cokechen1108-source/xchain-bsv/blob/7d89635b1707eccb0d2deb3e456a158988813c11/doc/xchain/PR1-第八轮-20261229/README.md)的来源要求执行。** 与补跑任务书通用步骤有两处需要区分。

1. 主节点和库从第七轮 `f21204d` 构建。其节点源码与第七轮代码 `6249d3a`、本次顶端相同。新测试入口在单独的顶端工作树中运行。
2. 第五轮库与程序从代码提交 `ad31ba2` 单独重建。上次使用的 `b7127c0` 是报告提交，虽然源码相同，新测试要求记录实际构建来源。没有改写旧记录或复用旧产物。第四轮与第五轮也分开构建。

| 版本 | 实际构建提交 | bitcoind SHA-256 | bitcoin-cli SHA-256 |
| --- | --- | --- | --- |
| [主节点](evidence/build/r7/programs.sha256) | `f21204d9ad874a394ab69a3426192ab6ace32ad6` | `968c1fc37b8ac337c34b25a8c59791c1c069ecbadd0ddaa7cd0164caa283d71c` | `208d693179fe8655e2f84148fb95ffa6f7bcf3c9df347df2c6592dd210f94593` |
| [M1](evidence/build/m1/programs.sha256) | `91d69a8eded55805dd82f173aeeb2d5f4bc71b68` | `998e362ba550c56bb092dd9085943f62ad68404026609c5e4a260498342ec3df` | `8ccf14dee0cb004695f0c7c7d443967a770a4db28aba90e0500af3918f753824` |
| [M2](evidence/build/m2/programs.sha256) | `9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043` | `99c6289910dacd52fb4c3e0be59e0939b5809eacad34e36188bc0adb098f70d8` | `b662f09adffafafd4fb1e829730ba7eb5832b8861005de01b01f1901f301e3dc` |
| [v2](evidence/build/v2/programs.sha256) | `9301b8b2d6f5252bb212c96d5463fe62bf59b1fa` | `0425f628bb38ca21197d8375e155829d7bbf630d1c1d4bd37550516a2231fac7` | `8f721c0871c0e1b812aff6504c4bd747140f37ed9fcb3923cd087f2679c40173` |
| [第三轮](evidence/build/third/programs.sha256) | `e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31` | `9897eb0bfe7e9dbb6349992b02b3ee44c9abf944bfbc57d9edb3d5895e7ca3c7` | `c5c898385f15d3de079b0be417dd491cbbd485c25de9414f10ab8972b9fff5d5` |
| [第四轮](evidence/build/fourth/programs.sha256) | `91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f` | `d5098b1ccb65aa6f3a6fa4a64c1b89104888eb4bb975c19c60ec72aa203108f9` | `24568cf001528377c8c1907ded610b48dff7c0ef67702a816431b79ec8301d43` |
| [第五轮](evidence/build/fifth/programs.sha256) | `ad31ba262ad5fb703cbe565367b77b1c152d2b50` | `1574573053d5e41721214dc28325df3fe1b309020c22d4cde5ae12cb694ba65e` | `eda89daffe5860e4e5ea0d23331f1e3028f88335a14cce5b922a0ea5fd03c20a` |
| [第六轮](evidence/build/sixth/programs.sha256) | `21a9d37ce53ff3860c332a8b961c8dbb8f19582c` | `9e04fbf2e8d6f0bbd50968a0e6c0cf97107b40f29b0a01bea1326e944ace610c` | `9c657b7dcac58151ad84bfd23ac370c9123733d801238aee6879221169709c24` |

[构建详细记录](evidence/build.json)汇总编译器、全部配置、地址警告例外范围、加固和两个程序的指纹。源码及构建目录另见每个版本的 `paths.txt`。程序字节和临时目录随平台及构建变化，比较时分别验证各自的指纹和业务判断。

## 附录 B　本地环境、复核与交付范围

[本机检查原文](evidence/host/00-mac.txt)记录 Apple M3 Ultra，32 核、512 GiB 内存，macOS 26.3.1 (a)，约 5.95 TB 可用空间。Lima 2.2.0 初查没有实例。[本轮独立实例](evidence/host/03-vm.log)为 `xchain-r8-linux-rerun-20261229`，分配 16 核、48 GiB 内存、54 GiB 虚拟盘。[配置](evidence/host/ubuntu.yaml)禁用 Mac 目录挂载、代理和服务端口转发。

准备阶段下载指定仓库、Ubuntu 镜像和构建所需依赖，核对镜像、OpenSSL 和 Git 历史包。安装依赖后，虚拟机防火墙只放行回环及本机管理连接所需流量。编译与测试进程在只有回环网卡、无外网路由的网络空间执行。仅用新临时目录和合成测试材料。未连接公网节点或 `67.21.76.232`，没有使用真实密钥或资金。仓库同步和报告推送在 Mac 端完成。[隔离、完整历史导入和版本检出](evidence/host/07-isolation-and-source.log) · [测试前网络检查](evidence/host/09-before-tests.log) · [测试后网络检查](evidence/host/13-final-net.log)

[虚拟机环境](evidence/build/environment.txt)为 Ubuntu 24.04.5 LTS，aarch64，内核 6.8.0-155-generic，GCC/G++ 13.3.0，CMake 3.31.10，Ninja 1.11.1，OpenSSL 3.6.5，Python 3.12.3，GNU ld 2.42，Git 2.43.0。八版各核验 440 条编译命令，每版保留 4 条警告，其中 1 条涉及 ARM64 的 getauxval 地址判断。[主节点编译日志](evidence/build/r7/build.log)保留了警告原文。16 个可执行文件均检出位置无关执行、栈保护和三级加固。

- [准备与断网](evidence/commands/prepare.txt)、[编译检查](evidence/commands/build.txt)、[五条命令及清单生成](evidence/commands/five.sh.txt)、[核验与导出](evidence/commands/verify.txt)均有记录。[脚本提交](evidence/scripts-commit.txt)与[脚本指纹](evidence/test-sources.sha256)可复核。
- Linux 编译沿用 GCC。Release 的 C 和 C++ 参数仅在 `-O2 -g0` 后追加 `-Wno-error=address`，保留整类地址判断警告，避免它被当作错误。未关闭 ARM64 CRC32C、全局警告或加固，未换用 Clang。该编译办法**需独立专家审查**。
- 历史程序清单取自构建完成即保存的[独立记录](evidence/build-records.sha256)。记录在测试前设为只读，分别在[测试前](evidence/host/08b-pretest-programs.log)和[测试后](evidence/host/12-final-source.log)核验提交、跟踪文件及两个程序的 SHA-256。清单未使用 Mac 可执行文件指纹，也未对传入的待验程序现场取值充当预期值。
- 对照来源为[第七轮 Mac](evidence/host/check-第七轮.txt)、[第八轮 Mac](evidence/host/check-第八轮.txt)及[上次 Linux 报告](evidence/host/check-第七轮-Linux.txt)。分别通过 74、93 和 225 份历史证据校验。第八轮握手同时对照默认模式和新清单模式。完整原始判断、输出和本平台指纹均保留。
- [最终提交范围](evidence/host/final-stat.txt)列出相对检出点的全部新增文件，另附[清理前的范围检查](evidence/host/repository-scope.txt)。未改源码、构建文件、测试脚本、手册或旧报告。只新增 `doc/xchain/PR1-第八轮-Linux补跑-20261229/`。

原始 Linux 输出见[压缩包](evidence/raw/linux-outputs.tar.gz)及[虚拟机校验清单](evidence/raw/guest.sha256)。[导出检查](evidence/host/14-export-check.txt)逐个核验。网页阅读版对辅助日志清理了行尾空白和终端控制字符，用 `<RUN>` 替代 Mac 工作目录。五条命令的标准输出和标准错误按原字节保留，空文件表示未输出内容。未包含节点二进制、钱包、临时密钥或完整仓库。

解压后进入报告目录，执行以下命令即可复核。

```bash
shasum -a 256 -c SHA256SUMS
checkdir="$(mktemp -d)"
tar -xzf evidence/raw/linux-outputs.tar.gz -C "$checkdir"
(cd "$checkdir" && shasum -a 256 -c -) < evidence/raw/guest.sha256
```

**私链未验收，禁止合并。**
