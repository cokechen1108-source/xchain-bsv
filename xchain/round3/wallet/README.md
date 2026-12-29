# 钱包签字与断线取回

私链未验收，禁止合并。仅用于 `xchain-pq-fast-v4` 隔离测试。密钥、签字、备份和防重签流程**需独立专家审查**。本轮用法以此页为准。

## 断线后如何操作

演示页重新打开后先查看链上记录。若付款、付款凭证、交付、好评或指控已签署但没有提交，选择取回原文，在钱包弹窗核对原交易后确认。只能把原交易交还给发起签字的页面来源。不能修改费用、金额、收款方或评价内容。已花费、已在池中占用、来源信息不一致或无法连接本机核账服务时停止，先人工核对。

R8 的 M4 扩展使用 `{network,id,op:'recover',step,source}`。用途 `step` 限于 `pay`、`paid`、`deliver`、`honest`、`fraud`。付款返回原 `plan`、`share`、`transaction`，其他记录返回原 `transaction`。交易编号和原始字节必须一致。M2 双签仍在钱包页取回同一份半签，交给第二位。规则见 `xchain/pr1/wallet/signer.mjs`。

## 如何保存和恢复

- 本轮 M2 和 M4 扩展使用 `chrome.storage.local`，清单增加 `unlimitedStorage` 权限。它允许扩展超过常规配额，仍受实际磁盘空间限制。请使用独立的测试配置。签署前后应保存最新加密备份。备份只覆盖导出时已经签出的记录，无法识别另一份离线副本之后签出且未广播的交易。
- 第四轮起，新钱包从创建时就保存第 3 版完整备份，尚未签字时校验零条记录的认证头。第 1 版只含种子，缺少签字记录，扩展拒绝导入和解锁。请保留旧原件，在同网络的空白配置中恢复最新的第 3 版完整备份。不要导入旧网络的种子或备份。签署后每笔记录独立加密，种子只保留一份。每次写入只增加一条密文并更新校验信息。存储写入失败时不会把签名返回给请求者。
- `journal.mjs` 沿用 PBKDF2-HMAC-SHA256 600000 轮和 AES-256-GCM。每条记录使用新随机 IV，绑定网络、创世块、序号和前一份密文的摘要。加密校验信息绑定笔数和末条摘要。缺失、交换、替换记录或篡改密钥封装都会拒绝。独立密文上限 256 KiB。写入前预留 4 KiB 供备份头使用，保证生成的 JSON 能在 384 MiB 的导入上限内恢复。签署记录数另限 100,000 条，实际可存笔数取决于交易长度、可用磁盘和设备内存。5,001 笔为本轮实测规模。
- `storage.mjs` 按每批 32 条读取和暂存，完整备份不会作为一条扩展消息传输。用户从文件恢复时，扩展先将密文暂存到独立位置，验证全部记录及密码、种子后才启用。验证失败不会替换现有钱包。突然关闭扩展可能遗留未激活的密文。请妥善保管备份和口令。完整快照被回滚、主机被控制及浏览器配置损坏均需另行防护。

## 第三轮历史本机测试结果

| 测试 | 第三轮结果 | 范围 |
|---|---|---|
| 连续签署 | 5,001 笔，15,994 毫秒，扩展本机存储 113,392,234 字节 | Chrome 148.0.7778.96 扩展真实逐笔写入。独立空白内存存储恢复 5,001 笔，重新验签和拒绝重复各 5,001 笔 |
| 整文件导入 | 113,158,258 字节的完整 JSON，导入并独立复核 5,054 毫秒 | 另一组合成交易，在内存构造备份后用浏览器 File 填入真正的 `wallet.html` 恢复表单。5,001 笔逐笔重验，扩展后台拒绝 5,001 个重复来源请求 |
| 扩展后台 | 5 类取回与 91 项拒绝检查通过 | 模拟 Chrome 事件和节点，包含换来源、改字段、错误用途、存储写入失败、五种备份损坏 |
| 钱包联调 | 真 Chrome 5 个配置，17 项事件，6 笔交易在高度 107 至 112 确认 | 隔离节点复核金额和脚本，跨配置恢复后取回双签原文并完成第二位签署 |

容量测试每笔都用 ML-DSA-44 对独立合成输入签署、验签和组装交易，未向节点广播。两次测试各自独立生成临时密钥与签名。数据不能用于推算节点吞吐或真实矿机能力。首次运行时，测试脚本使用了扩展安全策略禁止的动态求值，已改用页面选择器。另一次整文件导入的初始断言比较了 JSON 文本顺序。Chrome 存储会调整对象属性顺序，修正后逐字段及逐条有序密文核对，相同字段和记录全部一致。

## 复验命令

从仓库根目录执行。需要 Node 22、Python 3.9 以上、Playwright、Chrome for Testing、OpenSSL 3.5 以上、`esbuild@0.28.2`、`@noble/post-quantum@0.8.1`、`@noble/hashes@2.5.1` 和当前版本节点。指定 `SCRATCH` 为独立可写目录，`NODE_MODULES` 为已安装的依赖目录，`XCHAIN_DEPS` 为 OpenSSL 前缀，`CHROME` 与 `DAEMON` 为可执行文件路径。M2 与 R8 联调需分时独占回环端口 39568。

```sh
set -eu
umask 077
: "${SCRATCH:?}" "${NODE_MODULES:?}" "${CHROME:?}" "${DAEMON:?}" "${XCHAIN_DEPS:?}"
export NODE_MODULES XCHAIN_DEPS PYTHONDONTWRITEBYTECODE=1
PYTHON=${PYTHON:-python3}
LAB=$(mktemp -d "$SCRATCH/wallet-XXXXXXXX")
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/m4"
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$LAB/m2"
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" \
  xchain/m4/wallet/test_worker.mjs --platform=node --bundle --format=esm \
  --log-level=error --outfile="$LAB/test.mjs"
node "$LAB/test.mjs" "$LAB/m4" > "$LAB/worker.json"
"$PYTHON" -B xchain/round3/wallet/capacity.py \
  --chrome "$CHROME" --scratch "$LAB" > "$LAB/capacity.json"
"$PYTHON" -B xchain/round3/wallet/capacity.py --restore-form \
  --chrome "$CHROME" --scratch "$LAB" > "$LAB/full-import.json"
"$PYTHON" -B xchain/m2/wallet/browser_qa.py --chrome "$CHROME" \
  --extension "$LAB/m2" --daemon "$DAEMON" --scratch "$LAB" --out "$LAB/evidence"
```

容量脚本只在临时目录生成带测试入口的专用扩展，不可分发该扩展、临时浏览器资料、密钥或原始备份。`--smoke` 只跑 10 笔，不能作为容量验收。公开证据仅使用 `capacity.json`、`full-import.json`、`worker.json` 与 `evidence/wallet.json`。
