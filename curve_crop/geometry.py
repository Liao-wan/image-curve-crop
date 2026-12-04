"""几何计算：曲线弧长参数化、矩形裁剪、一维区间运算。

本模块只依赖 numpy，不依赖 Qt，便于单元测试与后台线程使用。
所有坐标均为「EXIF 校正后的原图像素坐标」（连续坐标，像素 i 覆盖 [i, i+1)）。
"""
from __future__ import annotations

import math

import numpy as np

__all__ = [
    "EPS",
    "as_point_array",
    "merge_intervals",
    "interval_union_length",
    "subtract_intervals",
    "intersect_intervals",
    "multi_cover_intervals",
    "rdp_mask",
    "Curve",
]

EPS = 1e-12


# --------------------------------------------------------------------------- #
# 点集与区间工具
# --------------------------------------------------------------------------- #
def as_point_array(points) -> np.ndarray:
    """转换为 (N, 2) float64 数组，并去掉连续的重复点。"""
    if points is None:
        return np.zeros((0, 2), dtype=np.float64)
    pts = np.asarray(points, dtype=np.float64)
    if pts.size == 0:
        return np.zeros((0, 2), dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError("点序列必须是 (N, 2) 形状，当前为 %r" % (pts.shape,))
    if len(pts) == 1:
        return np.array(pts, dtype=np.float64, copy=True)
    keep = np.ones(len(pts), dtype=bool)
    keep[1:] = np.any(np.abs(np.diff(pts, axis=0)) > EPS, axis=1)
    return np.array(pts[keep], dtype=np.float64, copy=True)


def merge_intervals(intervals, tol: float = 1e-9) -> np.ndarray:
    """合并一维区间集合。

    输入 (N, 2)（或可 reshape 的序列），返回 (M, 2)，按起点升序、两两不相接。
    """
    arr = np.asarray(intervals, dtype=np.float64)
    if arr.size == 0:
        return np.zeros((0, 2), dtype=np.float64)
    arr = arr.reshape(-1, 2)
    a = np.minimum(arr[:, 0], arr[:, 1])
    b = np.maximum(arr[:, 0], arr[:, 1])
    order = np.argsort(a, kind="stable")
    a = a[order]
    b = b[order]
    bmax = np.maximum.accumulate(b)
    new_group = np.ones(len(a), dtype=bool)
    if len(a) > 1:
        new_group[1:] = a[1:] > (bmax[:-1] + tol)
    idx = np.flatnonzero(new_group)
    ends = np.maximum.reduceat(b, idx)
    return np.stack([a[idx], ends], axis=1)


def interval_union_length(intervals, tol: float = 1e-9) -> float:
    arr = merge_intervals(intervals, tol)
    if arr.size == 0:
        return 0.0
    return float(np.sum(arr[:, 1] - arr[:, 0]))


def subtract_intervals(base, holes, tol: float = 1e-9) -> np.ndarray:
    """返回 base - holes（一维区间集合）。"""
    base = merge_intervals(base, tol)
    holes = merge_intervals(holes, tol)
    if base.size == 0:
        return np.zeros((0, 2), dtype=np.float64)
    if holes.size == 0:
        return base
    out = []
    for s, e in base:
        cur = float(s)
        for hs, he in holes:
            if he <= cur + tol:
                continue
            if hs >= e - tol:
                break
            if hs > cur + tol:
                out.append((cur, min(float(hs), float(e))))
            cur = max(cur, float(he))
            if cur >= e - tol:
                break
        if cur < e - tol:
            out.append((cur, float(e)))
    if not out:
        return np.zeros((0, 2), dtype=np.float64)
    return np.asarray(out, dtype=np.float64).reshape(-1, 2)


def intersect_intervals(a, b, tol: float = 1e-9) -> np.ndarray:
    """两个区间集合的交集。"""
    a = merge_intervals(a, tol)
    b = merge_intervals(b, tol)
    if a.size == 0 or b.size == 0:
        return np.zeros((0, 2), dtype=np.float64)
    out = []
    j = 0
    for s, e in a:
        while j < len(b) and b[j, 1] <= s + tol:
            j += 1
        k = j
        while k < len(b) and b[k, 0] < e - tol:
            lo = max(float(s), float(b[k, 0]))
            hi = min(float(e), float(b[k, 1]))
            if hi > lo + tol:
                out.append((lo, hi))
            k += 1
    if not out:
        return np.zeros((0, 2), dtype=np.float64)
    return merge_intervals(np.asarray(out, dtype=np.float64), tol)


def multi_cover_intervals(groups, min_count: int = 2, tol: float = 1e-9) -> np.ndarray:
    """返回被 >= min_count 个区间集合同时覆盖的区域。"""
    cleaned = []
    for g in groups:
        arr = np.asarray(g, dtype=np.float64)
        if arr.size == 0:
            continue
        cleaned.append(merge_intervals(arr, tol))
    if len(cleaned) < min_count:
        return np.zeros((0, 2), dtype=np.float64)
    cuts = sorted({float(v) for g in cleaned for v in g.ravel()})
    out = []
    for lo, hi in zip(cuts[:-1], cuts[1:]):
        if hi - lo <= tol:
            continue
        mid = 0.5 * (lo + hi)
        cnt = 0
        for g in cleaned:
            if np.any((g[:, 0] - tol <= mid) & (mid <= g[:, 1] + tol)):
                cnt += 1
        if cnt >= min_count:
            out.append((lo, hi))
    if not out:
        return np.zeros((0, 2), dtype=np.float64)
    return merge_intervals(np.asarray(out, dtype=np.float64), tol)


def reach_from(intervals, position: float, tol: float = 1e-9):
    """给定区间集合与已覆盖前沿 position，返回包含该点的区间右端（无则 None）。"""
    arr = np.asarray(intervals, dtype=np.float64)
    if arr.size == 0:
        return None
    arr = arr.reshape(-1, 2)
    i = int(np.searchsorted(arr[:, 0], position + tol, side="right")) - 1
    if i < 0:
        return None
    if arr[i, 1] < position - tol:
        return None
    return float(arr[i, 1])


def interval_start_at(intervals, position: float, tol: float = 1e-9):
    """返回包含 position 的区间的起点（无则 None）。"""
    arr = np.asarray(intervals, dtype=np.float64)
    if arr.size == 0:
        return None
    arr = arr.reshape(-1, 2)
    i = int(np.searchsorted(arr[:, 0], position + tol, side="right")) - 1
    if i < 0:
        return None
    if arr[i, 1] < position - tol:
        return None
    return float(arr[i, 0])


# --------------------------------------------------------------------------- #
# 折线简化（Douglas-Peucker，迭代实现）
# --------------------------------------------------------------------------- #
def rdp_mask(points, eps: float) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    keep = np.zeros(n, dtype=bool)
    if n == 0:
        return keep
    keep[0] = True
    keep[n - 1] = True
    if n < 3:
        return keep
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        p0 = pts[i]
        seg = pts[j] - p0
        length = math.hypot(float(seg[0]), float(seg[1]))
        inner = pts[i + 1:j]
        if inner.size == 0:
            continue
        if length <= 1e-12:
            dist = np.linalg.norm(inner - p0, axis=1)
        else:
            dist = np.abs(seg[0] * (inner[:, 1] - p0[1]) - seg[1] * (inner[:, 0] - p0[0])) / length
        k = int(np.argmax(dist))
        if float(dist[k]) > eps:
            m = i + 1 + k
            keep[m] = True
            stack.append((i, m))
            stack.append((m, j))
    return keep


def simplify_points(points, eps: float = 0.5):
    """返回简化后的点数组；eps <= 0 时原样返回。"""
    pts = as_point_array(points)
    if eps <= 0 or len(pts) < 3:
        return pts
    return pts[rdp_mask(pts, eps)]


# --------------------------------------------------------------------------- #
# 曲线
# --------------------------------------------------------------------------- #
class Curve:
    """按弧长参数化的折线曲线。

    - points： (N, 2) 原图像素坐标
    - length：总弧长
    - point_at(s)：弧长 s 处的坐标
    - rect_intervals(rx0, ry0, rx1, ry1)：落在轴对齐矩形内的弧长区间
    """

    def __init__(self, points, index: int = 0, tol: float = 1e-9):
        self.points = as_point_array(points)
        self.index = int(index)
        self._tol = float(tol)
        if len(self.points) >= 2:
            d = np.diff(self.points, axis=0)
            self._seg_len = np.hypot(d[:, 0], d[:, 1])
            self._cum = np.concatenate([[0.0], np.cumsum(self._seg_len)])
        else:
            self._seg_len = np.zeros(0, dtype=np.float64)
            self._cum = np.zeros(1, dtype=np.float64)
        self.length = float(self._cum[-1])

    # -- 基本信息 ---------------------------------------------------------- #
    def __len__(self) -> int:
        return int(len(self.points))

    @property
    def is_empty(self) -> bool:
        return len(self.points) == 0

    @property
    def is_degenerate(self) -> bool:
        return self.length <= 1e-9

    def to_list(self):
        return [[round(float(x), 3), round(float(y), 3)] for x, y in self.points]

    # -- 弧长参数化 -------------------------------------------------------- #
    def points_at(self, s) -> np.ndarray:
        s = np.clip(np.atleast_1d(np.asarray(s, dtype=np.float64)), 0.0, self.length)
        if self.is_empty:
            return np.zeros((len(s), 2), dtype=np.float64)
        if self.is_degenerate:
            return np.repeat(self.points[:1], len(s), axis=0)
        idx = np.clip(np.searchsorted(self._cum, s, side="right") - 1, 0, len(self._seg_len) - 1)
        seg = self._seg_len[idx]
        safe = np.where(seg > EPS, seg, 1.0)
        t = np.where(seg > EPS, (s - self._cum[idx]) / safe, 0.0)
        t = np.clip(t, 0.0, 1.0)
        p0 = self.points[idx]
        p1 = self.points[idx + 1]
        return p0 + (p1 - p0) * t[:, None]

    def point_at(self, s):
        p = self.points_at(s)[0]
        return float(p[0]), float(p[1])

    def project(self, point, return_index: bool = False):
        """返回 (最近点弧长 s, 距离)。"""
        p = np.asarray(point, dtype=np.float64).reshape(2)
        if self.is_empty:
            return 0.0, float("inf")
        if self.is_degenerate:
            return 0.0, float(np.linalg.norm(self.points[0] - p))
        p0 = self.points[:-1]
        d = self.points[1:] - p0
        l2 = np.einsum("ij,ij->i", d, d)
        w = p - p0
        t = np.where(l2 > EPS, np.einsum("ij,ij->i", w, d) / np.where(l2 > EPS, l2, 1.0), 0.0)
        t = np.clip(t, 0.0, 1.0)
        proj = p0 + d * t[:, None]
        dist = np.linalg.norm(proj - p, axis=1)
        i = int(np.argmin(dist))
        s = float(self._cum[i] + t[i] * self._seg_len[i])
        if return_index:
            return s, float(dist[i]), i
        return s, float(dist[i])

    def distance_to(self, point) -> float:
        return self.project(point)[1]

    # -- 覆盖区间 ---------------------------------------------------------- #
    def rect_intervals(self, rx0: float, ry0: float, rx1: float, ry1: float) -> np.ndarray:
        """曲线落在轴对齐矩形 [rx0, rx1] x [ry0, ry1]（闭区间）内的弧长区间。"""
        lo = (float(min(rx0, rx1)), float(min(ry0, ry1)))
        hi = (float(max(rx0, rx1)), float(max(ry0, ry1)))
        merge_tol = max(1e-9, 1e-9 * max(1.0, self.length))
        if self.is_empty:
            return np.zeros((0, 2), dtype=np.float64)
        if len(self.points) == 1:
            p = self.points[0]
            inside = lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1]
            return np.array([[0.0, 0.0]]) if inside else np.zeros((0, 2), dtype=np.float64)
        if self.is_degenerate:
            p = self.points[0]
            inside = lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1]
            return np.array([[0.0, 0.0]]) if inside else np.zeros((0, 2), dtype=np.float64)

        p0 = self.points[:-1]
        p1 = self.points[1:]
        s0 = self._cum[:-1]
        s1 = self._cum[1:]
        d = p1 - p0
        tmin = np.zeros(len(p0), dtype=np.float64)
        tmax = np.ones(len(p0), dtype=np.float64)
        valid = np.ones(len(p0), dtype=bool)
        with np.errstate(divide="ignore", invalid="ignore"):
            for ax in (0, 1):
                pp = p0[:, ax]
                dd = d[:, ax]
                par = np.abs(dd) <= 1e-12
                safe = np.where(par, 1.0, dd)
                t1 = (lo[ax] - pp) / safe
                t2 = (hi[ax] - pp) / safe
                ta = np.where(par, -np.inf, np.minimum(t1, t2))
                tb = np.where(par, np.inf, np.maximum(t1, t2))
                valid &= ~(par & ((pp < lo[ax]) | (pp > hi[ax])))
                tmin = np.maximum(tmin, ta)
                tmax = np.minimum(tmax, tb)
        valid &= tmin <= tmax
        if not np.any(valid):
            return np.zeros((0, 2), dtype=np.float64)
        tmin = tmin[valid]
        tmax = tmax[valid]
        a = s0[valid] + tmin * (s1[valid] - s0[valid])
        b = s0[valid] + tmax * (s1[valid] - s0[valid])
        return merge_intervals(np.stack([a, b], axis=1), tol=merge_tol)

    def covers_all(self, intervals, tol: float = 1e-9) -> bool:
        arr = np.asarray(intervals, dtype=np.float64)
        if arr.size == 0:
            return self.length <= tol
        arr = arr.reshape(-1, 2)
        if len(arr) != 1:
            return False
        return arr[0, 0] <= tol and arr[0, 1] >= self.length - tol

    # -- 渲染辅助 ---------------------------------------------------------- #
    def points_between(self, a: float, b: float, max_points: int = 512) -> np.ndarray:
        """返回弧长区间 [a, b] 上的折线点（含端点），用于绘制覆盖/未覆盖区段。"""
        a = max(0.0, float(a))
        b = min(self.length, float(b))
        if self.is_empty or b <= a + 1e-12:
            if self.is_degenerate and not self.is_empty:
                return self.points[:1].copy()
            return np.zeros((0, 2), dtype=np.float64)
        if self.is_degenerate:
            return self.points[:1].copy()
        inside = self.points[(self._cum > a + 1e-12) & (self._cum < b - 1e-12)]
        start = self.points_at(a)
        end = self.points_at(b)
        pts = np.vstack([start, inside, end]) if len(inside) else np.vstack([start, end])
        if len(pts) > max_points:
            step = int(math.ceil(len(pts) / float(max_points)))
            pts = np.vstack([pts[::step], pts[-1]])
        return pts

    def intervals_to_paths(self, intervals, max_points: int = 512):
        """把区间集合转成一组折线点，便于绘制。"""
        arr = merge_intervals(intervals)
        return [self.points_between(s, e, max_points) for s, e in arr]

    def iter_segments(self):
        for i in range(len(self.points) - 1):
            yield (self.points[i], self.points[i + 1], self._cum[i], self._cum[i + 1])
