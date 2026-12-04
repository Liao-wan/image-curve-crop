"""画布视图变换（缩放 / 平移）。

只负责「原图坐标 <-> 屏幕坐标」的换算，不保存任何标注数据，
因此缩放、平移、窗口变化都不会影响保存的原图像素坐标。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["ViewTransform"]


@dataclass
class ViewTransform:
    scale: float = 1.0
    ox: float = 0.0
    oy: float = 0.0

    def copy(self) -> "ViewTransform":
        return ViewTransform(self.scale, self.ox, self.oy)

    # -- 坐标换算 ---------------------------------------------------------- #
    def image_to_screen(self, x, y=None):
        if y is None:
            x, y = x
        return (float(x) * self.scale + self.ox, float(y) * self.scale + self.oy)

    def screen_to_image(self, x, y=None):
        if y is None:
            x, y = x
        return ((float(x) - self.ox) / self.scale, (float(y) - self.oy) / self.scale)

    def image_to_screen_many(self, points):
        return [(float(px) * self.scale + self.ox, float(py) * self.scale + self.oy) for px, py in points]

    # -- 视图操作 ---------------------------------------------------------- #
    def fit(self, view_w: float, view_h: float, image_w: float, image_h: float,
            margin: float = 8.0, allow_upscale: bool = False) -> "ViewTransform":
        view_w = max(1.0, float(view_w))
        view_h = max(1.0, float(view_h))
        image_w = max(1.0, float(image_w))
        image_h = max(1.0, float(image_h))
        avail_w = max(1.0, view_w - 2 * margin)
        avail_h = max(1.0, view_h - 2 * margin)
        scale = min(avail_w / image_w, avail_h / image_h)
        if not allow_upscale:
            scale = min(scale, 1.0)
        scale = max(scale, 1e-6)
        self.scale = scale
        self.ox = (view_w - image_w * scale) / 2.0
        self.oy = (view_h - image_h * scale) / 2.0
        return self

    def zoom_at(self, sx: float, sy: float, factor: float,
                min_scale: float = 0.02, max_scale: float = 64.0) -> "ViewTransform":
        new_scale = min(max(self.scale * float(factor), min_scale), max_scale)
        factor = new_scale / self.scale
        self.ox = float(sx) - (float(sx) - self.ox) * factor
        self.oy = float(sy) - (float(sy) - self.oy) * factor
        self.scale = new_scale
        return self

    def pan_pixels(self, dx: float, dy: float) -> "ViewTransform":
        self.ox += float(dx)
        self.oy += float(dy)
        return self

    def visible_image_rect(self, view_w: float, view_h: float):
        x0, y0 = self.screen_to_image(0.0, 0.0)
        x1, y1 = self.screen_to_image(float(view_w), float(view_h))
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
