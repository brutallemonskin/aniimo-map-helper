#!/usr/bin/env python3
"""把仓库 data/ 的 S1 旧地图转换为 preview 统一格式（归一化坐标 + 分组 + 图标）。

用法：
    python preview/tools/build_s1.py

读取：
    data/catalog.json            地图清单与底图尺寸
    data/<id>.json               原始点位（像素坐标 points + categories）
    data/icons/manifest.json     分类图标与伊莫物种图标
输出：
    preview/data/s1/<id>.json    统一结构，图标路径为 repo-data/icons/*（由 server.py 映射）
说明：
注意：
    - 本脚本用 Wikily 快照重写全部 33 张 S1 数据；aniimoguide 覆盖到的 24 张（失落地宫 31–42、45、48–50、53–59
      与抢蛋海岛）由 preview/tools/build_aniimoguide.py 覆盖为带图标/难度的新数据。
      因此重跑本脚本后，需要再跑一次 build_aniimoguide.py。
    - 原始 points 的 x/y 是底图像素坐标，这里除以 width/height 归一化到 0..1。
    - 伊莫（aniimo / aniimo-spawns）按物种名挂对应图标；无匹配时回退分类通用图标。
    - S1 原数据只有扁平分类，这里按功能合并成与 S2 风格一致的 5 个分类。
"""
from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[1]
REPO = PREVIEW.parent
REPO_DATA = REPO / "data"
OUT_DIR = PREVIEW / "data" / "s1"

# 分类 id → 英文名 / 图例中文名 / 颜色（颜色缺省时用数据里的 color）
LAYER_EN = {
    "entrance": ("Entrance", "入口"),
    "side-entrance": ("Side Entrance", "侧入口"),
    "sanctums": ("Sanctum Entrance", "失落地宫入口"),
    "teleporters": ("Teleporters", "传送器"),
    "extraction": ("Extraction", "撤离传送阵"),
    "egg-nests": ("Egg Nests", "蛋巢"),
    "giant-egg": ("Giant Egg", "极巨黯虹蛋"),
    "egg-boats": ("Egg Boats", "蛋船"),
    "chests-legendary": ("Legendary Chests", "金色宝箱"),
    "chests-epic": ("Epic Chests", "紫色宝箱"),
    "chests-rare": ("Rare Chests", "蓝色宝箱"),
    "chests-uncommon": ("Uncommon Chests", "绿色宝箱"),
    "chests": ("Chests", "宝箱"),
    "rare-chests": ("Rare Chests", "蓝色宝箱"),
    "collectibles": ("Collectibles", "可收集物"),
    "unique-rooms": ("Unique Rooms", "独特房间"),
    "timed-challenges": ("Timed Challenges", "限时挑战"),
    "coin-monsters": ("Coin Monsters", "金币怪出没"),
    "merchants": ("Merchants", "商人"),
    "rooms": ("Rooms", "房间"),
    "aniimo": ("Aniimo", "伊莫"),
    "aniimo-spawns": ("Aniimo Spawns", "伊莫出生点"),
}

# 与 S2 同风格的分类归并（顺序 = 绘制层级：靠后的盖在上面）
CATEGORY_GROUPS = [
    ("cat-treasure", "宝藏 / 收集", "Treasure", [
        "chests-legendary", "chests-epic", "chests-rare", "chests-uncommon",
        "chests", "rare-chests", "collectibles",
    ]),
    ("cat-rooms", "房间 / 挑战", "Rooms & Challenges", [
        "rooms", "unique-rooms", "timed-challenges", "merchants", "coin-monsters",
    ]),
    ("cat-eggs", "蛋 / 事件", "Eggs & Events", [
        "egg-nests", "giant-egg", "egg-boats",
    ]),
    ("cat-entrance", "入口 / 传送", "Entrance & Travel", [
        "sanctums", "teleporters", "extraction",
        "key-rooms-gold", "key-rooms-purple", "key-rooms-blue",
        "side-entrance", "entrance",
    ]),
    ("cat-aniimo", "伊莫（怪物）", "Aniimo", [
        "aniimo", "aniimo-spawns",
    ]),
]


def repo_icon(path: str) -> str:
    """'/data/icons/x.webp' → 'repo-data/icons/x.webp'。"""
    return "repo-data/" + path.lstrip("/").removeprefix("data/")


def load_point_assets() -> dict[str, str]:
    """从 app.js 抓 POINT_ASSETS（分类 → 图标路径），manifest 缺项时兜底。"""
    src = (REPO / "app.js").read_text(encoding="utf-8")
    m = re.search(r"const POINT_ASSETS=(\{.*?\});", src)
    if not m:
        return {}
    return {k: repo_icon(v) for k, v in json.loads(m.group(1)).items()}


def main() -> int:
    catalog = json.loads((REPO_DATA / "catalog.json").read_text(encoding="utf-8"))
    manifest = json.loads((REPO_DATA / "icons" / "manifest.json").read_text(encoding="utf-8"))
    point_assets = load_point_assets()

    # 分类图标：manifest 优先（带中文名），缺项用 app.js 的 POINT_ASSETS
    cat_files: dict[str, str] = {}
    for cid, info in manifest.get("categories", {}).items():
        f = info.get("file")
        if f and (REPO / f.lstrip("/")).exists():
            cat_files[cid] = repo_icon(f)
    for cid, icon in point_assets.items():
        if cid not in cat_files and (REPO / icon.replace("repo-data/", "data/", 1)).exists():
            cat_files[cid] = icon

    # 伊莫物种图标：中文名 → 图标；无「幽黯」前缀的基础名也做一次回退匹配
    creatures: dict[str, str] = {}
    for name, info in manifest.get("creatures", {}).items():
        f = info.get("file")
        if f and (REPO / f.lstrip("/")).exists():
            creatures[name] = repo_icon(f)
    for name, icon in list(creatures.items()):
        if name.startswith("幽黯"):
            creatures.setdefault(name[2:], icon)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total_markers = 0
    hit_species = 0
    no_icon: set[str] = set()
    for entry in catalog:
        mid = entry["id"]
        raw = json.loads((REPO_DATA / f"{mid}.json").read_text(encoding="utf-8"))
        w = raw.get("width") or entry["width"]
        h = raw.get("height") or entry["height"]

        counts = Counter(p["category"] for p in raw["points"])
        colors = {c["id"]: c.get("color", "#9aa3b2") for c in raw.get("categories", [])}
        names_zh = {c["id"]: c.get("name", c["id"]) for c in raw.get("categories", [])}

        layers = OrderedDict()
        for cid, n in counts.most_common():
            en, zh = LAYER_EN.get(cid, (cid, names_zh.get(cid, cid)))
            if cid not in cat_files:
                no_icon.add(cid)
            layers[cid] = {
                "labelZh": names_zh.get(cid, zh),
                "labelEn": en,
                "label": names_zh.get(cid, zh),
                "icon": cat_files.get(cid, ""),
                "color": colors.get(cid, "#9aa3b2"),
                "count": n,
            }

        categories = []
        used = set()
        for gid, zh, en, ids in CATEGORY_GROUPS:
            sub = [i for i in ids if i in layers]
            if not sub:
                continue
            categories.append({"id": gid, "label": zh, "labelZh": zh, "labelEn": en, "layers": sub})
            used.update(sub)
        rest = [i for i in layers if i not in used]
        if rest:
            categories.append({"id": "cat-other", "label": "其他", "labelZh": "其他", "labelEn": "Other", "layers": rest})

        markers = []
        for idx, p in enumerate(raw["points"]):
            cid = p["category"]
            m = {
                "id": f"p{idx}",
                "l": cid,
                "x": round(p["x"] / w, 6),
                "y": round(p["y"] / h, 6),
                "n": p.get("name", ""),
            }
            if cid in ("aniimo", "aniimo-spawns"):
                icon = creatures.get(m["n"])
                if icon:
                    m["icon"] = icon
                    hit_species += 1
            markers.append(m)

        out = OrderedDict([
            ("id", f"s1-{mid}"),
            ("group", "s1"),
            ("name", entry["name"]),
            ("nameEn", mid),
            ("width", w),
            ("height", h),
            ("image", f"repo-data/{mid}.webp"),
            ("source", raw.get("source") or entry.get("source", "")),
            ("categories", categories),
            ("layers", layers),
            ("markers", markers),
        ])
        path = OUT_DIR / f"{mid}.json"
        path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        total_markers += len(markers)
        print(f"{mid:24} markers={len(markers):5} layers={len(layers):2} cats={[c['labelZh'] for c in categories]}")

    print(f"S1 maps={len(catalog)} total markers={total_markers} species-icon markers={hit_species} layers-without-icon={sorted(no_icon)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
