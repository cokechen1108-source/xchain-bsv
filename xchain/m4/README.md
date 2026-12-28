# R8 · 本机测试与复核

只用合成数据、全新测试钱包和测试币。两个浏览器配置分别扮演卖方和买方，测试节点与网页只在本机回环地址互联。没有托管、公网部署或自动退款。**资金、密钥、签名、脚本和防堵预算均需独立专家审查。**

## 在本地试用

1. 使用两个新的 Chrome 测试配置，分别在 `chrome://extensions` 开启开发者模式，选择「加载已解压的扩展程序」，两端加载同一绝对路径的 `extension/`。核实两端的扩展 ID 相同，记录 ID。只加载本次测试副本。
2. 两端点击扩展图标，分别创建临时钱包。不要导入任何真实身份或可用于其他任务的备份。口令由本人保管。应用和节点都不接收钱包口令。
3. 按附录启动本机服务。从卖方配置访问 http://127.0.0.1:39566/ ，买方配置访问 http://127.0.0.1:39567/ 。各自确认共享地址。两端连接后，自动生成模拟测试奖励、完成成熟等待和链头同步。各自核对并批准身份声明。
4. 卖方选择一个非空合成文件，最大 64 MiB。填写可公开的名称和价格，单位为测试币最小单位。卖方浏览器计算原件指纹并分块加密，只向本机服务提交密文。卖方分别确认目录和交付承诺。
5. 买方先取回密文并检查指纹。**验包成功只证明收到的密文与目录一致。** 直付一旦确认，卖方已收到测试币，不能保证卖方一定交付。仔细核对收款人、金额、找零和费用后，逐次确认付款和公开付款凭证。第二次是发布记录，须另付记录手续费。
6. 卖方核对收件人后签署履约，交付给买方加密包裹的文件密钥。买方在本机解密，分块验真并复核完整指纹，下载后另行检查内容。可以签署好评，或按实际争议输入依据并签署指控。一次付款只支持一次评价。证据摘要不自动证明指控内容，原始说明与凭证须另行保存。
7. 结束后在运行服务的终端按 Ctrl+C。每轮只处理一对买卖双方。同一会话可在评价完成后发起下一笔测试。不要刷新页面或重启服务来恢复订单。文件密钥只留在当次浏览器内存，关闭会话可能丢失。若签字超时或广播结果不确定，立即停下，核对节点、钱包和原始记录，不要重复付款。

## 附录 A　准备环境和命令

使用 macOS、Python 3.9 或更新版本、支持 ML-DSA-44 的 OpenSSL 3.5 以上版本和已验收 M2 隔离节点。源码构建另需要 Node 22、esbuild 0.28.2、@noble/post-quantum 0.8.1 和 @noble/hashes 2.5.1。浏览器自动验收另依赖 Playwright Python 与 Chrome for Testing。路径用绝对路径。临时目录须为新建私有目录。生产节点、原来的 RC2 和历史数据目录均不得使用。

**已构建的体验包**直接在解压后的根目录使用下列命令。将环境变量 DAEMON 和 XCHAIN_DEPS 分别指向 M2 节点可执行文件和含 libcrypto 的本机安装前缀。EXTENSION_ID 填两端相同的测试扩展 ID。

```sh
set -eu
umask 077
: "${DAEMON:?}" "${XCHAIN_DEPS:?}" "${EXTENSION_ID:?}"
export XCHAIN_DEPS
LAB=$(mktemp -d)
TMPDIR="$LAB" python3 -B -m xchain.m4.r8.session --daemon "$DAEMON" --web "$PWD/web" --extension-id "$EXTENSION_ID" --scratch "$LAB"
```

**从完整源码复测**时在仓库根目录执行。NODE_MODULES 指向已有的 JS 依赖。此次复测会自己创建两个临时配置和新节点，不依赖手工创建的钱包。关闭任何先前的本机演示以释放两个端口。

```sh
set -eu
umask 077
: "${DAEMON:?}" "${XCHAIN_DEPS:?}" "${NODE_MODULES:?}" "${CHROME:?}"
export XCHAIN_DEPS NODE_PATH="$NODE_MODULES"
LAB=$(mktemp -d)
export TMPDIR="$LAB"
node xchain/m4/r8/build.mjs "$NODE_MODULES" "$LAB/web"
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/extension"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/r8/test_transfer.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_transfer.mjs"
node "$LAB/test_transfer.mjs"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/wallet/test_worker.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_worker.mjs"
node "$LAB/test_worker.mjs" "$LAB/extension"
python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/evidence"
```

另见 [钱包签署说明](wallet/README.md) 和 [双节点持续负载实测方法](load/README.md)。测试会留下本机私有的临时配置和节点数据，请勿随材料分发。

## 附录 B　范围与复用

- `r8/src/sha256.js`、`r8/src/file-progress.js` 及文件切片逻辑来自归档 R8 测试副本。按本次需求只保留单文件处理，重新接入 M2 直付和 M3 的声明、索引。没有移植旧链业务模板。测试时按文件读写、验包、弹窗出现和链上确认分别计时。
- `r8/src/transfer.js` 复用分块和随机初值与块号组合的做法。每份文件用新随机 256 位密钥，以 4 MiB 为单位独立做 AES-GCM 认证加密。附加数据包含文件指纹、长度和块号。买方身份声明绑定临时 ML-KEM-768 收件公钥的摘要。经付款确认后，以封装所得共享密钥经 HKDF-SHA256 派生包裹密钥，绑定目录、承诺、直付、付款声明、双方地址和密钥摘要。两端均未持久化收件私钥和文件密钥。
- `r8/session.py` 是受信任的本机演示协调器。固定回环端口，校验来源和请求类型，检查输入及签名交易，在两个节点确认后向另一端提供密钥包。页面仍依赖本机服务正确展示链状态。只在自己控制的隔离机器上运行。无断点续传、崩溃后密钥恢复、外部账户鉴别或生产级服务保障。
- 使用本地测试链的一次区块收录推进步骤。链头与原记录不一致会停止提交。原生交易一经确认，公开评价和加密交接都无法撤销付款。一般索引重放能力见 M3，本示范不具备分叉后自动恢复文件会话的能力。
