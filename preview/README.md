# preview — 抢蛋大作战地图库本地预览

仅用 Python 标准库，无需安装依赖。

```powershell
cd D:\项目\aniimo-map-helper
python preview\server.py            # http://127.0.0.1:8765 并自动开浏览器
python preview\server.py --check    # 只校验数据（JSON / 底图 / 图标 / 标记数）
python preview\server.py --port 9000 --no-open
```

## 操作

- **切图**：左侧列表、底部「上一张 / 下一张」、画面左右大箭头、键盘 `←` / `→`
- **分组**：顶部 `S2 新图 12`（新地宫 61、62 + 晶矿洞 71–80）与 `S1 旧地图 33`
- **难度**：左侧难度条 `全部 / 普通 / 困难 / 噩梦 / 混沌`，按难度过滤本组地图；每张图带难度徽章（无难度的带说明标签，如「未列入当前难度池」）
- **标记筛选**：右侧按分类 / 图层勾选显示或隐藏，支持分类半选，「全显 / 全隐」；隐藏状态存 localStorage 跨地图保留
- **视图**：滚轮或 `+` / `-` 缩放（100%–500%），放大后拖动平移，双击 / `Esc` / `0` / 复位按钮回正
- **悬浮**：中文名 + 英文名（或分类英文名）+ 分类 + 难度标签 + 坐标百分比
- 当前分组、第几张、难度写在 URL hash（`#g=1&m=12&d=hard`），可直接分享/刷新恢复

## 目录

```
preview/
├─ server.py                     本地 HTTP 服务 + 数据校验
├─ web/                          index.html / style.css / app.js
├─ data/
│  ├─ catalog.json               分组、地图条目、难度定义（version 2）
│  ├─ s2-island/                 61,62,71–80：JSON + 2048×2048 底图
│  ├─ s1/                        sanctum-31..60.json、egg-heist.json、sanctum-key6.json 等
│  │                             aniimoguide 覆盖到的 24 张自带底图；其余 9 张底图为 repo-data/ 映射
│  └─ icons/                     全部 21 个分类图标（webp）
└─ tools/
   ├─ build_aniimoguide.py       aniimoguide 暂存数据 → 地图 JSON / 底图 / 图标 / catalog
   └─ build_s1.py                仓库 data/（Wikily 快照）→ S1 回退数据（含伊莫物种图标）
```

`server.py` 把 `/repo-data/*` 映射到仓库根 `data/`，所以 S1 保留 Wikily 的 9 张底图与物种图标不复制。

## 数据与难度（来源 aniimoguide.com，2026-12-21 抓取，游戏 1.2）

失落地宫每次开局从当前难度池抽 1 套布局：

| 难度 | 布局 | 数量 |
|---|---|---|
| 普通 Normal | 53–59 | 7 |
| 困难 Hard | 41、42、45、48、49、50 | 6 |
| 噩梦 Nightmare | 31–40、61、62、71–80 | 22 |
| 混沌 Chaos | 同噩梦 22 套（蛋巢标记不同） | 22 |

- 同一布局在噩梦/混沌下同坐标的成对标记合并为一个，`v` 记难度列表。
- Lost Isles（抢蛋海岛）为固定海岛，4 档难度都有；其中 `pvp_*` 图层是 3 队 PvP 模式标记，可在右侧「三队 PvP（模式专属）」分类里隐藏。
- S1 里的 43、44、46、47、51、52、60 不在当前难度池（aniimoguide 无数据，保留 Wikily 快照并标注）；`egg-heist-team-mode`（小队海岛，3 队 PvP）与 `sanctum-key6` 同样保留 Wikily 数据。

## 重建数据

1. 抓取 staging（需代理；aniimoguide 直连很慢）：35 个布局 chunk（`/_next/static/chunks/<file>.js`）、对应底图、图标、页面 RSC 里的 `sanctum` 与 `isles` 对象。
2. `python preview\tools\build_s1.py`（Wikily 回退数据）
3. `python preview\tools\build_aniimoguide.py --src <staging>`（aniimoguide 覆盖 + catalog 难度/标签）
   staging 默认读 `%TEMP%\aniimoguide_staging`，也可用环境变量 `ANIIMO_STAGING`。
