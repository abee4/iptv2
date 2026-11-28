# 广州移动 · 4K 优先直播源（自动更新）

每天自动抓取、测活、合并公开直播源，生成一份可直接给 OK影视 / 影视仓 / TVBox 用的 **txt 订阅列表**。

输出的固定文件是 `gzyd_4k.txt`，订阅地址形如：

```
https://raw.githubusercontent.com/<你的用户名>/<仓库名>/main/gzyd_4k.txt
```

国内直连不稳时加前缀（推荐）：

```
https://gh-proxy.org/raw.githubusercontent.com/<你的用户名>/<仓库名>/main/gzyd_4k.txt
```

## 每天做的事

1. **抓取上游**：suxuang/myIPTV、vbskycn/iptv、hujingguang/ChinaIPTV、imDazui 广东移动组播、华南大合集（3536 条）、iptv-org 的美国 / 港澳台列表。
2. **归类排序**：4K → 央视 → 省台卫视 → 广州本地 → 港澳台 → 美国。
3. **测活**：公网地址逐条请求，返回 200 且内容以 `#EXTM3U` 开头才算有效。
4. **淘汰**：公网源连续 **3 天**测活失败自动删除；恢复后自动重新收录。
5. **备用源**：同一频道最多保留 3 条有效地址，一条卡了直接换下一条。
6. **输出**：重写 `gzyd_4k.txt`，并把每个源的历史状态记进 `state.json`。

## 部署（网页操作，三步）

1. 在 GitHub 新建一个**公开**仓库（名字随意，比如 `iptv`），不要勾选自动生成 README。
2. 把本目录里的东西上传进去，注意保持路径：
   - `gzyd_4k.txt`（首次的快照，可有可无）
   - `scripts/update_iptv.py`
   - `.github/workflows/update.yml`（网页上传时用 "Add file → Create new file"，文件名直接填 `.github/workflows/update.yml`）
3. 打开仓库 **Settings → Actions → General → Workflow permissions**，选 **Read and write permissions**，保存。
   然后在 **Actions** 标签页点一次 `每日更新直播源` → `Run workflow`，手动跑一遍确认能出结果。

跑完后访问你的 raw 链接，看到内容就是当天生成的列表。之后每天北京时间 06:00 自动更新（GitHub 的定时任务有时会延迟十几分钟，属正常）。

## 关于移动专网源

移动宽带的 IPTV 地址（`39.134.x`、`111.x`、`183.238.x`、咪咕 CDN 等）**在 GitHub 的境外服务器上一定 403 或超时**。所以脚本对这类地址有特殊处理：

- 不参与“测活判死”，不会被误删；
- 只判断它是否还在上游列表里，连续 3 天不在上游出现才删除；
- 在 txt 里，这些条目名字后面带 `·移动` 标记，方便你在 App 里一眼看出“这条只在移动宽带有戏”。

4K 分组拆成 `4K-公网直连` 和 `4K-移动专网` 两组，原因同上。

## 想自己调

全部集中在 `scripts/update_iptv.py` 顶部：

| 想改什么 | 改哪里 |
| --- | --- |
| 增加/删除上游源 | `SOURCES` 列表 |
| 各分组条数上限 | `CAP` 字典（默认 4K 70、央视 70、省台 50、广州 30、港澳台 60、美国 95） |
| 每个频道保留几条 | `cnt.get(c["name"], 0) >= 3` 里的 3 |
| 几天算失效 | `if streak >= 3` |
| 哪些频道算 4K / 广州本地 / 港澳台 | `K4_BLACK`、`GD_LOCAL`、`HMT` |
| 更新频率 | `.github/workflows/update.yml` 里的 cron（UTC 时间，减 8 小时就是北京时间） |

本地也能跑（Windows / macOS 都行）：

```bash
pip install requests
python scripts/update_iptv.py
```

## 常见问题

- **Actions 没跑**：先确认 workflow 在默认分支、且开启了 Read and write permissions；新仓库的定时任务前几次可能不触发，手动 Run 一次就有了。
- **跑得慢**：一次要测 600 条，正常 2–4 分钟，`timeout-minutes: 30` 够用。
- **美国频道少**：只保留 `US_BRANDS` 里点名的台，地方 affiliate 一律丢弃，想多加就在列表里补名字。
- **state.json 越来越大**：它是源的历史记录（约 200 KB），一年下来会让仓库变大；直接删掉这个文件、手动 Run 一次即可重建，只会丢掉“已经连续失败几天”的记忆。
- **某个 4K 频道不见了**：说明它连续 3 天测活失败，等上游恢复会自动回来，也可以手动在 `SOURCES` 里加别的源。

## 说明

列表里的地址全部来自互联网公开抓取的直播流，仅用于个人测试观看，不做商用或二次分发。
