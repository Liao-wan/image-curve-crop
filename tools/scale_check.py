"""规模验证：扫描 1000 张图片的时间与内存占用（只加载当前原图）。

用法：
    python tools/scale_check.py [--count 1000] [--size 1200x900]
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def rss_mb() -> float:
    try:
        import psutil

        return psutil.Process().memory_info().rss / 1048576.0
    except ImportError:
        return float("nan")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--size", default="1200x900")
    parser.add_argument("--folder", default=None)
    args = parser.parse_args()
    width, height = (int(v) for v in args.size.lower().split("x"))

    from curve_crop.geometry import Curve
    from curve_crop.imaging import list_images, load_image
    from curve_crop.planner import plan_curve
    from curve_crop.project import build_entries

    folder = Path(args.folder) if args.folder else Path(tempfile.gettempdir()) / "curve_crop_scale"
    folder.mkdir(parents=True, exist_ok=True)
    if len(list(folder.glob("*.jpg"))) < args.count:
        arr = np.zeros((height, width, 3), np.uint8)
        arr[:, :, 0] = np.arange(width, dtype=np.uint8)[None, :]
        arr[:, :, 1] = np.arange(height, dtype=np.uint8)[:, None]
        t0 = time.time()
        for i in range(1, args.count + 1):
            Image.fromarray(arr).save(folder / ("img%d.jpg" % i), quality=80)
        print("生成 %d 张 %dx%d 图片耗时 %.1fs" % (args.count, width, height, time.time() - t0))

    print("扫描前内存 %.1f MB" % rss_mb())
    t0 = time.time()
    paths = list_images(folder)
    t1 = time.time()
    entries = build_entries(folder, out_dir=folder / "裁切结果_1024")
    t2 = time.time()
    print("列目录 %d 个文件 %.2fs；元数据+指纹 %.2fs（%.2f ms/张）"
          % (len(paths), t1 - t0, t2 - t1, (t2 - t1) * 1000 / max(1, len(entries))))
    print("扫描后内存 %.1f MB（只保存元数据，不载入原图）" % rss_mb())
    print("自然排序：%s, %s, ... %s" % (entries[0].name, entries[1].name, entries[-1].name))
    array = load_image(entries[0].path(folder))
    print("载入单张原图 %.1f MB %s，当前内存 %.1f MB"
          % (array.nbytes / 1048576.0, array.shape, rss_mb()))
    curve = Curve([(100.0, height / 2), (width - 100.0, height / 2)])
    t0 = time.time()
    plan = plan_curve(curve, width, height)
    print("规划 %.0f 像素曲线：%d 个裁切框，耗时 %.3fs"
          % (curve.length, len(plan.boxes), time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
