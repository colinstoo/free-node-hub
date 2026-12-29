# free-node-hub · 自建免费节点订阅

把多个公开免费节点订阅源聚合成**一份自己的订阅**，每 6 小时自动更新一次。
不需要服务器：GitHub Actions 定时跑 `build.py`，把结果提交回本仓库。

## 订阅地址

| 用途 | 地址 |
| --- | --- |
| **云端直出（400 节点，混杂）** | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/sub` |
| **本机实测可用（先用本地 verify.py 生成再推上来）** | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/sub-cn` |
| Clash / Mihomo 内核 | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/clash.yaml` |
| 明文节点列表（调试用） | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/sub.txt` |
| 候选池（1500 节点，给本地筛选用） | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/pool.txt` |
| jsDelivr 镜像（备用） | `https://cdn.jsdelivr.net/gh/colinstoo/free-node-hub@main/sub` |

`raw.githubusercontent.com` 在国内直连不通，所以优先用 `gh-proxy.com` 前缀；代理正常时可以去掉前缀用官方地址。

## 两层筛选：为什么订阅里 ss 很多却几乎都不通

这是两件事，必须分开看：

1. **云端探测（build.py --check）**：在 GitHub 机房里做 TCP 端口探测，只能说明「这个 IP:端口从美国机房连得上」。很多机场/中转的 ss 对机房 IP 开放、对国内家庭宽带封锁，所以云端看着全是绿的，到你手上全超时。
2. **真实可用（local-verify/verify.py）**：在**你自己的网络**上，用 mihomo 内核把每个节点真的带一遍 HTTP 请求（访问 gstatic 204），能返回的才算能用。

实测数据：400 节点池（ss 356）里真实可用只有 30 个，其中 ss 只剩 4 个——确认了「ss 多但不通」不是错觉，是免费 ss 大量失效且探测口径不同。

## 节点均衡

公开源里 ss 占了绝大多数（首批 5453 条里 ss 占 3/4），如果直接截取前 N 个，订阅会被 ss 吃满。
`build.py` 的 `select_balanced()` 按协议轮流取样，现在 `pool.txt` 的 1500 条大致是 ss 467 / vmess 466 / trojan 375 / vless 143 / hysteria2 49，让非 ss 协议也有足够名额。

## 本地真连筛选（推荐用法）

```powershell
# 1. 下载 mihomo 内核，放到 local-verify/tools/mihomo.exe
#    https://gh-proxy.com/https://github.com/MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-windows-amd64-compatible-v1.19.36.zip

# 2. 拉候选池并实测（默认拉仓库里的 pool.txt）
cd free-node-hub
python local-verify\verify.py --workers 32 --timeout 4000

# 3. 产物：sub-cn（base64，导入客户端）、sub-cn.txt（明文）、verify-report.json（带每个节点延迟）
#    只想要最快 60 个：加 --top 60
```

筛完把 `sub-cn` 推回仓库，订阅地址就是上表那条 `.../main/sub-cn`。因为是“本机网络实测通过”的子集，换网络环境（例如换城市/换运营商）后建议重跑一次。

## 工作原理（云端部分）

1. `sources.txt` 里每一行是一个公开订阅地址（支持 base64 订阅、明文 URI 列表；Clash YAML 自动跳过）。
2. `build.py` 抓取所有源 → 解码 → 按「协议 + 服务器 + 端口 + 凭证」去重 → 统一节点名。
3. `--check` 做 TCP 探测，把连通的排到前面；然后按协议均衡取样：
   - `sub` / `sub.txt` / `clash.yaml`：400 节点（客户端日常用）
   - `pool.txt`：1500 节点（给本地 verify.py 筛）
4. `meta.json` 记录原始条数、去重数、可用数、协议分布、每个源的抓取情况。
5. `.github/workflows/update-subscription.yml` 每 6 小时跑一次，有变化才提交。

## 怎么改

- **加源**：往 `sources.txt` 里加一行地址，提交后 Actions 会自动重跑。
- **调数量**：`python build.py --check --limit 400 --pool-limit 1500`
- **手动跑一次**：仓库 → Actions → `update-subscription` → Run workflow。
- **本地跑云端部分**：`python build.py --check`

## 注意

- 这些都是**公开共享节点**，几十人共用，随时可能失效；不要用它登录网银、公司系统或任何重要账号。
- 仓库里的节点是自动抓取的第三方数据，本项目不对其安全性、合法性、可用性作任何担保。
- 冷启动问题：客户端要拿到订阅，第一次得先能访问 `gh-proxy.com`。如果当时完全无网，可以直接把本地生成的 `sub-cn` 文件用「从文件导入」加进客户端。
