# free-node-hub · 自建免费节点订阅

把多个公开免费节点订阅源聚合成**一份自己的订阅**，每 6 小时自动更新一次。
不需要服务器：GitHub Actions 定时跑 `build.py`，把结果提交回本仓库。

## 订阅地址

| 用途 | 地址 |
| --- | --- |
| **Karing / v2rayN / Shadowrocket（推荐）** | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/sub` |
| 同上（jsDelivr 镜像，备用） | `https://cdn.jsdelivr.net/gh/colinstoo/free-node-hub@main/sub` |
| Clash / Mihomo 内核 | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/clash.yaml` |
| 明文节点列表（调试用） | `https://gh-proxy.com/https://raw.githubusercontent.com/colinstoo/free-node-hub/main/sub.txt` |

`raw.githubusercontent.com` 在国内直连不通，所以优先用 `gh-proxy.com` 前缀；代理正常时可以去掉前缀用官方地址。

## 工作原理

1. `sources.txt` 里每一行是一个公开订阅地址（支持 base64 订阅、明文 URI 列表；Clash YAML 自动跳过）。
2. `build.py` 抓取所有源 → 解码 → 按“协议 + 服务器 + 端口 + 凭据”去重 → 统一节点名。
3. `--check` 会对每个节点做 TCP 连通性探测，能连通的排到前面（探测来自 GitHub 机房，只代表端口可达，不代表国内速度）。
4. 输出 `sub`（base64，客户端通用）、`sub.txt`、`clash.yaml`、`meta.json`（节点数、协议分布、各源抓取情况）。
5. `.github/workflows/update-subscription.yml` 每 6 小时跑一次，有变化才提交。

## 怎么改

- **加源**：往 `sources.txt` 里加一行地址，提交后 Actions 会自动重跑。
- **只保留可用节点**：删掉 `build.py` 里 `alive + dead` 中的 `+ dead`。
- **改节点数量上限**：`--limit` 默认 400，可在 workflow 里传参。
- **手动跑一次**：仓库 → Actions → `update-subscription` → Run workflow。
- **本地跑**：`python build.py --check`

## 注意

- 这些都是**公开共享节点**，几十人共用，随时可能失效；不要用它登录网银、公司系统或任何重要账号。
- 仓库里的节点是自动抓取的第三方数据，本项目不对其安全性、合法性、可用性作任何担保。
