"""生成演示图片，便于快速试用。

用法：
    python tools/make_demo_images.py --count 6 --out demo_images
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def make_wall_image(width: int, height: int, seed: int) -> np.ndarray:
    """构造一张带裂缝状亮线的合成墙面图片。"""
    rng = np.random.default_rng(seed)
    base = np.zeros((height, width, 3), dtype=np.float32)
    yy, xx = np.mgrid[0:height, 0:width]
    noise = rng.normal(0, 6, size=(height, width, 1))
    tone = 168 + 26 * np.sin(xx / 220.0) + 18 * np.cos(yy / 180.0)
    base += tone[:, :, None]
    base += noise
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    img = img.filter(ImageFilter.GaussianBlur(1.2))

    draw = ImageDraw.Draw(img)
    # 一条主裂缝：随机游走
    x = width * (0.15 + 0.1 * rng.random())
    y = height * 0.12
    pts = [(x, y)]
    steps = 90 + int(rng.integers(0, 60))
    for _ in range(steps):
        x += float(rng.normal(6, 5))
        y += float(rng.normal(14, 6))
        x = float(np.clip(x, 12, width - 12))
        y = float(np.clip(y, 12, height - 12))
        pts.append((x, y))
    for width_px, color in ((7, (60, 58, 55)), (3, (32, 30, 28))):
        draw.line(pts, fill=color, width=width_px, joint="curve")
    # 一条较短的支裂缝
    bx = float(rng.uniform(width * 0.35, width * 0.75))
    by = float(rng.uniform(height * 0.4, height * 0.8))
    branch = [(bx, by)]
    for _ in range(40):
        bx += float(rng.normal(10, 6))
        by += float(rng.normal(-9, 5))
        branch.append((float(np.clip(bx, 8, width - 8)), float(np.clip(by, 8, height - 8))))
    draw.line(branch, fill=(48, 46, 44), width=4, joint="curve")
    return np.asarray(img.convert("RGB"))


def main() -> int:
    parser = argparse.ArgumentParser(description="生成演示图片")
    parser.add_argument("--count", type=int, default=6)
    parser.add_argument("--out", default="demo_images")
    parser.add_argument("--width", type=int, default=2000)
    parser.add_argument("--height", type=int, default=1500)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for i in range(1, args.count + 1):
        size = (args.width, args.height) if i % 3 else (args.width // 3, args.height // 3)
        arr = make_wall_image(size[0], size[1], seed=i)
        path = out / ("示例%02d.jpg" % i)
        Image.fromarray(arr).save(path, quality=92)
        print("已生成", path)
    print("完成：%d 张图片 -> %s" % (args.count, out.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
