# 第七轮第一段 · 现有新链测试钱包与查账

**私链未验收，禁止合并。资金、钥匙、签字、脚本、防拥堵上限和创世身份均需独立专家审查。** 本页是第一段专项附录，起点为开发分支 `6a306ad`。结束提交见第一段总报告。仅处理现有链仓库里的相关入口。

## 结论

| 项目 | 本机结果 | 本目录证据 |
|---|---|---|
| F-02 收款与找零 | 两种浏览器扩展、命令行签字流程和两种开发包都逐个拒绝 1 至 9，接受 10。未擅自加价或吞掉零钱。命令行的输入、落盘与资金来源用模拟替身，实际调用签字函数 | `controls.json`、`journal-repeat.json`、两份 `*-extension.json` |
| F-03 换机恢复 | 两种扩展在空白环境恢复带两笔签字的备份，只有序号、指纹少一位或填错均保留只读。输入独立回执里的完整 64 位指纹和序号并确认后才能继续。仍须自行核实回执为最新版本，备份和回执一起回退且没有外部记录时无法证明最新 | 两份 `*-extension.json`、`test_worker.json`、`interruption.json` |
| F-14 权限和查账 | 已取消覆盖本机全部端口的访问权限。只准两处本机应用发起请求，钱包查账只准访问一个本机端口的一个路径。服务每次启动生成新令牌，缺失、给错或沿用上次令牌均失败。拒绝请求时没有查询节点。只读能力不变 | `controls.json`、两份 `*-extension.json` |
| F-15 备份与解锁 | 导出后两种扩展都提醒立即转移到加密离线介质，确认可读后删除下载目录原件。没有改动系统保存位置，没有替用户删除文件。解锁时每组最多同时解密四条，仍逐条核对顺序与全部历史。替换、交换、截尾及错误口令均被拒绝 | `journal.json`、`journal-repeat.json`、两份 `*-extension.json`、`faults.json` |
| F-16 明文 | 两种扩展均有操作提示。只在专用隔离环境运行，启动前关闭崩溃转储，用完立即锁定并关闭浏览器。命令行也应立即退出。这是操作规定。临时明文仍无法保证可靠清零，系统是否已关闭转储没有数据 | 两份 `*-extension.json`、钱包首页 |
| F-20 费用影响 | 现有普通浏览器钱包默认每千字节 1,000 个最小单位，样本交易 3,885 字节收 3,885。命令行、开发包和订单明确传入费率，所查新链测试钱包路径未发现直接按节点出厂最低价计算的付款。显式高价和低价没有被改写 | `controls.json`、`interop.json`、两份 `*-extension.json`，下文列出演示例外 |
| F-21 签字版本 | 普通付款、退款、累计付款、放款、平分只签第 1 版，两种开发包拒绝第 2 版与额外版本参数。浏览器拒绝第 2 版付款请求，真实签字产物首四字节为第 1 版。原有历史只读接口未移除 | `controls.json`、`journal-repeat.json`、两份 `*-extension.json`、`interop.json` |
| F-28 网络与创世身份 | 两种扩展分别拦下 10 种不合法构建选择。封闭网用内存替身，错误网络、错误创世身份及跨网导入被拒。正确匹配可恢复，提前退款被拒，到期才通过。两种扩展另在独立本机快测节点验证，原退款于第 551 块确认，外部连接数为零。真实封闭网没有数据 | `network.json`、两份 `*-field.json`、两份 `*-fast.json` |

## 操作与剩余问题

- 查账服务重启后，到扩展自己的钱包页面设置本次令牌。只能交给本机受信的钱包扩展，不能输入业务网页。该设置不随备份导出。首次查账会核对令牌是否有效。
- 本地 R8 演示固定每千字节 137，低于新的普通打包门槛。其测试节点明确传入低价，并将已进入交易池的交易直接送进测试块。普通默认矿工可能不收。保留双方约定的演示价，在命令行启动时明确提醒。真实矿工是否打包没有数据。
- 两组各四次解锁对照使用 64 条加密签字记录。旧、新中位数分别为 89 与 87 毫秒、102 与 99.5 毫秒。样本小且包含导入口令的开销，不能据此推断大规模加速。更大历史的速度没有数据。
- 快测第一次在沙箱内启动浏览器中止，第二次等待首个确认窗口 12 秒超时，超时根因没有数据。保留两次失败记录，使用全新隔离环境检查，查看本机查账响应后同一回归通过，随后正常执行也通过。未重发原请求。
- 测试只使用临时测试钱包和本机测试币。没有部署，没有连接公网节点。未触及旧钱包仓库、旧链或分支。没有运行三个禁用生成脚本。第二段未开展。测试启动的浏览器、查账服务和节点均已退出。

## 技术附录

### 权限与运行变化

`xchain/m2/wallet/build.mjs`、`xchain/m4/wallet/build.mjs` 删除 `host_permissions`，限制 `externally_connectable` 到 127.0.0.1 的 39566、39567，在签字端再次核对请求来源。扩展的 `connect-src` 仅允许 `http://127.0.0.1:39568/source`。Chrome for Testing 148.0.7778.96 中另一个端口不能发起钱包请求，访问另一个端口或路径也被拒绝。

`xchain/pr1/wallet/guard.py` 用本机系统随机源逐次生成 32 字节令牌，校验 Host、Origin、扩展编号及唯一授权头，预检不查账。扩展使用 `chrome.storage.session` 和授权头，禁止重定向。令牌不经网址、日志、网页、回执或备份传递。新旧服务端和扩展要一起换。原本无令牌的客户端将被拒绝。

受信 Python 调用方使用 `with guard(rpc, extension) as token`，只在内存中交接。`xchain/m4/r8/session.py` 的 `start(..., pair=...)` 由启动者传入受信回调。命令行启动者须用 `os.pipe()` 创建专用匿名管道，以 `pass_fds` 继承写端，`--guard-pipe-fd` 只填描述符编号，读端在内存接收 64 个字符后关闭。拒绝控制台和普通文件。已测匿名管道与浏览器内配对，R8 人工启动器整套交互、Linux 匿名管道及真实用户浏览器没有数据。原有转发演练仅修改调用查账时的授权传递，转发程序本身未由此扩大权限。

费率核对位置在 `xchain/m2/wallet/wallet.html`、`xchain/round3/field/wallet.py`、`xchain/m2/sdk/sdk.py` 和 `sdk.mjs`，演示例外见 `xchain/m4/r8/session.py`、`xchain/m4/r8/src/app.js` 与 `xchain/m1/accept.py`。独立开发包互验包含 6 笔交易和每种实现 16 种错误输入。旧版签字归档的额外历史构建测试没有数据。

### 本机复现

从链仓库根执行。环境变量 `NODE_MODULES` 指向本轮隔离依赖目录，`XCHAIN_DEPS` 指向本机构建依赖，`CHROME` 指向测试浏览器，`DAEMON` 指向本轮本机构建，`LAB` 和 `TMPDIR` 为任务内新的独立临时目录。构建摘要见 `build-digests.json`。下方两个合成指纹只供内存替身的正反例，绝不用于实际启动封闭网。执行前按项目规定核验磁盘余量，快测使用新数据目录，逐项执行并等待退出。

```sh
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 NODE_PATH="$NODE_MODULES"
ESBUILD="$NODE_MODULES/esbuild/bin/esbuild"
python3 -B -m xchain.review7.browser.controls
python3 -B -m xchain.review3.wallet.network
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB/sdk"
for v in m2 m4; do
  node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v"
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v-field" --network xchain-pq-v4
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 2)" node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v-other" --network xchain-pq-v4
  VARIANT="$v" python3 -B -m xchain.review7.browser.extension
  VARIANT="$v" XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m xchain.review3.wallet.browser
  VARIANT="$v" python3 -B -m xchain.review3.wallet.browser
done
(cd xchain/pr1/wallet && git show 6a306ad:xchain/pr1/wallet/journal.mjs | "$ESBUILD" --bundle --format=esm --platform=node --outfile="$LAB/base.mjs")
for f in review7/browser/check review1/wallet/faults review2/buyer/interruption m4/wallet/test_worker; do
  "$ESBUILD" "xchain/$f.mjs" --bundle --format=esm --platform=node --outfile="$LAB/$(basename "$f").mjs"
done
node "$LAB/check.mjs" "$LAB/base.mjs"
node "$LAB/faults.mjs"
node "$LAB/interruption.mjs"
node "$LAB/test_worker.mjs" "$LAB/m4"
```
