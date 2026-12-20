#!/usr/bin/env python3
"""本地地图预览服务（仅 Python 标准库，无第三方依赖）。

用法：
    python preview/server.py                # 默认 http://127.0.0.1:8765 并自动打开浏览器
    python preview/server.py --port 9000    # 指定端口
    python preview/server.py --no-open      # 不自动打开浏览器
    python preview/server.py --check        # 只校验数据完整性，不启动服务
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
REPO_DATA = ROOT.parent / "data"
REPO_DATA_PREFIX = "/repo-data/"


class PreviewHandler(SimpleHTTPRequestHandler):
    """静态文件服务；/repo-data/* 映射到仓库根目录 data/（S1 旧图底图直接复用，不复制一份）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):  # 保持终端清爽，只在出错时打印
        if fmt.startswith("4") or fmt.startswith("5"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def translate_path(self, path):
        parsed = urlparse(path)
        clean = unquote(parsed.path)
        if clean in ("", "/", "/index.html"):
            return str(ROOT / "web" / "index.html")
        if clean.startswith(REPO_DATA_PREFIX):
            rel = clean[len(REPO_DATA_PREFIX):].replace("/", os.sep)
            target = (REPO_DATA / rel).resolve()
            try:
                target.relative_to(REPO_DATA.resolve())
            except ValueError:
                return str(ROOT / "__forbidden__")
            return str(target)
        return super().translate_path(path)

    def end_headers(self):
        if self.path.split("?", 1)[0].endswith(".json"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()


def _iter_maps(catalog):
    for group in catalog.get("groups", []):
        for i, m in enumerate(group.get("maps", [])):
            yield group, i, m


def _asset_path(rel: str) -> Path:
    """数据里的相对资源路径 → 磁盘路径；repo-data/ 前缀指向仓库根 data/。"""
    if rel.startswith("repo-data/"):
        return REPO_DATA / rel[len("repo-data/"):]
    return ROOT / rel


def check_data() -> bool:
    """校验 catalog 指向的 JSON / 图片是否齐全，并核对标记数。"""
    catalog_path = ROOT / "data" / "catalog.json"
    if not catalog_path.exists():
        print(f"[FAIL] 缺少 {catalog_path}")
        return False
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    ok = True
    total = 0
    for group, _, entry in _iter_maps(catalog):
        total += 1
        data_path = ROOT / entry["data"]
        image_path = ROOT / entry["image"] if not entry["image"].startswith("repo-data/") else REPO_DATA / entry["image"][len("repo-data/"):]
        if not data_path.exists():
            print(f"[FAIL] 缺少数据 {entry['data']}")
            ok = False
            continue
        if not image_path.exists():
            print(f"[FAIL] 缺少底图 {entry['image']}")
            ok = False
        data = json.loads(data_path.read_text(encoding="utf-8"))
        n = len(data.get("markers", []))
        if n != entry.get("count"):
            print(f"[WARN] {entry['id']} 标记数不一致：catalog={entry.get('count')} data={n}")
            ok = False
        missing_icons = []
        for layer in data.get("layers", {}).values():
            icon = layer.get("icon")
            if icon and not _asset_path(icon).exists():
                missing_icons.append(icon)
        for mk in data.get("markers", []):
            icon = mk.get("icon")
            if icon and not _asset_path(icon).exists():
                missing_icons.append(icon)
        if missing_icons:
            print(f"[WARN] {entry['id']} 缺少图标：{sorted(set(missing_icons))}")
    print(f"共检查 {total} 张地图，结果：{'通过' if ok else '存在问题'}")
    return ok


def pick_server(host: str, port: int, attempts: int = 20):
    last_err = None
    for p in range(port, port + attempts):
        try:
            return ThreadingHTTPServer((host, p), PreviewHandler), p
        except OSError as exc:
            last_err = exc
    raise SystemExit(f"端口 {port}~{port + attempts - 1} 均不可用：{last_err}")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="伊莫抢蛋地图库本地预览服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="端口（被占用时自动向后寻找）")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--check", action="store_true", help="只校验数据完整性后退出")
    args = parser.parse_args(argv)

    if args.check:
        return 0 if check_data() else 1

    httpd, port = pick_server(args.host, args.port)
    url = f"http://{args.host}:{port}/"
    print("伊莫 · 抢蛋大作战地图预览")
    print(f"  地址：{url}")
    print("  操作：←/→ 切换地图，滚轮缩放，按住拖动平移，右侧勾选显示/隐藏标记")
    print("  按 Ctrl+C 停止服务")
    if not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
