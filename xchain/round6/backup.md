# 签字备份与回退防护

**私链未验收，禁止合并。资金、密钥、签名与防重签存储需独立专家审查。** 仅适用于隔离测试钱包。两种钱包的备份格式不能互导。

## 保存与交接

1. 只保留一个可签字的活跃副本。每次交易签字后立即导出最新完整备份，包括半签、尚未广播或提交失败的交易。钱包口令和备份分开保存。独立留存导出回执，确认新文件可读后作废旧备份。
2. 恢复前逐项核对最后签字序号、原设备记录、未发出的交易、链和交易池状态。序号是已保存的交易签署条数。同一条记录重复导出时序号不变。未花费不代表此前没有签过字，序号相同也不能单独证明两份备份一致。
3. 两种钱包均先复验完整性。第 1 版种子备份拒绝。第三轮旧现场目录保留原样。备份比本机记录旧、同序号历史不同或较新备份缺失本机历史时停止。没有匹配的本机记录时默认只读，锁定再解锁仍只读。无法独立核实最新状态就不要确认。
4. **扩展**从钱包页下载 `xchain-pq-backup-序号.json`，以实际导出回执核对序号。导入需空白配置。只读状态禁止签字和重新导出备份，可在核账后取回原文。确已独立核实最新状态、停用其他副本后，手输独立留存的序号并勾选确认。扩展只在钱包页接受确认，记录时间、序号及历史指纹。旧前缀仅在已认证的签字记录中用于核对原账户和锁定脚本，取回的版本 2 交易不重签、不改收款人、不改费率。
5. **现场钱包**按[现场手册](../round3/field/README.md)设置环境，准备独立的私有目录。将示例路径改为首次使用的路径。下列三步分开执行，最后一步只用于有独立回执且已人工核实的只读恢复。确认会记录时间、序号和指纹。未签字的现场钱包不能导出只含种子的备份。

```bash
# 原设备，签字后单独保存最新序号和历史指纹，逐次换新文件名
python3 -B -m xchain.round3.field.wallet export --vault "$RUN/vault" --backup "$RUN/latest-01.json"
# 恢复端，指定此前不存在的新目录
python3 -B -m xchain.round3.field.wallet restore --vault "$RUN/restored" --backup "$RUN/latest-01.json"
# 仅在显示只读且核实最新回执时，输入独立保管的序号、完整历史指纹和 LATEST
python3 -B -m xchain.round3.field.wallet confirm-latest --vault "$RUN/restored"
```

## 边界

- 扩展在当前浏览器配置的 `chrome.storage.local` 中以独立键按网络、创世和公钥保存历史最高序号及末条密文摘要，与新签字记录一并写入。导出文件不包含这个键。恢复时核对新备份在既有序号处的加密链摘要。存储写入失败不返回新签名。
- 现场钱包在本机用户主目录下 `.xchain-field-checkpoints` 独立保存按网络、创世和公钥区分的序号与历史摘要。摘要按签字顺序覆盖来源和已签交易号。各副本共用文件锁和签前预约，写入记录并复验后更新摘要，再交给节点。未完成的预约阻止旧备份重新启用，须保留原件、人工核账。
- **没有硬件防回滚保证。** 清空浏览器配置、换机器或换系统账号都会失去原有本机记录。整机快照把钱包与独立记录一并回滚、有人控制本机或错误人工确认，保护仍可能失效。链上也看不到未发出的签名。人工确认由人承担最新性判断，程序不能替人证明备份最新。

## 本地复验

仅用临时生成的测试钱包、离线模拟 RPC 和浏览器接口。两种钱包分别在第 100 笔导出后继续签第 101 笔，未广播，检查旧备份、最新备份、空白环境及重复签署。扩展从第五轮提交取出历史 SDK 和签字日志实现，以原版地址和原版交易签名生成样本。在仓库根目录执行，需备齐本机依赖 `XCHAIN_DEPS` 和 `NODE_MODULES`。

```bash
set -eu
umask 077
XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m unittest -v xchain.round6.backup_test
export NODE_PATH="$NODE_MODULES"
lab=$(mktemp -d)
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$lab/extension"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/wallet/test_worker.mjs --platform=node --bundle --format=esm --log-level=error --outfile="$lab/worker.mjs"
mkdir -p "$lab/fifth/xchain/m2/sdk" "$lab/fifth/xchain/pr1/wallet"
for p in xchain/m2/sdk/sdk.mjs xchain/pr1/wallet/{journal,storage}.mjs; do git show "b7127c0:$p" > "$lab/fifth/$p"; done
printf "export * from './xchain/m2/sdk/sdk.mjs'\nexport * from './xchain/pr1/wallet/journal.mjs'\n" > "$lab/fifth/export.mjs"
"$NODE_MODULES/esbuild/bin/esbuild" "$lab/fifth/export.mjs" --platform=node --bundle --format=esm --log-level=error --outfile="$lab/fifth.mjs"
node "$lab/worker.mjs" "$lab/extension" "$lab/fifth.mjs"
```
