"""裁切规划：用尽量少的 1024x1024 轴对齐正方形覆盖整条曲线。

核心思路
--------
1. 曲线按弧长参数化，候选裁切中心 = 曲线上的点（保证中心落在曲线上）。
2. 每个候选中心对应一个固定尺寸的轴对齐正方形，用 Liang-Barsky 精确计算
   该正方形实际覆盖的连续弧段（曲线离开后又返回不会被误判为覆盖）。
3. 用经典「最少区间覆盖」贪心：从当前已覆盖前沿出发，选择能把覆盖推进得
   最远的候选框；并列时依次比较：回退重复弧长 -> 面积重叠 -> 中心偏差。
4. 在粗采样得到的解附近进行细采样（分辨率提升 8 倍）再跑一次贪心，
   保证覆盖边界附近的精度，且裁切框数量不会变多。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .geometry import (
    Curve,
    interval_start_at,
    interval_union_length,
    merge_intervals,
    multi_cover_intervals,
    reach_from,
    subtract_intervals,
)

__all__ = [
    "DEFAULT_BOX_SIZE",
    "CropBox",
    "CurvePlan",
    "ImagePlan",
    "make_box_at",
    "plan_curve",
    "summarize_curve",
    "plan_image",
    "clamp_box_start",
]

DEFAULT_BOX_SIZE = 1024

# 贪心推进的最小增益（弧长像素），仅用于数值保护
_GAIN_EPS = 1e-6
# 判定「并列」的弧长容差
_TIE_REACH = 0.25


def clamp_box_start(value: int, extent: int, size: int, allow_out_of_bounds: bool = False) -> int:
    """把正方形左上角夹到合法范围。

    - allow_out_of_bounds=False（默认，裁切框不得超出原图）
        * extent >= size：必须完整落在原图内，即 [0, extent - size]
        * extent <  size：原图比裁切框小，允许越界（导出时镜像补齐），
          但限制在 [extent - size, 0] 内，保证整幅原图都被包含。
    - allow_out_of_bounds=True：不做限制，越界部分导出时镜像补齐，
      这样裁切中心可以严格落在曲线上。
    """
    if allow_out_of_bounds:
        return int(value)
    if extent >= size:
        return int(min(max(value, 0), extent - size))
    return int(min(max(value, extent - size), 0))


@dataclass
class CropBox:
    """一个裁切框（轴对齐正方形）。"""

    x0: int
    y0: int
    size: int = DEFAULT_BOX_SIZE
    curve_index: int = 0
    center: tuple = (0.0, 0.0)          # 规划时使用的曲线上的中心点（浮点）
    intervals: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    new_interval: tuple = None          # 相对此前已覆盖部分新增的连续弧段
    center_to_curve: float = 0.0        # 实际中心到曲线的距离（越小越"中心落在曲线上"）

    # -- 几何属性 ---------------------------------------------------------- #
    @property
    def x1(self) -> int:
        return self.x0 + self.size

    @property
    def y1(self) -> int:
        return self.y0 + self.size

    @property
    def actual_center(self):
        return (self.x0 + self.size / 2.0, self.y0 + self.size / 2.0)

    @property
    def center_error(self) -> float:
        """实际中心与"规划中心（曲线上的点）"的偏差，主要来自像素取整与边界夹取。"""
        ax, ay = self.actual_center
        return math.hypot(ax - float(self.center[0]), ay - float(self.center[1]))

    @property
    def clamped(self) -> bool:
        """实际中心明显偏离曲线上的规划中心（通常是图片边界夹取导致）。"""
        return self.center_error > 0.75

    @property
    def area(self) -> float:
        return float(self.size) * float(self.size)

    def rect(self):
        return (self.x0, self.y0, self.x0 + self.size, self.y0 + self.size)

    def covered_length(self) -> float:
        return interval_union_length(self.intervals)

    def overlaps_area(self, other) -> float:
        w = min(self.x1, other.x1) - max(self.x0, other.x0)
        h = min(self.y1, other.y1) - max(self.y0, other.y0)
        if w <= 0 or h <= 0:
            return 0.0
        return float(w) * float(h)

    # -- 序列化 ------------------------------------------------------------ #
    def to_dict(self) -> dict:
        return {
            "x0": int(self.x0),
            "y0": int(self.y0),
            "size": int(self.size),
            "curve": int(self.curve_index) + 1,
            "center": [round(float(self.center[0]), 3), round(float(self.center[1]), 3)],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CropBox":
        size = int(d.get("size", DEFAULT_BOX_SIZE))
        center = d.get("center") or [d["x0"] + size / 2.0, d["y0"] + size / 2.0]
        return cls(
            x0=int(d["x0"]),
            y0=int(d["y0"]),
            size=size,
            curve_index=int(d.get("curve", 1)) - 1,
            center=(float(center[0]), float(center[1])),
        )

    def copy(self) -> "CropBox":
        return CropBox(
            x0=int(self.x0),
            y0=int(self.y0),
            size=int(self.size),
            curve_index=int(self.curve_index),
            center=(float(self.center[0]), float(self.center[1])),
            intervals=np.array(self.intervals, dtype=np.float64, copy=True),
            new_interval=self.new_interval,
        )


@dataclass
class CurvePlan:
    """一条曲线的规划结果。"""

    curve_index: int
    curve_length: float
    boxes: list = field(default_factory=list)
    covered: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    gaps: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    overlaps: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    total_area_overlap: float = 0.0

    @property
    def ok(self) -> bool:
        return len(self.gaps) == 0

    @property
    def gap_length(self) -> float:
        return interval_union_length(self.gaps)

    @property
    def overlap_length(self) -> float:
        return interval_union_length(self.overlaps)


@dataclass
class ImagePlan:
    """一张图片的规划结果。"""

    image_size: tuple
    box_size: int
    plans: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def boxes(self) -> list:
        out = []
        for p in self.plans:
            out.extend(p.boxes)
        return out

    @property
    def ok(self) -> bool:
        return all(p.ok for p in self.plans)

    @property
    def gaps(self):
        out = []
        for p in self.plans:
            for s, e in p.gaps:
                out.append((p.curve_index, float(s), float(e)))
        return out


# --------------------------------------------------------------------------- #
# 候选框
# --------------------------------------------------------------------------- #
def make_box_at(curve: Curve, s: float, image_w: int, image_h: int, size: int = DEFAULT_BOX_SIZE,
                allow_out_of_bounds: bool = False) -> CropBox:
    """构造中心位于曲线弧长 s 处、并夹到合法范围的正方形裁切框。"""
    cx, cy = curve.point_at(s)
    x0 = clamp_box_start(int(math.floor(cx - size / 2.0 + 0.5)), int(image_w), size, allow_out_of_bounds)
    y0 = clamp_box_start(int(math.floor(cy - size / 2.0 + 0.5)), int(image_h), size, allow_out_of_bounds)
    box = CropBox(x0=x0, y0=y0, size=int(size), curve_index=curve.index, center=(cx, cy))
    box.intervals = curve.rect_intervals(x0, y0, x0 + size, y0 + size)
    return box


def _candidate_positions(length: float, max_candidates: int):
    if length <= 0:
        return np.array([0.0])
    step = length / float(max(1, max_candidates))
    step = min(max(step, 0.5), 16.0)
    n = int(math.floor(length / step))
    ss = np.arange(n + 1, dtype=np.float64) * step
    ss = ss[ss <= length]
    if len(ss) == 0 or ss[-1] < length - 1e-9:
        ss = np.append(ss, length)
    return ss


def _build_candidates(curve: Curve, positions, image_w: int, image_h: int, size: int, extra=None,
                      allow_out_of_bounds: bool = False):
    """按 (x0, y0) 去重后返回候选框列表。"""
    seen = {}
    order = []
    if extra:
        for b in extra:
            key = (b.x0, b.y0)
            if key not in seen:
                seen[key] = b
                order.append(key)
    for s in np.atleast_1d(np.asarray(positions, dtype=np.float64)):
        cx, cy = curve.point_at(float(s))
        x0 = clamp_box_start(int(math.floor(cx - size / 2.0 + 0.5)), int(image_w), size, allow_out_of_bounds)
        y0 = clamp_box_start(int(math.floor(cy - size / 2.0 + 0.5)), int(image_h), size, allow_out_of_bounds)
        key = (x0, y0)
        if key in seen:
            continue
        box = CropBox(x0=x0, y0=y0, size=int(size), curve_index=curve.index, center=(cx, cy))
        box.intervals = curve.rect_intervals(x0, y0, x0 + size, y0 + size)
        seen[key] = box
        order.append(key)
    return [seen[k] for k in order]


def _area_overlap_with(box: CropBox, chosen) -> float:
    total = 0.0
    for b in chosen:
        total += box.overlaps_area(b)
    return total


def _greedy(candidates, length: float, tol: float, gain_eps: float = _GAIN_EPS, box_at=None):
    """最少区间覆盖贪心。

    - 每一步在所有候选中选取「能覆盖当前前沿、且把覆盖推进得最远」的框；
      并列时依次比较：回退重复弧长 -> 与已选框的面积重叠 -> 中心偏差。
    - box_at(s) 用于兜底：当候选集中没有框能覆盖前沿时，直接用前沿处的框继续推进，
      保证不会因为采样过粗而留下假的未覆盖区段。
    返回 [(box, e_prev, reach), ...]。
    """
    chosen = []
    chosen_boxes = []
    frontier = 0.0
    guard = 0
    max_steps = max(64, int(length / 1.0) + 16)
    while frontier < length - tol and guard < max_steps:
        guard += 1
        best_reach = None
        for box in candidates:
            r = reach_from(box.intervals, frontier, tol)
            if r is None:
                continue
            if best_reach is None or r > best_reach:
                best_reach = r
        if best_reach is None or best_reach <= frontier + gain_eps:
            # 兜底：直接在前沿处构造一个框
            if box_at is None:
                break
            rescue = box_at(frontier)
            r = reach_from(rescue.intervals, frontier, tol)
            if r is None or r <= frontier + gain_eps:
                break
            r = float(r)
            chosen.append((rescue.copy(), frontier, r))
            chosen_boxes.append(rescue.copy())
            frontier = r
            continue
        best = None
        for box in candidates:
            r = reach_from(box.intervals, frontier, tol)
            if r is None or r < best_reach - _TIE_REACH:
                continue
            start = interval_start_at(box.intervals, frontier, tol)
            back = max(0.0, frontier - float(start if start is not None else frontier))
            score = (
                -round(back, 6),
                -round(_area_overlap_with(box, chosen_boxes), 3),
                -round(box.center_error, 6),
                r,
            )
            if best is None or score > best[0]:
                best = (score, box, r)
        _, box, reach = best
        copied = box.copy()
        chosen.append((copied, frontier, float(reach)))
        chosen_boxes.append(copied)
        frontier = float(reach)
    return chosen


def _refine_candidates(curve: Curve, chosen, positions, step: float, image_w, image_h, size,
                      allow_out_of_bounds: bool = False):
    """在已选解附近生成更细的候选中心。"""
    fine = []
    for box, _e, _r in chosen:
        s0, _ = curve.project(box.center)
        lo = max(0.0, s0 - step)
        hi = min(curve.length, s0 + step)
        if hi <= lo:
            continue
        sub_step = max(step / 8.0, 0.05)
        n = max(2, int(math.ceil((hi - lo) / sub_step)) + 1)
        fine.extend(np.linspace(lo, hi, n))
    if not fine:
        return None
    return _build_candidates(curve, np.asarray(fine), image_w, image_h, size, allow_out_of_bounds=allow_out_of_bounds)


# --------------------------------------------------------------------------- #
# 汇总
# --------------------------------------------------------------------------- #
def summarize_curve(curve: Curve, boxes, tol: float = None) -> CurvePlan:
    """重算每个裁切框的实际覆盖区间、新增区间、未覆盖间隙与重叠区间。"""
    length = curve.length
    if tol is None:
        tol = max(1e-9, length * 1e-9)
    length = float(length)
    frontier = 0.0
    covered = np.zeros((0, 2), dtype=np.float64)
    boxes = list(boxes)
    for box in boxes:
        box.intervals = curve.rect_intervals(*box.rect())
        ax, ay = box.actual_center
        box.center_to_curve = float(curve.distance_to((ax, ay)))
        r = reach_from(box.intervals, frontier, tol)
        box.new_interval = (float(frontier), float(r)) if r is not None else None
        covered = merge_intervals(np.vstack([covered, box.intervals]) if len(covered) else box.intervals, tol)
        if r is not None and r > frontier:
            frontier = float(r)
    if length > 0:
        full = np.array([[0.0, length]], dtype=np.float64)
        gaps = subtract_intervals(full, covered, tol)
    else:
        gaps = np.zeros((0, 2), dtype=np.float64)
    overlaps = multi_cover_intervals([b.intervals for b in boxes], 2, tol)
    area_overlap = 0.0
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            area_overlap += boxes[i].overlaps_area(boxes[j])
    return CurvePlan(
        curve_index=curve.index,
        curve_length=length,
        boxes=boxes,
        covered=covered,
        gaps=gaps,
        overlaps=overlaps,
        total_area_overlap=area_overlap,
    )


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #
def plan_curve(
    curve: Curve,
    image_w: int,
    image_h: int,
    size: int = DEFAULT_BOX_SIZE,
    max_candidates: int = 2400,
    refine: bool = True,
    allow_out_of_bounds: bool = False,
) -> CurvePlan:
    """为一条曲线规划裁切框。"""
    length = float(curve.length)
    tol = max(1e-9, length * 1e-9)
    if curve.is_empty:
        return CurvePlan(curve_index=curve.index, curve_length=0.0)

    # 退化曲线（单点 / 零长度）：一个框
    if length <= 1e-9:
        box = make_box_at(curve, 0.0, image_w, image_h, size, allow_out_of_bounds)
        return summarize_curve(curve, [box], tol)

    # 一个框就能覆盖整条曲线：中心放在弧长中点
    mid_box = make_box_at(curve, length / 2.0, image_w, image_h, size, allow_out_of_bounds)
    if curve.covers_all(mid_box.intervals, tol):
        return summarize_curve(curve, [mid_box], tol)

    # 弧长中点邻域内找一个能覆盖整条曲线、且最接近中点的框
    best_single = None
    for offset in np.linspace(0.0, min(length / 2.0, size), 65):
        for sign in ((1.0, -1.0) if offset > 0 else (1.0,)):
            s = length / 2.0 + sign * float(offset)
            if s < 0.0 or s > length:
                continue
            box = make_box_at(curve, s, image_w, image_h, size, allow_out_of_bounds)
            if curve.covers_all(box.intervals, tol):
                best_single = (abs(s - length / 2.0), box)
                break
        if best_single is not None:
            break
    if best_single is not None:
        return summarize_curve(curve, [best_single[1]], tol)

    positions = _candidate_positions(length, max_candidates)
    candidates = _build_candidates(curve, positions, image_w, image_h, size,
                                   allow_out_of_bounds=allow_out_of_bounds)
    def _box_at(s):
        return make_box_at(curve, s, image_w, image_h, size, allow_out_of_bounds)

    chosen = _greedy(candidates, length, tol, box_at=_box_at)

    if refine and chosen:
        step = float(positions[1] - positions[0]) if len(positions) > 1 else 1.0
        fine = _refine_candidates(curve, chosen, positions, step, image_w, image_h, size,
                                  allow_out_of_bounds=allow_out_of_bounds)
        if fine:
            extra_keys = {(b.x0, b.y0) for b in candidates}
            merged = list(candidates)
            for b in fine:
                if (b.x0, b.y0) not in extra_keys:
                    extra_keys.add((b.x0, b.y0))
                    merged.append(b)
            chosen2 = _greedy(merged, length, tol, box_at=_box_at)
            if len(chosen2) <= len(chosen):
                chosen = chosen2

    boxes = [c[0] for c in chosen]
    return summarize_curve(curve, boxes, tol)


def plan_image(
    curves,
    image_w: int,
    image_h: int,
    size: int = DEFAULT_BOX_SIZE,
    max_candidates: int = 2400,
    refine: bool = True,
    allow_out_of_bounds: bool = False,
    progress=None,
) -> ImagePlan:
    """为一张图片上的所有曲线规划裁切框。"""
    plans = []
    total = len(curves)
    for i, c in enumerate(curves):
        if progress is not None:
            progress(i, total)
        plans.append(plan_curve(c, image_w, image_h, size=size,
                                max_candidates=max_candidates, refine=refine,
                                allow_out_of_bounds=allow_out_of_bounds))
    if progress is not None:
        progress(total, total)
    warnings = []
    seen = {}
    for p in plans:
        for b in p.boxes:
            key = (b.x0, b.y0)
            if key in seen:
                warnings.append(
                    "曲线 %d 与曲线 %d 存在位置相同的裁切框 (%d, %d)，已保留（分别服务于不同曲线）"
                    % (seen[key] + 1, p.curve_index + 1, b.x0, b.y0)
                )
            else:
                seen[key] = p.curve_index
    for p in plans:
        if p.gaps is not None and len(p.gaps):
            warnings.append(
                "曲线 %d 存在未覆盖弧段，共 %.2f 像素" % (p.curve_index + 1, p.gap_length)
            )
        deviating = [b for b in p.boxes if b.center_error > 0.75]
        if deviating:
            warnings.append(
                "曲线 %d 有 %d 个裁切框因图片边界限制，中心与曲线偏差最大 %.1f 像素"
                % (p.curve_index + 1, len(deviating), max(b.center_error for b in deviating))
            )
    return ImagePlan(image_size=(int(image_w), int(image_h)), box_size=int(size),
                     plans=plans, warnings=warnings)
