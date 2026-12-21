"""Import the S2 crystal-cavern / new sanctum layouts into the main atlas.

Source: preview/data/s2-island/*.json + *.webp (scraped from aniimoguide.com,
layout ids 20061, 20062, 20071..20080).  Output uses the main app's data model
(data/<id>.json with pixel coordinates, data/<id>.webp, data/catalog.json
entries and data/icons/*.webp registered in data/icons/manifest.json).

Run from the repository root:
    python tools/build_s2_maps.py
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "preview" / "data" / "s2-island"
PREVIEW_ICONS = ROOT / "preview" / "data" / "icons"
DATA = ROOT / "data"
ICONS = DATA / "icons"

LAYOUT_NUMBERS = [61, 62, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80]

# Main-atlas category order.  Existing ids keep their established meaning so
# doors, nests, key rooms and challenges behave like the other sanctums.
CATEGORY_DEFS = [
    ("entrance", "入口", "#3ddc84"),
    ("side-entrance", "侧入口", "#ff5c5c"),
    ("egg-nests", "蛋巢", "#ffe9b0"),
    ("key-rooms-gold", "金钥匙房", "#ffc83d"),
    ("key-rooms-purple", "紫钥匙房", "#b892ff"),
    ("key-rooms-blue", "蓝钥匙房", "#4ec3ff"),
    ("s2-rare-chests", "稀有宝箱", "#ffb02e"),
    ("s2-chests", "宝箱", "#c98a5a"),
    ("s2-loot-piles", "可挖掘物", "#4ddb7a"),
    ("s2-pots", "可破坏陶罐", "#7ee3c0"),
    ("s2-alphas", "区域首领", "#ff5a5a"),
    ("s2-omegas", "欧米伽首领", "#b892ff"),
    ("s2-tide-altars", "海潮珠祭坛", "#c07cff"),
    ("s2-malevsera", "幽黯魔海蝶", "#ff3fa0"),
    ("timed-challenges", "限时挑战", "#8fdcff"),
]

LAYER_CATEGORY = {
    "sanctum_door_main": "entrance",
    "sanctum_door_side": "side-entrance",
    "sanctum_nest": "egg-nests",
    "sanctum_rare_chest": "s2-rare-chests",
    "sanctum_chest": "s2-chests",
    "sanctum_loot_pile": "s2-loot-piles",
    "sanctum_pot": "s2-pots",
    "sanctum_alpha": "s2-alphas",
    "sanctum_omega": "s2-omegas",
    "sanctum_tide_altar": "s2-tide-altars",
    "sanctum_malevsera": "s2-malevsera",
    "sanctum_challenge": "timed-challenges",
}

KEY_ROOMS = {
    "Gold Key Room": ("key-rooms-gold", "Gold Key Rooms"),
    "Purple Key Room": ("key-rooms-purple", "Purple Key Rooms"),
    "Blue Key Room": ("key-rooms-blue", "Blue Key Rooms"),
}

# English source names -> names used by the main atlas (Wikily naming where the
# same item already exists, otherwise the preview translation).
NAME_MAIN = {
    "Lost Sanctum Main Entrance": "入口",
    "Lost Sanctum Side Entrance": "Side Entrance",
    "Egg Nest": "蛋巢-掉蛋",
    "Limited-Time Challenge": "限时挑战",
    "Tide Pearl Altar": "海潮珠祭坛",
    "Umbral Malevsera": "幽黯魔海蝶",
    "Umbral Omega Stellarys": "幽黯欧米伽首领",
    "Raye Turbo Alpha": "雷伊涡轮 Alpha",
    "Alpha Bouldus": "Alpha Bouldus",
    "Deluxe Ruins Chest": "豪华遗迹箱",
    "Legendary Sarcophagus": "金色石棺",
    "Ornate Iron Chest": "华丽铁箱",
    "Ornate Stone Sarcophagus": "华丽石棺",
    "Crystal-Crusted Coffin": "晶簇棺椁",
    "Gleamstone": "光耀石",
    "Treasure Globe": "珍宝球",
    "Simple Relic Chest": "朴素遗迹箱",
    "Exquisite Relic Chest": "精致遗迹箱",
    "Helmut Cache": "Helmut Cache",
    "Worn Wooden Chest": "陈旧木箱",
    "Simple Iron Chest": "朴素铁箱",
    "Ornate Wooden Chest": "华丽木箱",
    "Simple Stone Sarcophagus": "朴素石棺",
    "Disc Chest": "圆盘箱子",
    "Ornate Clay Pot": "华丽陶土罐子",
    "Ornate Clay Vat": "华丽陶土缸",
    "Simple Clay Pot": "朴素陶土罐子",
    "Clutter Pile": "杂物堆",
    "Ore Cluster": "矿石簇",
    "Fossil Pile": "化石堆",
    "Wild Hiding Spot": "野外隐匿点",
    "Hollow Stump": "空树桩",
}

# New marker artwork (already downloaded from aniimoguide) copied into the
# main atlas.  file name in data/icons -> source icon in preview/data/icons.
ICON_IMPORTS = {
    "s2-rare-chests.webp": ("UI_Icon_MarkPoint_TreasureChest.webp", "稀有宝箱"),
    "s2-chests.webp": ("UI_Icon_MarkPoint_Chest.webp", "宝箱"),
    "s2-loot-piles.webp": ("idyll-disc-Dig.webp", "可挖掘物"),
    "s2-pots.webp": ("idyll-disc-BreakablePot.webp", "可破坏陶罐"),
    "s2-alphas.webp": ("UI_Icon_MarkFilter_Chief.webp", "区域首领"),
    "s2-omegas.webp": ("UI_Icon_MarkFilter_Boss.webp", "欧米伽首领"),
    "s2-tide-altars.webp": ("Img_Map_Mark_GrabEgg_Poi_Icon_Crystal.webp", "海潮珠祭坛"),
    "s2-malevsera.webp": ("UI_Icon_Map_Enemy.webp", "幽黯魔海蝶"),
}

COLLECTION_NAMES = {
    61: "失落地宫61",
    62: "失落地宫62",
    **{n: f"晶矿洞{n}" for n in range(71, 81)},
}


def map_name(number: int, fallback: str) -> str:
    return COLLECTION_NAMES.get(number, fallback)


def convert(number: int) -> tuple[dict, dict]:
    raw = json.loads((SRC / f"{number}.json").read_text(encoding="utf-8"))
    width, height = int(raw["width"]), int(raw["height"])
    map_id = f"sanctum-{number}"

    points = []
    used = set()
    for marker in raw["markers"]:
        layer = marker["l"]
        source_name = marker.get("n") or ""
        if layer == "sanctum_key_room":
            if source_name not in KEY_ROOMS:
                raise ValueError(f"{map_id}: unknown key room name {source_name!r}")
            category, name = KEY_ROOMS[source_name]
        else:
            category = LAYER_CATEGORY.get(layer)
            if not category:
                raise ValueError(f"{map_id}: unmapped layer {layer!r}")
            name = NAME_MAIN.get(source_name, source_name)
        used.add(category)
        points.append({
            "x": round(float(marker["x"]) * width, 1),
            "y": round(float(marker["y"]) * height, 1),
            "name": name,
            "category": category,
        })

    categories = [
        {"id": cid, "name": cname, "color": color}
        for cid, cname, color in CATEGORY_DEFS
        if cid in used
    ]
    doc = {
        "id": map_id,
        "name": map_name(number, raw.get("name") or map_id),
        "width": width,
        "height": height,
        "image": f"/data/{map_id}.webp",
        "source": raw.get("source") or f"https://aniimoguide.com/interactive-map/egg-heist?sanctum={number}",
        "points": points,
        "categories": categories,
    }
    entry = {
        "id": map_id,
        "name": doc["name"],
        "width": width,
        "height": height,
        "image": doc["image"],
        "source": doc["source"],
    }
    return doc, entry


def import_icons() -> None:
    manifest_path = ICONS / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cats = manifest.setdefault("categories", {})
    for new_name, (source_name, label) in ICON_IMPORTS.items():
        source = PREVIEW_ICONS / source_name
        if not source.is_file() or source.stat().st_size < 100:
            raise FileNotFoundError(f"missing icon source: {source}")
        target = ICONS / new_name
        shutil.copy2(source, target)
        category_id = new_name.rsplit(".", 1)[0]
        cats[category_id] = {
            "source": f"https://aniimoguide.com/images/map/icons/{source_name}",
            "page": "https://aniimoguide.com/interactive-map/egg-heist",
            "name": label,
            "file": f"/data/icons/{new_name}",
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    catalog_path = DATA / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    new_ids = {f"sanctum-{n}" for n in LAYOUT_NUMBERS}
    catalog = [m for m in catalog if m["id"] not in new_ids]

    total_points = 0
    new_entries = []
    for number in LAYOUT_NUMBERS:
        doc, entry = convert(number)
        (DATA / f"{entry['id']}.json").write_text(
            json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        image_src = SRC / f"{number}.webp"
        header = image_src.read_bytes()[:12]
        if header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            raise ValueError(f"invalid source image: {image_src}")
        shutil.copy2(image_src, DATA / f"{entry['id']}.webp")
        new_entries.append(entry)
        total_points += len(doc["points"])
        layer_counts: dict[str, int] = {}
        for p in doc["points"]:
            layer_counts[p["category"]] = layer_counts.get(p["category"], 0) + 1
        summary = " ".join(f"{cid}={n}" for cid, n in layer_counts.items())
        print(f"{entry['id']} {entry['name']}: {len(doc['points'])} points | {summary}")

    catalog.extend(new_entries)
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False) + "\n", encoding="utf-8")
    import_icons()
    print(f"catalog entries={len(catalog)} new points={total_points} icons={len(ICON_IMPORTS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
