"""Local-only archive of frames that could not be matched to a known map.

When map identification (full map or minimap tracking) ends in "unknown" or
"uncertain", a throttled, de-duplicated JPEG of the frame and a JSONL record of
the recognition result are written under user-data/match-failures/.  Nothing
is uploaded; the folder can be inspected directly or exported as a ZIP from
the web UI.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np


class FailureCaptures:
    LIMIT = 300
    MAX_BYTES = 200_000_000
    # Full-map failures are the primary target; minimap misses can be frequent
    # while walking, so keep them at a longer interval.
    THROTTLE = {"full": 3.0, "minimap": 10.0}
    SIMILARITY = 0.035
    RECENT_FRAMES = 12
    # Expected pre-calibration messages are not recognition failures.
    SKIP_REASONS = (
        "画面信息不足",
        "请先打开大地图确认本局地图",
        "请打开大地图校准角色起点",
        "请先确认地图",
    )

    def __init__(self, root: Path):
        self.root = Path(root)
        self.folder = self.root / "user-data" / "match-failures"
        self.index = self.folder / "index.jsonl"
        self.lock = threading.RLock()
        self.disabled = os.environ.get("ANIIMO_NO_FAILURE_CAPTURE") == "1"
        self.last_saved = {"full": 0.0, "minimap": 0.0}
        self.recent: dict[str, list[np.ndarray]] = {"full": [], "minimap": []}
        self._load_recent()

    def _entries(self) -> list[dict]:
        if not self.index.is_file():
            return []
        rows = []
        try:
            for line in self.index.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
        except OSError:
            pass
        return rows

    def _load_recent(self) -> None:
        if not self.folder.is_dir():
            return
        for row in self._entries()[-self.RECENT_FRAMES * 2:]:
            kind = row.get("kind")
            if kind not in self.last_saved:
                continue
            try:
                mtime = (self.folder / str(row.get("file", ""))).stat().st_mtime
            except OSError:
                continue
            monotonic_now = time.time() - time.monotonic()
            self.last_saved[kind] = max(self.last_saved[kind], max(0.0, mtime - monotonic_now))

    @staticmethod
    def _signature(image: np.ndarray) -> np.ndarray | None:
        try:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
            small = cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA)
            return small.astype(np.float32) / 255.0
        except Exception:
            return None

    def capture(self, image: np.ndarray, answer: dict, meta: dict | None = None) -> str | None:
        """Save a failed frame if it is new enough; returns the saved file name."""
        if self.disabled or image is None or not isinstance(answer, dict) or not image.size:
            return None
        if answer.get("status") not in ("unknown", "uncertain") or answer.get("error"):
            return None
        reason = str(answer.get("reason") or "")
        if any(text in reason for text in self.SKIP_REASONS):
            return None
        meta = dict(meta or {})
        method = answer.get("method") or ("minimap" if meta.get("request") == "minimap" else "full")
        kind = "minimap" if method == "minimap" else "full"
        if kind == "minimap" and not meta.get("tracking_id"):
            return None
        if time.monotonic() - self.last_saved[kind] < self.THROTTLE[kind]:
            return None
        signature = self._signature(image)
        if signature is None:
            return None
        if any(float(np.mean(np.abs(signature - old))) < self.SIMILARITY for old in self.recent[kind]):
            return None
        with self.lock:
            if time.monotonic() - self.last_saved[kind] < self.THROTTLE[kind]:
                return None
            if any(float(np.mean(np.abs(signature - old))) < self.SIMILARITY for old in self.recent[kind]):
                return None
            ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            if not ok:
                return None
            stamp = datetime.now()
            name = stamp.strftime("%Y%m%d-%H%M%S-%f")[:-3] + "-" + kind + ".jpg"
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_bytes(buffer.tobytes())
            row = {
                "time": stamp.isoformat(timespec="seconds"),
                "file": name,
                "kind": kind,
                "method": method,
                "status": answer.get("status"),
                "reason": reason,
                "width": int(image.shape[1]),
                "height": int(image.shape[0]),
            }
            for key in ("request", "source", "tracking_id", "processing_ms"):
                if meta.get(key) is not None:
                    row[key] = meta[key]
            candidates = []
            for item in (answer.get("candidates") or [])[:3]:
                if not isinstance(item, dict):
                    continue
                candidates.append({
                    k: item[k]
                    for k in ("id", "name", "score", "inliers", "inlier_ratio", "residual", "coverage", "method", "edge_fit", "angle")
                    if k in item
                })
            if candidates:
                row["candidates"] = candidates
            with self.index.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.recent[kind].append(signature)
            self.recent[kind] = self.recent[kind][-self.RECENT_FRAMES:]
            self.last_saved[kind] = time.monotonic()
            self._prune()
            return name

    def _prune(self) -> None:
        try:
            files = sorted(self.folder.glob("*.jpg"))
        except OSError:
            return
        total = sum(f.stat().st_size for f in files)
        while files and (len(files) > self.LIMIT or total > self.MAX_BYTES):
            old = files.pop(0)
            try:
                total -= old.stat().st_size
                old.unlink()
            except OSError:
                pass

    def summary(self) -> dict:
        with self.lock:
            files = sorted(self.folder.glob("*.jpg")) if self.folder.is_dir() else []
            names = {f.name for f in files}
            rows = [r for r in self._entries() if r.get("file") in names]
            return {
                "enabled": not self.disabled,
                "count": len(files),
                "bytes": sum(f.stat().st_size for f in files),
                "limit": self.LIMIT,
                "folder": "user-data/match-failures",
                "latest": rows[-1] if rows else None,
                "recent": rows[-5:],
            }

    def export(self) -> bytes:
        with self.lock:
            files = sorted(self.folder.glob("*.jpg")) if self.folder.is_dir() else []
            if not files:
                raise ValueError("还没有保存的问题画面")
            names = {f.name for f in files}
            rows = [r for r in self._entries() if r.get("file") in names]
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                for file in files:
                    archive.write(file, "images/" + file.name)
                archive.writestr(
                    "index.json",
                    json.dumps({"schema": 1, "exported": datetime.now().isoformat(timespec="seconds"), "records": rows}, ensure_ascii=False, indent=2),
                )
                archive.writestr(
                    "说明.txt",
                    (
                        "伊莫地图助手 · 匹配失败画面\n\n"
                        "full：大地图识别未确认时保存的原始画面（native 为本地采集，browser 为导入截图/网页画面）。\n"
                        "minimap：小地图追踪未确认时保存的画面（browser 来源为小地图裁剪图）。\n"
                        "index.json 记录每张图对应的时间、识别状态、原因与候选地图得分，可直接用于离线复现。\n"
                        "文件仅保存在本机 user-data/match-failures/，未上传。\n"
                    ).encode("utf-8-sig"),
                )
            return output.getvalue()
