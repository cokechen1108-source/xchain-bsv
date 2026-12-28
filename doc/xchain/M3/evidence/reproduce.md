# 附录｜M3 本地复测

> 仓库复测请先读[阶段索引](../../README.md)。命令从本阶段报告所在目录执行，源码用对应阶段的独立副本。补丁与压缩包仅为原验收包的复核方式，仓库用户可跳过。

独立调用可查阅 [SDK 包（源码与用法）](../../../../xchain/m3/README.md)，按包内说明准备 M2 本地隔离节点和依赖。源码内 `xchain/m3/example.py` 是实际跑通的外部调用示例，包含发布前确认和按身份查询。JS 示例使用本地查询适配器，读取同一份已同步索引。

## 代码和补丁

当前工作区已有改动，请勿再次打补丁。独立复核可以从下面两处任选一处开始。两个补丁不能叠加。

| 复核起点 | 应用文件 |
|---|---|
| 已确认的 M2 文件树 `b291487c2258ff390d9729892a8ec81106cc9422` | [M3-only.patch（对应差异）](https://github.com/cokechen1108-source/xchain-bsv/compare/9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043...3cb59ea311602603a85e842d9aef64b64f977948) |
| 原版快照 `0b0bc2eb0554f953aaade611cb7e0c1820b8785a` | [M1-M3-from-upstream.patch（对应差异）](https://github.com/cokechen1108-source/xchain-bsv/compare/0b0bc2eb0554f953aaade611cb7e0c1820b8785a...3cb59ea311602603a85e842d9aef64b64f977948) |

已通过独立临时索引及对象目录执行 `git apply --cached --check --whitespace=error` 并重放到相同文件树 `dbc8576f7c63d1c454abccbc7310f9fef74e5825`，核对 66 个文件的实际字节。文件树编号不是提交号。无节点代码差异，复用 M2 的已验收节点。M0 简报、外部编译依赖和旧测试数据不在补丁中。

## 本机复测命令

脚本只用当前极简版工作副本、已核对的 M2 可执行文件和已有的本地依赖，新建临时测试目录。指向其他工作副本时需替换绝对路径。切勿使用历史节点数据、真实私钥或公开网络。保留 Python 断言。全新测试的时间、交易号、区块哈希、签名和快照摘要会随临时密钥改变，比较同一轮的结果。

```sh
set -eu
umask 077
cd "${XCHAIN_SOURCE:?}"
export PATH="$HOME/.nvm/versions/node/v22.23.2/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export XCHAIN_DEPS="${XCHAIN_DEPS:?}"
export DAEMON="${DAEMON:?}"
export NODE_MODULES="${NODE_MODULES:?}"
LAB=$(mktemp -d)
export TMPDIR="$LAB"
/usr/bin/python3 -B -m unittest -v xchain.m3.tests.test_envelope xchain.m3.tests.test_credit xchain.m3.tests.test_index
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/check.mjs"
node "$LAB/check.mjs"
/usr/bin/python3 -B -m xchain.m3.tests.acceptance --daemon "$DAEMON" --scratch "$LAB" > "$LAB/result.jsonl"
tail -3 "$LAB/result.jsonl"
cmp "$LAB"/xcai-*/recovered.json "$LAB"/xcai-*/rebuilt.json
```

## 证据说明

- [验收事件](acceptance.jsonl)中 `sdk-only` 表示单独启动的本机调用节点通过公开 SDK 发布，原测试网络实际收到并打包。常规拓扑为三个节点，外部调用测试短暂增加一个回环节点，完成后退出。
- `cross-language` 覆盖 Python 和 JS 各自构造并向真实节点提交交易、互相验证身份签名和原生签名以及跨命名空间引用。JS 独立单元测试里还使用模拟适配器测异常返回与取消情况，不能用该模拟数据推算网络表现。
- `valid-spends-invalid-memos` 记录节点可接受但索引必须排除的 4 条记录。`reviews` 核对 8 条不合格信用声明。另有原生签名被破坏的交易在节点被拒绝，未计入这 12 条。
- `reorg` 和 `replay` 核对分叉恢复、独立节点重建和两条路径的逻辑结果。[逐表核验](replay.json)还包括两个数据库的独立 SQL 读取、完整性与外键检查。[公开历史摘要](history.json)只含合成测试信息和正文摘要，省略签名及正文。
- 最后一次断网重启的[外连提示](acceptance.err)符合 M2 既有离线设置。正式测试前后的源码及节点指纹一致。交易、密钥、签名、脚本和防堵预算均需独立专家审查。
