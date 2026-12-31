# 钱包独立核账和签署恢复

**第七轮 v4。** 只用同版节点和全新目录。地址前缀区分三种用途，不能区分新旧链。付款前另行核对网络名、创世指纹和收款人。旧链备份、已签交易和数据目录原样留存，禁止导入新链或重新广播。

当前扩展默认使用本机快测 A 网 `xchain-pq-fast-v4`。封闭网需要[单独构建和核对创世身份](../../review3/wallet/README.md)。私链未验收，禁止合并。资金、密钥、签名、脚本与防堵设计均**需独立专家审查**。

## 能做什么

1. M2 和 M4 扩展共用 `signer.mjs`。每个交易请求只接受一个输入。钱包与两种 SDK 拒绝传统地址、原始脚本、双签摘要乱序和重复。M4 公开记录仍沿用 M3 的零金额数据输出和回到本人的找零。
2. 网页只提供待核对的请求。扩展在打开弹窗前和用户确认后各自查询固定的本机只读服务。服务用可信节点的 `gettxout(txid, vout, true)`，包括等待入块的花费。服务核对网络、创世块、链头和整数金额。扩展比对来源编号、序号、实际金额和完整锁定脚本，普通来源至少确认 1 次，挖矿奖励至少确认 500 次。查询失败、来源已占用、结果不一致都拒签。最终提交仍由节点校验，核账无法锁住查询后发生的并发花费。
3. `journal.mjs` 和 `storage.mjs` 只保留一份加密种子，每笔签署原文单独加密。新建即使用第 3 版完整备份。零笔时校验计数及加密种子摘要，首笔之后校验计数和末条摘要。密文绑定当前网络、创世块及记录顺序，恢复时校验记录与备份头。先写入扩展本地存储，成功后才返回签名。写入失败不返回新结果，也不自动清除旧记录。容量边界与复测见[第三轮钱包说明](../../round3/wallet/README.md)。
4. 传输中断后，在钱包页选「查看已签记录」和「核账并保存原文」。来源仍未花费时，取回原半签或原完整交易。请核对原文后交给第二位签署或手工提交同一份交易。已入池或入块时先查原交易，禁止自动重签。M4 的原网页还可请求取回直付、付款凭证、履约、好评或指控。每次都须在钱包重新确认，取回时不得改动费用、金额、收款方或正文。具体字段见 [M4 接口](../../m4/wallet/README.md)。M2 仍须从钱包页面手工取回。
5. 每次签字后立即更新备份，另存独立回执。共签订单按[锁款与退款流程](../../review1/wallet/README.md)处理。退款单验签、保存前，下载文件只保留对应锁款的来源、编号和计划等核账信息，不含其原文及锁款签字。恢复后先只读。核对独立回执的序号和完整历史指纹后，只有缺原文的订单继续受限。原来源与锁款编号保留，不能取出、重签或换交易号。请人工核对。其他已封存且尚未广播的订单可按原规则取回完整订单包。务必保留原设备并逐笔另存已封存订单包和退款单。所有退款单保存后重新导出完整备份和独立回执。恢复前核对最新序号和完整历史指纹。详见[签字备份与回退防护](../../round6/backup.md)和[第二轮复验](../../review2/buyer/README.md)。签名、密钥及防重签存储需独立专家审查。

**历史版本说明**　上一轮 `xchain-pq-v2` 使用第 2 版整体备份和 8 MiB 的密文表示上限，当时网页取回只支持公开记录。现行扩展仅接收当前网络的第 3 版完整备份。旧版资料请保留原件，勿直接导入或改写网络字段。

## 信任边界

手工使用须按[隔离启动手册](../../review8/wall/README.md)自动配对，重启后重新配对。`guard.py` 由受信启动器在 `with guard(rpc, extension_id) as token` 作用域内启动。M2 浏览器验收程序和 M4 的 `r8/session.py` 已接入。服务只在 `127.0.0.1:39568` 监听，独占端口，同时只允许指定扩展来源。每次请求附随机值，禁止缓存、携带网页凭据及跟随重定向。网页不得提供节点地址或凭据。已授权的指定来源查询附带当前打包门槛，读取失败则由钱包提示采用默认估算。无签署、提交和任意 RPC 转发能力。运行两个验收流程时须依次使用该端口。

此方案假设本机、服务、节点和扩展可信。扩展来源校验仅用于隔离网页。独占本机端口不能防御恶意本机进程抢占或主机失陷。不得把该服务暴露到局域网或公网。仅对临时测试币测试，生产密钥管理、跨设备防回滚和真实矿机均无验收数据。

## 复验

在仓库根目录运行。需要带本轮修改的节点、Node 22、Python 3.9 以上、OpenSSL 3.5 以上、Playwright 和 Chrome for Testing。使用已安装的 `esbuild@0.28.2`、`@noble/post-quantum@0.8.1` 和 `@noble/hashes@2.5.1`。指定独立的临时父目录 `SCRATCH`、节点 `DAEMON`、浏览器 `CHROME`、依赖目录 `NODE_MODULES` 和 OpenSSL 前缀 `XCHAIN_DEPS`。用 `PYTHON` 选择含 Playwright 的解释器。

```sh
set -eu
umask 077
: "${DAEMON:?}" "${CHROME:?}" "${NODE_MODULES:?}" "${XCHAIN_DEPS:?}" "${SCRATCH:?}"
PYTHON=${PYTHON:-python3}
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_MODULES XCHAIN_DEPS PYTHONDONTWRITEBYTECODE=1
LAB=$(mktemp -d "$SCRATCH/wallet-XXXXXXXX")
mkdir -p "$LAB/sdk" "$LAB/runs"
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$LAB/m2"
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/m4"
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/wallet/test_worker.mjs \
  --platform=node --bundle --format=esm --log-level=error --outfile="$LAB/test.mjs"
node "$LAB/test.mjs" "$LAB/m4" > "$LAB/worker.json"
"$PYTHON" -B xchain/m2/sdk/check_interop.py --scratch "$LAB/sdk" > "$LAB/interop.json"
for test in joint_node sdk_node; do
  "$PYTHON" -B "xchain/m2/tests/$test.py" --daemon "$DAEMON" --scratch "$LAB/runs" > "$LAB/$test.jsonl"
done
"$PYTHON" -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" --extension "$LAB/m2" \
  --daemon "$DAEMON" --scratch "$LAB/runs" --out "$LAB/evidence"
```

- `worker.json` 使用模拟 Chrome 事件与模拟节点，检验 M4 弹窗前后状态变化、错误地址、备份篡改、恢复、原文一致和写入失败。
- `interop.json` 在本机比对 JS 和 Python 产生的交易字节。两个 `.jsonl` 文件记录双节点接收、拒绝、确认和再次花费结果。
- `evidence/wallet.json` 由真实 Chrome 扩展、Playwright 和隔离节点生成。五个临时配置覆盖网页虚报金额、输入脚本替换、不存在的来源、旧版导入拦截、较早的第 3 版恢复后已花费输入、第一位中断后恢复原半签并完成第二位签署。金额均为最小单位，1 测试币等于 100,000,000 最小单位。请勿分发临时浏览器资料、节点数据、口令或备份。
- `reorg.mjs` 仅供联合重组测试，以本地管道接收临时钱包和独立查询结果。它与扩展共用 `verifyInput` 及签署记录模块，不提供面向网页的接口。

## 旧版完整备份兼容性复验

使用上面的独立 `LAB` 和已核对的本地 Git 对象。以下命令取出第三轮签字记录写入代码。新建两个临时测试账户，签一笔合成付款，再用当前版本恢复，逐项比对地址、签名与交易原文，并验证拒绝重复记录。使用当前分支的 SDK 和依赖，未连接节点，未读取用户备份。旧代码只用于生成测试夹具，不进入扩展。

```sh
set -eu
umask 077
export NODE_PATH="$NODE_MODULES"
base=e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31
esbuild="$NODE_MODULES/esbuild/bin/esbuild"
git show "$base:xchain/pr1/wallet/journal.mjs" > "$LAB/third-journal.mjs"
(cd xchain/pr1/wallet && "$esbuild" --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/third-writer.mjs" < "$LAB/third-journal.mjs")
"$esbuild" xchain/pr1/wallet/test_previous.mjs --bundle --format=esm --platform=node \
  --log-level=error --outfile="$LAB/test-previous.mjs"
node "$LAB/test-previous.mjs" "$LAB/third-writer.mjs" > "$LAB/previous-v3.json"
```
