#!/usr/bin/env python3
"""把 aniimoguide.com 的布局数据整理进 preview（S2 晶矿洞 + 新地宫 61/62 + S1 更新 + Lost Isles）。

用法：
    python preview/tools/build_aniimoguide.py [--src <staging目录>]

staging 目录（默认 %TEMP%/aniimoguide_staging）结构：
    chunks/<layoutId>.js         布局 chunk（JSON.parse('...') 内嵌数据）
    images/<layoutId>.webp       布局底图 2048×2048
    images/egg-heist-lost-isles-3072.webp   Lost Isles 底图
    icons/<iconName>.webp        分类图标
    meta/sanctum.json            失落地宫目录（default / difficulties / layouts）
    meta/isles.json              Lost Isles 数据（layers / categories / markers）

输出：
    preview/data/s2-island/{61,62,71..80}.{json,webp}
    preview/data/s1/{sanctum-31..59(有数据的),egg-heist}.{json,webp}
    preview/data/icons/<iconName>.webp
    preview/data/catalog.json（覆盖条目 + 难度 + 标签 + 分组说明）

注意：
    preview/tools/build_s1.py 会重写全部 33 张 Wikily 快照；重跑它之后需要再跑本脚本覆盖。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[1]
DATA = PREVIEW / "data"

SOURCE_BASE = "https://aniimoguide.com/interactive-map/egg-heist"

LAYER_META = {
    # 地宫通用图层
    "sanctum_door_main": ("地宫正门", "#3ddc84"),
    "sanctum_door_side": ("地宫侧门", "#ff5c5c"),
    "sanctum_nest": ("蛋巢", "#ffe9b0"),
    "sanctum_key_room": ("钥匙房", "#ffc83d"),
    "sanctum_rare_chest": ("稀有宝箱", "#ffb02e"),
    "sanctum_chest": ("普通宝箱", "#c98a5a"),
    "sanctum_loot_pile": ("可挖掘物", "#4ddb7a"),
    "sanctum_pot": ("可破坏陶罐", "#7ee3c0"),
    "sanctum_challenge": ("限时挑战", "#ff7ad9"),
    "sanctum_alpha": ("区域首领", "#ff5a5a"),
    "sanctum_omega": ("欧米伽首领", "#b892ff"),
    "sanctum_tide_altar": ("海潮珠祭坛", "#c07cff"),
    "sanctum_malevsera": ("幽黯魔海蝶", "#ff3fa0"),
    # Lost Isles 图层
    "egg_boat": ("蛋船", "#89d9f5"),
    "egg_landing": ("登陆点", "#ffd166"),
    "egg_sanctum_main": ("地宫正门", "#3ddc84"),
    "egg_sanctum_side": ("地宫侧门", "#ff5c5c"),
    "egg_chest": ("稀有宝箱", "#ffb02e"),
    "egg_lesser_chest": ("普通宝箱", "#c98a5a"),
    "egg_loot_pile": ("可挖掘物", "#4ddb7a"),
    "egg_pot": ("可破坏陶罐", "#7ee3c0"),
    "pvp_cocoon": ("脉源茧", "#b892ff"),
    "pvp_rally_yellow": ("黄队集结点", "#ffe066"),
    "pvp_rally_pink": ("粉队集结点", "#ff8fc7"),
    "pvp_rally_cyan": ("青队集结点", "#4fd8ff"),
}
CAT_ZH = {
    "cat_travel": "传送 / 入口",
    "cat_treasures": "宝藏",
    "cat_challenges": "挑战",
    "cat_tide": "退潮机制",
    "cat_pvp": "三队 PvP（模式专属）",
}

DIFFICULTIES = [
    {"key": "normal", "label": "普通", "labelEn": "Normal", "color": "#7ee3c0"},
    {"key": "hard", "label": "困难", "labelEn": "Hard", "color": "#6fb7ff"},
    {"key": "nightmare", "label": "噩梦", "labelEn": "Nightmare", "color": "#b892ff"},
    {"key": "chaos", "label": "混沌", "labelEn": "Chaos", "color": "#ff6b8b"},
]
ALL_DIFFS = [d["key"] for d in DIFFICULTIES]

# S1 里没有任何布局覆盖的地图：难度标注说明
S1_EXTRA = {
    "s1-egg-heist-team-mode": {"difficulties": [], "tags": ["3 队 PvP 模式"]},
    "s1-sanctum-key6": {"difficulties": [], "tags": ["特殊奖励房"]},
}
for _n in (43, 44, 46, 47, 51, 52, 60):
    S1_EXTRA[f"s1-sanctum-{_n}"] = {"difficulties": [], "tags": ["未列入当前难度池"]}


def load_chunk(src: Path, layout_id: int) -> dict:
    s = (src / "chunks" / f"{layout_id}.js").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"JSON\.parse\('(.*)'\)", s, re.S)
    if not m:
        raise ValueError(f"chunk {layout_id} 内没有 JSON.parse 数据")
    return json.loads(m.group(1))


def webp_size(path: Path) -> tuple[int, int]:
    b = path.read_bytes()[:64]
    if b[12:16] == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if b[12:16] == b"VP8 ":
        import struct
        return struct.unpack("<H", b[26:28])[0] & 0x3FFF, struct.unpack("<H", b[28:30])[0] & 0x3FFF
    if b[12:16] == b"VP8L":
        import struct
        v = struct.unpack("<I", b[21:25])[0]
        return (v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1
    raise ValueError(f"无法识别 webp 尺寸：{path}")


def convert_layers(raw_layers: dict, markers: list[dict], icon_out: set[str]) -> dict:
    counts = Counter(m["l"] for m in markers)
    layers = OrderedDict()
    for lid, info in raw_layers.items():
        if lid not in counts:
            continue
        zh, color = LAYER_META.get(lid, (info.get("label", lid), "#9aa3b2"))
        icon_name = info.get("icon") or ""
        if icon_name:
            icon_out.add(icon_name)
        layers[lid] = {
            "labelZh": zh,
            "labelEn": info.get("label", lid),
            "label": info.get("label", lid),
            "icon": f"data/icons/{icon_name}.webp" if icon_name else "",
            "iconName": icon_name,
            "color": color,
            "count": counts[lid],
        }
    return layers


def convert_categories(raw_cats: list[dict], layers: dict) -> list[dict]:
    out = []
    for cat in raw_cats:
        sub = [lid for lid in cat.get("layers", []) if lid in layers]
        if not sub:
            continue
        out.append({
            "id": cat["id"],
            "label": cat.get("label", cat["id"]),
            "labelZh": CAT_ZH.get(cat["id"], cat.get("label", cat["id"])),
            "layers": sub,
        })
    return out


def convert_markers(raw_markers: list[dict], icon_out: set[str]) -> list[dict]:
    """保持原始顺序；同坐标同名的噩梦/混沌双标记合并为一个带 v 的标记（保留先出现的 id）。"""
    markers, seen = [], {}
    for m in raw_markers:
        item = {"id": m["i"], "l": m["l"], "x": m["x"], "y": m["y"], "n": m["n"]}
        if m.get("c"):
            item["icon"] = f"data/icons/{m['c']}.webp"
            icon_out.add(m["c"])
        if m.get("v"):
            key = (m["l"], m["x"], m["y"], m["n"], m.get("c") or "")
            prev = seen.get(key)
            if prev is not None:
                prev["v"] = sorted(set(prev["v"]) | set(m["v"]))
                continue
            item["v"] = sorted(set(m["v"]))
            seen[key] = item
        markers.append(item)
    return markers


def write_map(out_rel: str, doc: dict) -> int:
    path = PREVIEW / out_rel  # out_rel 形如 data/s1/xxx.json（相对 preview/）
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(doc["markers"])


def build_sanctum(src: Path, meta: dict) -> tuple[dict[int, dict], set[str]]:
    """返回 {number: 新条目字段} 与用到的图标名。"""
    icon_out: set[str] = set()
    result: dict[int, dict] = {}
    for layout in meta["layouts"]:
        lid = layout["id"]
        n = layout["number"]
        chunk = load_chunk(src, lid)
        raw_img = src / "images" / f"{lid}.webp"
        if not raw_img.exists():
            print(f"[SKIP] {lid} 缺少底图 {raw_img}")
            continue
        if n <= 60:  # S1 失落地宫
            group, stem, map_id = "s1", f"sanctum-{n}", f"s1-sanctum-{n}"
        else:        # S2 晶矿洞 71–80 或新地宫 61/62
            group, stem, map_id = "s2-island", str(n), f"s2-island-{n}"
        markers = convert_markers(chunk["markers"], icon_out)
        layers = convert_layers(chunk["layers"], markers, icon_out)
        categories = convert_categories(chunk["categories"], layers)
        w, h = webp_size(raw_img)

        # 名称：S1 沿用已生成的名字（失落地宫N），S2 沿用/新建
        if n == 61:
            name, name_en = "新地宫 61", layout["name"]
        elif n == 62:
            name, name_en = "新地宫 62", layout["name"]
        elif n >= 71:
            name, name_en = f"晶矿洞 {n}", layout["name"]
        else:
            name, name_en = f"失落地宫{n}", layout["name"]

        data_rel = f"data/{group}/{stem}.json"
        img_rel = f"data/{group}/{stem}.webp"
        shutil.copy2(raw_img, PREVIEW / img_rel)
        doc = OrderedDict([
            ("id", map_id), ("group", group), ("number", n),
            ("name", name), ("nameEn", name_en),
            ("width", w), ("height", h),
            ("image", img_rel), ("source", f"{SOURCE_BASE}?sanctum={n}"),
            ("difficulties", layout.get("difficulties", [])),
            ("categories", categories), ("layers", layers), ("markers", markers),
        ])
        count = write_map(data_rel, doc)
        result[n] = {
            "id": map_id, "number": n, "name": name, "nameEn": name_en,
            "data": data_rel, "image": img_rel, "count": count,
            "difficulties": layout.get("difficulties", []),
        }
        print(f"  sanctum {lid} -> {data_rel:34} markers={count:4} diffs={layout.get('difficulties')}")
    return result, icon_out


def build_isles(src: Path, meta: dict) -> tuple[dict, set[str]]:
    icon_out: set[str] = set()
    markers = convert_markers(meta["markers"], icon_out)
    layers = convert_layers(meta["layers"], markers, icon_out)
    categories = convert_categories(meta["categories"], layers)
    raw_img = src / "images" / "egg-heist-lost-isles-3072.webp"
    if not raw_img.exists():
        raise FileNotFoundError(raw_img)
    w, h = webp_size(raw_img)
    img_rel = "data/s1/egg-heist.webp"
    shutil.copy2(raw_img, PREVIEW / img_rel)
    doc = OrderedDict([
        ("id", "s1-egg-heist"), ("group", "s1"),
        ("name", "地宫外 · 抢蛋海岛"), ("nameEn", "egg-heist · Lost Isles"),
        ("width", w), ("height", h),
        ("image", img_rel), ("source", SOURCE_BASE),
        ("difficulties", list(ALL_DIFFS)),
        ("categories", categories), ("layers", layers), ("markers", markers),
    ])
    count = write_map("data/s1/egg-heist.json", doc)
    print(f"  isles -> data/s1/egg-heist.json markers={count} ({w}x{h}) layers={len(layers)}")
    return {
        "id": "s1-egg-heist", "name": "地宫外 · 抢蛋海岛", "nameEn": "egg-heist · Lost Isles",
        "data": "data/s1/egg-heist.json", "image": img_rel, "count": count,
        "difficulties": list(ALL_DIFFS),
    }, icon_out


def update_catalog(sanctums: dict[int, dict], isles: dict) -> None:
    path = DATA / "catalog.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    groups = {g["id"]: g for g in catalog["groups"]}

    # ---- S2 分组 ----
    g2 = groups["s2-island"]
    g2["short"] = "S2 新图"
    g2["name"] = "S2 新图 · 晶矿洞 & 新地宫"
    g2["description"] = (
        "S2（2026-12 更新）新布局共 12 张，全部只出现在噩梦/混沌难度池："
        "晶矿洞 71–80（开局被水淹没，找海潮珠祭坛供奉可提前退潮）+ 同批新地宫 61、62（无退潮机制）。"
    )
    g2["note"] = (
        "S2 新图：仅噩梦/混沌难度。晶矿洞 71–80 开局被水淹没，约 8 分钟自然退潮（每颗海潮珠提前约 60 秒），"
        "退潮后水下通路与宝箱开放；新地宫 61、62 为常规结构，无海潮珠祭坛。海滩（Lost Isles）标记在左侧「S1 旧地图」里的抢蛋海岛。"
    )
    by_id = {m["id"]: m for m in g2["maps"]}
    for n in (61, 62, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80):
        if n not in sanctums:
            continue
        entry = sanctums[n]
        if entry["id"] in by_id:
            by_id[entry["id"]].update(entry)
        else:
            g2["maps"].append(entry)
    g2["maps"].sort(key=lambda m: m.get("number", 0))
    for m in g2["maps"]:
        m.pop("tags", None)

    # ---- S1 分组 ----
    g1 = groups["s1"]
    g1["name"] = "S1 旧地图"
    g1["description"] = (
        "S1 旧图 33 张：其中 24 张（失落地宫 31–42、45、48–50、53–59 与抢蛋海岛）已按 S2 同源（aniimoguide）更新，"
        "带分类图标与难度；其余 9 张（43、44、46、47、51、52、60、小队海岛、6 钥匙奖励房）aniimoguide 无数据，保留仓库 Wikily 快照。"
    )
    g1["note"] = (
        "S1 旧地图：← / → 切换地图，右侧勾选分类可显示或隐藏标记点。"
        "带「未列入当前难度池」标签的是旧版布局；小队海岛为 3 队 PvP 模式；6 钥匙奖励房为特殊地图。"
    )
    for m in g1["maps"]:
        if m["id"] in (isles["id"],):
            m.update(isles)
            m.pop("tags", None)
        elif m["id"] in S1_EXTRA:
            m.update(S1_EXTRA[m["id"]])
        elif m["id"].startswith("s1-sanctum-"):
            n = int(m["id"].rsplit("-", 1)[1])
            if n in sanctums:
                keep_name = m["name"]
                m.update(sanctums[n])
                m["name"] = keep_name
                m.pop("tags", None)

    catalog["version"] = 2
    catalog["generated"] = "2026-12-21"
    catalog["sources"] = {
        "aniimoguide": "aniimoguide.com/interactive-map/egg-heist（2026-12-21 抓取；游戏 1.2，build 1.2.4157649）",
        "wikily": "Wikily 快照（仓库 data/ 原有 S1 数据，未更新部分）",
    }
    catalog["difficulties"] = DIFFICULTIES
    path.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="把 aniimoguide 暂存数据整理进 preview")
    parser.add_argument("--src", default=os.environ.get("ANIIMO_STAGING") or str(Path(tempfile.gettempdir()) / "aniimoguide_staging"))
    args = parser.parse_args(argv)
    src = Path(args.src)
    if not (src / "meta" / "sanctum.json").exists():
        print(f"找不到 staging 目录或 meta：{src}")
        return 1

    meta = json.loads((src / "meta" / "sanctum.json").read_text(encoding="utf-8"))
    isles_meta = json.loads((src / "meta" / "isles.json").read_text(encoding="utf-8"))

    print("转换失落地宫布局：")
    sanctums, icons = build_sanctum(src, meta)
    print("转换 Lost Isles：")
    isles, isles_icons = build_isles(src, isles_meta)
    icons |= isles_icons

    # 图标同步：staging/icons → preview/data/icons
    (DATA / "icons").mkdir(parents=True, exist_ok=True)
    copied = 0
    for name in sorted(icons):
        s = src / "icons" / f"{name}.webp"
        if not s.exists():
            print(f"  [WARN] 缺少图标 {name}.webp")
            continue
        d = DATA / "icons" / f"{name}.webp"
        if not d.exists() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            copied += 1
    print(f"图标共用到 {len(icons)} 个，新复制 {copied} 个")

    update_catalog(sanctums, isles)
    print("catalog.json 已更新")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
