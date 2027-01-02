# Linux 隔离虚拟机 · 17 组回归交接

**私链未验收，禁止合并。** 新入口只在独立 Linux aarch64 客体运行。沿用[原入口](regress.py)的组名、子命令、预期项目、错误判定和磁盘门槛。对照程序和当前程序均用本机 Linux 版，按已复核的清单校验。保留 macOS 原入口、指纹和历史记录。资金、钥匙、签名、脚本、防拥堵上限、创世身份和构建办法均需独立专家审查。

## 1. 先备齐离线材料

- 新建非 root 测试账号的独立工作区和空白测试目录。客体只保留本机回环，不接公网、团队网、真实设备或业务目录。只用测试币和临时身份。不得访问原 72 小时组的进程、数据、调度和挂载目录。若宿主的磁盘、内存或时间保障不足，先停本次重任务。
- 先在工作区外核对离线包、当前源码和本轮新增文件的独立指纹。只在 `dev/minimal-pq-bsv` 检出 `d1825222c06909172d397c8c1db3b56172d8995f`。准备包含该分支历史的完整离线 Git 对象。历史测试还读取 `fbb1a41`、`6a306ad`、`b7349a8`。不切换分支，不执行 `gen.py`、`gen_l2.py` 或 `update_index.py`，不拉取、不推送、不部署。
- 以干净工作区做现版构建，再加入经核验的本轮新增测试文件。按[Linux 正式构建](../round5/BUILD-LINUX.md)在外部 `BUILD` 用 Ninja 构建并保留编译目录、日志和依赖。`DAEMON` 指向核验过的安装件，应与 `$BUILD/src/bitcoind` 一致。探针还用对象、静态库、生成头文件和 Ninja 规则。仅有安装件时 `node` 组缺数据。编译时按可用资源降低并行数，保留 ARM64 CRC32C、加固、告警、Release 和文档规定的 GCC 13 例外。
- 第一轮对照版本取自[构建记录](../../doc/xchain/PR1-第一轮审查修复-20261230/evidence/limit/build.json)的 `baseline`。独立导出以下历史对象，只在新目录编译对照程序。用相同 Linux 工具链、依赖和正式构建参数，`-S` 指向 `$OLD_SRC`，`-B` 指向全新 `$OLD_BUILD`。对照源码没有 `.git`，不在导出目录执行 Git 操作，以原仓库的对象号、导出指纹和编译日志确认来源。保持当前 `BUILD` 和 `DAEMON` 不变。

```bash
set -euo pipefail
umask 077
export GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1 GIT_NO_REPLACE_OBJECTS=1
test "$(git symbolic-ref --short HEAD)" = dev/minimal-pq-bsv
test "$(git rev-parse HEAD)" = d1825222c06909172d397c8c1db3b56172d8995f
OLD=75ed493a89b57b1266d96af2cadf7027b590e618
git cat-file -e "$OLD^{commit}"
mkdir -m 700 "$OLD_SRC" "$OLD_BUILD"
git archive "$OLD" | tar -x -C "$OLD_SRC"
cmake -S "$OLD_SRC" -B "$OLD_BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$XCHAIN_DEPS" -DOPENSSL_ROOT_DIR="$XCHAIN_DEPS" \
  -DCMAKE_C_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -g0 -Wno-error=address" \
  -DBUILD_BITCOIN_WALLET=OFF -DBUILD_BITCOIN_ZMQ=OFF -DBUILD_BITCOIN_UPNP=OFF \
  -DBUILD_BITCOIN_BENCH=OFF -DENABLE_TCMALLOC=OFF -DUSE_HARDENING=ON -Denable_debug=OFF \
  > "$OLD_BUILD/configure.log" 2>&1
cmake --build "$OLD_BUILD" --target bitcoind --parallel 2 > "$OLD_BUILD/build.log" 2>&1
ninja -C "$OLD_BUILD" -t commands bitcoind > "$OLD_BUILD/commands.log"
export BEFORE="$OLD_BUILD/src/bitcoind"
cmp "$DAEMON" "$BUILD/src/bitcoind"
sha256sum "$DAEMON" "$BEFORE"
```

两次构建使用不同目录。核对 `CC=gcc-13`、`CXX=g++-13`、`c++`、`pkg-config`、OpenSSL 头文件与实际链接库。`XCHAIN_DEPS` 指向配套 OpenSSL 3.5+ 前缀，含 `lib/libcrypto.so.3` 和支持 ML-DSA-44 的安装件。检查 `PKG_CONFIG_PATH`、`CPATH` 及必要的库路径。无完整对照包时明确取消设置 `BEFORE`，只保留其余可运行项，不以现版代替。

构建后允许根目录、`src`、`src/test` 下由 CMake 原样生成且精确指向 `contrib/gdb/.gdbinit` 的三个链接。`configure_file` 生成头文件位于外部构建树。禁止把改动过的源文件或伪造的链接当作构建产物。新建的测试覆盖文件和构建指纹在进入回归前固定。

## 2. 依赖与指纹

先核对运行环境和可信安装来源，使用干净的专用目录。以下路径均为绝对路径，保持与构建时一致。

| 环境变量 | 所需材料 |
| --- | --- |
| `NODE_MODULES` | 独立的 Linux ARM64 模块目录。Node 22，esbuild 0.28.2，@noble/post-quantum 0.8.1，@noble/hashes 2.5.1。不复用 Mac 原生模块。 |
| `CHROME`、`WALL_PYTHON` | 已核验且支持加载测试扩展的 Linux ARM64 Chromium 可执行文件及安装 Playwright 的解释器。仅使用临时浏览器资料。缺可用浏览器则如实标缺。 |
| `CHANNEL_PYTHON` | 已有 cryptography 的 Python。现场通道测试只使用 `/usr/sbin/sshd -T` 检查配置，不启动 SSH 服务，不增账号、改系统配置或开放端口。 |
| `APP` | 指向离线包的 `original/`，只含 `REPRODUCE.md`、`review_v4.py`、`wallet_window.mjs`，逐件核对[原先登记的 SHA-256](../../doc/xchain/PR1-第七轮全链路-20261231/evidence/orders/application.json)。原包缺失时给出不存在的独立路径，不用改写版本代替。 |
| `RUN`、`LAB`、`PINFILE` | `RUN` 为独立运行根目录，`LAB` 为本人 0700 全新空目录，`PINFILE` 为首次创建的清单路径，在源码、构建目录及 `LAB` 之外。 |

**先由构建方生成材料清单。** 只记录当前状态，不启动节点。先确认没有其他测试占用 39566 至 39568。Python 需 3.9+，运行入口和 PATH 中的 `python3` 应指向同一解释器。两个可选解释器未设置时使用该解释器。

```bash
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336 PYTHONOPTIMIZE WALL_FOCUS PYTHONPATH
unset LD_PRELOAD NODE_OPTIONS ESBUILD_BINARY_PATH
export PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX="$RUN/unused-python-cache"
test ! -e "$PYTHONPYCACHEPREFIX"
export DAEMON BUILD XCHAIN_DEPS
export PINFILE="$RUN/linux-fixed-inputs.json"
python3 -B -m xchain.review8.linux_regress --inventory "$PINFILE" --app "$APP"
```

设置了可选材料时，记得用 `export` 传入，未提供的可选项保持未设置。缓存前缀使用从未创建的路径，配合 `-B` 隔离已有字节码。清单记录本轮源码、历史材料、工具、关键依赖、构建输入和新旧程序。`null` 表示缺少对应输入。禁止为拿到绿色结果替换指纹、覆盖清单或伪造材料。

**再由独立复核方固定验收指纹。** 对照原始来源核验交接包、导出版本、新旧二进制、编译日志、工具和依赖，确认两份程序不同且来源正确。复核方用 `sha256sum "$PINFILE"` 核对生成的材料清单，把确认过的 64 位小写摘要与构建记录单独保管，经过独立渠道交给验收方。不得在验收命令临时对手边文件算摘要后自动接受。缺独立复核时停在清单阶段。程序能检出改动，无法证明人的复核、全部动态链接环境或真实硬件隔离。

## 3. 串行验收

检查客体和宿主可用磁盘、可用内存及虚拟磁盘可增长空间。每次按剩余各组叠加峰值加至少 20 GiB 系统余量判断，保留已跑组的数据。同一时段不并跑大块。低于 30 GiB 先告警。原大块入口另按组校验，`spill` 启动时严格高于 27.2 GiB，`route` 高于 21.6 GiB，其他大块组高于 22 GiB。上述数字均为单组边界。必须先满足整轮预算。`spill` 预期 507,522,840 字节，`route` 预期 241,662,084 字节。接近或达到 1G 的额外用例另测。不要把手工直投当作常规打包。

```bash
test ! -e "$LAB"
mkdir -m 700 "$LAB"
df -k "$LAB"
free -b
read -r -p '请输入独立留存的清单 SHA-256 ' INDEPENDENT_DIGEST
rc=0
python3 -B -m xchain.review8.linux_regress \
  --manifest "$PINFILE" --pin "$INDEPENDENT_DIGEST" --scratch "$LAB" --app "$APP" || rc=$?
printf 'Linux 回归退出码 %s\n' "$rc"
```

默认一次执行原定 17 组。`--groups spill` 等仅作有独立目的的补跑，使用全新目录。缺输入的组标缺，其余继续。局部依赖如 `sshd` 缺失时，仍运行同组的其他可用命令。发现材料异常或更换，停止使用受影响结果，保留现场核对。任何一项看不到完整凭据，写「没有数据」。

- 回读 `$LAB/r8-linux-*/summary.json`、`categories.json` 和退出码。各原始日志只在本机受控目录。结果缺失、指纹异常、失败或命令中断，均不当作通过。只停本次创建的进程，不清理原件、节点数据、历史证据和失败记录。
- 退出 0 要求所有 17 组及规定项目均通过。退出 3 表示不完整，含定向、缺项或已知差异。退出 1 表示失败，优先于不完整。参数错误退出 2。不得累加分次测试为整套通过。原命令第 1、7、9 项仅在原判定精确命中时记为已知差异。它们仍使整套不完整。
- 报告保留版本、覆盖文件指纹、清单指纹、主客体资源、各组及差异明细、大块实际字节与各段耗时、故障与重跑记录、进程收尾。脱敏后仅在获准范围交接。严禁传出凭据、密钥、完整交易、原始节点目录和浏览器资料。Linux 真机结果、封闭网创世与跨机、真矿机及原 72 小时组须各自独立验收。

运行 `python3 -B -m unittest -v xchain.review8.test_linux_regress` 仅检查入口自身判定和材料保护逻辑。该离线单测不会启动节点。
