# 共签结算与旧直付回归

**仅限隔离快测网。私链未验收，禁止合并。资金、签字、脚本、记录归属及创世身份检查需独立专家审查。** 本轮不改全节点、六栏信封或钱包签字权限。

## 核对方式

- 查共签订单先看 [索引说明](../../m3/INDEX.md) 和 [分类规则](../../m3/CREDIT.md)。锁款和结算分开查。锁款有记录、没有结算时不能算卖家已收款。原承诺在付款声明中通过引用关联，声明本身没有单独的金额栏。只看链上交易不能证明买卖目的、履约事实或退款的线下约定。旧索引保留，在新目录从完整节点重建。
- 直付演示按 [R8 操作说明](../../m4/README.md) 测试。签付款前分别看付款、凭证、评价或异议需要的费用。没有找零或找零不足时，须由买方另选本人已确认的资金。选错地址、已花费、未确认或奖励未成熟都不能用。先确认付款凭证，随后才能写异议。启用另一笔资金前会核对两个节点。仍须逐条在钱包弹窗批准。
- 曾经确认的付款按历史输出核对。提交后若结果不明，只查账，不自动补发。暂时不同步时等待，已确认的区块发生回退时停止操作并人工核账。全链拒收数保留为统计，只对本单及相关记录逐笔核验。

## 复测命令

从仓库根目录操作。使用正式构建的本机测试节点、OpenSSL、Node 22、已有依赖、Playwright 和隔离 Chrome。需要新的私有临时目录，不传入真实钱包、已有浏览器资料或日常节点目录。先停止旧演示，浏览器测试须按顺序独占回环端口 39566～39568。遇到失败保留现场，不自动重试交易。

```sh
set -eu
umask 077
: "${XCHAIN_DEPS:?}" "${DAEMON:?}" "${NODE_MODULES:?}" "${CHROME:?}"
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export XCHAIN_DEPS NODE_MODULES NODE_PATH="$NODE_MODULES"
LAB=$(mktemp -d)
export TMPDIR="$LAB"
python3 -B -m unittest -v xchain.review3.index.test_projection xchain.review3.index.test_heads
python3 -B -m unittest -v xchain.m3.tests.test_envelope xchain.m3.tests.test_credit xchain.m3.tests.test_index xchain.m3.tests.test_compactsize xchain.m3.tests.test_incremental
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/check.mjs"
node "$LAB/check.mjs"
python3 -B -m xchain.m3.tests.acceptance --daemon "$DAEMON" --scratch "$LAB"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/pr1/wallet/reorg.mjs --bundle --platform=node --format=esm --outfile="$LAB/reorg.mjs"
python3 -B -m xchain.pr1.credit.acceptance --daemon "$DAEMON" --scratch "$LAB" --peer "$LAB/reorg.mjs" --out "$LAB/acceptance.json"
python3 -B -m xchain.review3.index.heads --daemon "$DAEMON" --scratch "$LAB"
python3 -B -m xchain.review3.index.direct --daemon "$DAEMON" --scratch "$LAB"
node xchain/m4/r8/build.mjs "$NODE_MODULES" "$LAB/web"
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/extension"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/r8/test_transfer.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_transfer.mjs"
node "$LAB/test_transfer.mjs"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/round3/r8/test_recovery.mjs --bundle --format=esm --platform=node --outfile="$LAB/test_recovery.mjs"
node "$LAB/test_recovery.mjs"
python3 -B -m xchain.review3.index.browser --daemon "$DAEMON" --web "$LAB/web" --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/browser-edge"
python3 -B -m xchain.m4.r8.browser_qa --daemon "$DAEMON" --web "$LAB/web" --extension "$LAB/extension" --chrome "$CHROME" --scratch "$LAB" --out "$LAB/browser-qa"
```

## 如何读结果

- `test_projection` 使用实际 SDK 签名和模拟区块，替换同一笔锁款的四种花费，再与空库重建逐项比较。还检查重复信用声明、第三方出资、同步途中增加新区块和结束块被换掉。`test_heads` 模拟双节点高度差、回退和替换。
- `heads` 在两个隔离的本机全节点上手动传递真实区块。以没有订单的 R8 会话检查第 110 块到第 111 块的短暂不同步和追平，同步过程中另加第 112 块，再检查同高替换和链缩短。正常订单有付款的分叉另见大文件浏览器回归。
- `direct` 用两个真实节点、临时 SDK 测试钱包和服务端，准备指定余额后走实际签字、付款、凭证和异议。预先加入一条与本单无关的被拒记录。最后一次故障注入将订单依赖指向真实拒收记录，核对停机。此项未使用浏览器。
- `browser` 使用小型合成文件、两个独立浏览器配置和两个真实节点。检查最低价、无找零、拒选他人资金、另选已确认资金、凭证中断时原付款仍显示成功。为构造准确余额，临时第三个测试钱包向浏览器买方地址转入测试币。只调整合成区块的起始时间，保留节点时间限制和默认参数。
- `browser_qa` 保留原有大文件处理时间、弹窗等待时间、拒绝篡改、签后取回、下载指纹、真实分叉停机和不重复付款检查。浏览器与节点目录仅在本机保留，禁止作为可分发证据。
