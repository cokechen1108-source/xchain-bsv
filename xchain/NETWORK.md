# xChain 隔离组网与恢复

本次仅在一台机器的独立进程中测试，测试币无实际用途。三个节点沿用相同的 v2 创世、消息标识和验块规则。没有新建公开网络或开放公网端口。

## 原生 P2P

默认不联网。只有 v2 接受 `-xchainp2p` 和 `-xchainpeer`，参数仅为本机非特权端口，不接受域名和 IP。显式配对最多八个出站连接，禁止重复端口、自动发现、DNS 种子和外部 RPC。每个数据目录必须是单独的空目录，权限 0700，之后可在原路径重启。脚本不读取 Bitcoin 默认目录。

以下示例要求两个终端使用相同的测试程序，各自的 `D1` 和 `D2` 是不同的绝对路径。端口占用时请整组替换。

```sh
"$XCHAIN_DAEMON" -xchainlocal -datadir="$D1" -rpcport=41101 -xchainp2p=41201
"$XCHAIN_DAEMON" -xchainlocal -datadir="$D2" -rpcport=41102 -xchainp2p=41202 -xchainpeer=41201
```

测试区块可以用历史时间。为了让重连的入站节点能通报累计工作量更高的分支，v2 在握手后向所有已连节点请求区块头。同步完成由区块哈希、高度和累计工作量实测判定，单个节点的初始同步标志不能作为付款依据。这项改动不改变其他网络的同步策略。

## 两台设备的显式配对

配对程序为 [peer_link.mjs](peer_link.mjs)，使用 Node.js 20、TLS 1.3、双向证书认证和精确证书指纹匹配。每端分别准备仅用于测试的独立证书，通过可信渠道交换并核对公有证书。双方在本地环境注入自己的 `XCHAIN_TLS_KEY_PEM`、`XCHAIN_TLS_CERT_PEM` 和对方的 `XCHAIN_PEER_CERT_PEM`。不要提交凭据、导出节点 cookie 或共用钱包密钥。证书到期或更换需重新核对。自动化测试仅在内存中生成临时凭据。

设备 A 运行上例节点一。设备 B 运行节点二，把对端改为本机转发端口 41401。两侧都把 `A_IP` 设为 A 对另一台测试机可达的指定地址，禁止使用通配地址。实际对外开放前须安排网络权限、端口限制和独立复核。本轮测试使用 127.0.0.1。

```sh
node xchain/peer_link.mjs listen 41301 41201 "$A_IP"
node xchain/peer_link.mjs dial 41401 41301 "$A_IP"
```

第一个命令只在 A 执行，第二个只在 B 执行。转发目的必须是专用 P2P 服务。不能转发 RPC、数据库、浏览器调试端口或钱包接口。若为 [Stratum](STRATUM.md) 另开通道，双方须分别设置 `XCHAIN_LINK_SERVICE=stratum`，使用不同私钥、对端证书和端口。明文矿池口只绑定回环地址。

## 本地索引与公开条款

[只读跟随工具](follower.py)仅向本机节点读区块。首次从创世开始，后续使用本设备已验证、由本工具保存的私有工作日志。每次输出新文件，操作前把工作目录设在节点目录之外。可分次导入签署条款。链上只含摘要，条款需要单独取得。缺资料、错误链、签名不符或分支已变更时不能自动放行。

```sh
python3 -B xchain/follower.py --data "$D1" --rpcport 41101 --save "$STATE/first.json"
python3 -B xchain/follower.py --data "$D1" --rpcport 41101 --previous "$STATE/first.json" \
  --packet "$STATE/terms.json" --save "$STATE/next.json" --export "$STATE/public.json"
```

只传递 `--export` 生成的签署资料包。不得把别人的状态文件用作 `--previous`。包内每条资料必须匹配本机有效链的锚定输出、输入引用和签名。资料包限制为 16 MiB 和 1,024 条。可用 `--after` 跳过已交换高度。重组后重新导出当前分支的资料。观察过公开领取信息的设备保留披露记录，即使原领取被撤销也不能恢复成未披露状态。

## 复现

在仓库根目录按[依赖说明](README.md#复测准备)设置环境后执行以下两组本机测试。

```sh
sh xchain/本机复测.sh network
sh xchain/本机复测.sh stress
```

第一组覆盖三节点转发、两个独立 TLS 服务、软件矿工、双工人记账和跨进程索引。第二组提交 1,024 笔签名交易，核对两跳转发、原始区块、钱包证明、分叉和重启。不会拨号到外部设备。
