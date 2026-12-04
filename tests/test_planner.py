"""裁切规划测试：最少数量、中心在曲线上、无未覆盖区段、无多余框。"""
from __future__ import annotations

import math

import numpy as np
import pytest

from curve_crop.geometry import Curve
from curve_crop.planner import plan_curve, summarize_curve

SIZE = 1024


def plan(points, w=4000, h=4000, **kwargs):
    curve = Curve(points)
    return curve, plan_curve(curve, w, h, size=SIZE, **kwargs)


def assert_no_gap(plan_obj):
    assert plan_obj.gap_length == pytest.approx(0.0, abs=1e-6), "存在未覆盖的曲线区段"
    assert len(plan_obj.gaps) == 0


def assert_all_boxes_add_coverage(plan_obj):
    for box in plan_obj.boxes:
        assert box.new_interval is not None, "生成了没有新增覆盖内容的裁切框"
        assert box.new_interval[1] - box.new_interval[0] > 1e-6, "新增覆盖为零"


def assert_centers_on_curve(plan_obj, tol=0.75):
    for box in plan_obj.boxes:
        assert box.center_to_curve <= tol, (
            "裁切中心不在曲线上：距离 %.3f 像素" % box.center_to_curve)


def assert_boxes_inside(boxes, w, h):
    for box in boxes:
        assert 0 <= box.x0 and 0 <= box.y0
        assert box.x1 <= w and box.y1 <= h


# --------------------------------------------------------------------------- #
# 短曲线 / 长曲线
# --------------------------------------------------------------------------- #
def test_short_curve_gives_single_box_at_arc_midpoint():
    curve, p = plan([(1000, 1000), (1200, 1000)], 3000, 3000)
    assert len(p.boxes) == 1
    box = p.boxes[0]
    assert box.size == SIZE
    assert box.center_to_curve <= 0.75
    expected = curve.point_at(curve.length / 2.0)
    cx, cy = box.actual_center
    assert math.hypot(cx - expected[0], cy - expected[1]) <= 0.75
    assert_no_gap(p)


def test_long_horizontal_curve_uses_minimal_number_of_boxes():
    curve, p = plan([(600, 1500), (3600, 1500)])
    assert curve.length == pytest.approx(3000.0)
    assert len(p.boxes) == 3            # ceil(3000 / 1024)
    assert_no_gap(p)
    assert_centers_on_curve(p)
    assert_all_boxes_add_coverage(p)
    assert_boxes_inside(p.boxes, 4000, 4000)


def test_long_vertical_curve():
    curve, p = plan([(1500, 600), (1500, 3600)])
    assert len(p.boxes) == 3
    assert_no_gap(p)
    assert_boxes_inside(p.boxes, 4000, 4000)


def test_diagonal_curve_two_boxes_with_necessary_overlap():
    side = 1000 * math.sqrt(2)
    curve, p = plan([(600, 600), (600 + side, 600 + side)], 4200, 4200)
    assert len(p.boxes) == 2            # 一个框沿对角线最多覆盖 1024*sqrt(2)
    assert_no_gap(p)
    # 必要重叠必须保留，不能被"优化"掉
    assert p.overlap_length > 0
    assert_centers_on_curve(p)
    assert_all_boxes_add_coverage(p)


def test_curved_sine_path_is_fully_covered():
    xs = np.linspace(800, 3200, 300)
    ys = 1800 + 600 * np.sin(xs / 260.0)
    curve = Curve(np.stack([xs, ys], axis=1))
    p = plan_curve(curve, 4000, 3600, size=SIZE)
    assert_no_gap(p)
    assert_centers_on_curve(p)
    assert_all_boxes_add_coverage(p)
    assert_boxes_inside(p.boxes, 4000, 3600)


def test_closed_loop_curve_covered_by_one_box():
    angles = np.linspace(0, 2 * math.pi, 400)
    pts = np.stack([1500 + 300 * np.cos(angles), 1500 + 300 * np.sin(angles)], axis=1)
    curve, p = plan(pts)
    assert len(p.boxes) == 1
    assert_no_gap(p)


def test_reentrant_curve_not_mistaken_as_covered():
    """曲线离开正方形后又折回：中间离开的部分不能被算作已覆盖。"""
    pts = [(1000, 1000), (2200, 1000), (2200, 3000), (1000, 3000), (1000, 1200)]
    curve = Curve(pts)
    p = plan_curve(curve, 4000, 4000, size=SIZE)
    assert_no_gap(p)
    assert_all_boxes_add_coverage(p)
    # 覆盖并集必须完整覆盖 [0, L]
    covered = p.covered
    assert covered[0][0] <= 1e-6
    assert covered[-1][1] >= curve.length - 1e-6


# --------------------------------------------------------------------------- #
# 数量最优性与无冗余
# --------------------------------------------------------------------------- #
def test_box_count_equals_theoretical_minimum_for_straight_lines():
    for length in (2000, 2500, 3400, 4100):
        curve, p = plan([(200, 1500), (200 + length, 1500)], 5000, 3000)
        assert len(p.boxes) == math.ceil(length / SIZE), "长度 %d 的直线裁切框数量不是最少" % length
        assert_no_gap(p)


def test_greedy_result_is_minimal_against_brute_force_sampling():
    """与穷举（步长 4 像素的候选框）得到的数量对比，验证贪心结果最优。"""
    xs = np.linspace(900, 3100, 120)
    ys = 1900 + 500 * np.sin(xs / 200.0)
    curve = Curve(np.stack([xs, ys], axis=1))
    p = plan_curve(curve, 4000, 3600, size=SIZE, max_candidates=2400, refine=True)
    best = brute_force_min_boxes(curve, 4000, 3600, step=4.0)
    assert len(p.boxes) <= best
    assert_no_gap(p)


def brute_force_min_boxes(curve, w, h, step=4.0):
    positions = np.arange(0.0, curve.length + 1e-9, step)
    if positions[-1] < curve.length:
        positions = np.append(positions, curve.length)
    cands = []
    for s in positions:
        x0 = int(math.floor(curve.point_at(s)[0] - SIZE / 2.0 + 0.5))
        y0 = int(math.floor(curve.point_at(s)[1] - SIZE / 2.0 + 0.5))
        x0 = min(max(x0, 0), w - SIZE)
        y0 = min(max(y0, 0), h - SIZE)
        cands.append(curve.rect_intervals(x0, y0, x0 + SIZE, y0 + SIZE))
    tol = 1e-6
    frontier = 0.0
    count = 0
    while frontier < curve.length - tol:
        best = frontier
        for iv in cands:
            for a, b in iv:
                if a - tol <= frontier <= b + tol:
                    best = max(best, b)
        if best <= frontier + 1e-6:
            return 10 ** 6
        frontier = best
        count += 1
    return count


def test_no_duplicate_or_redundant_boxes():
    xs = np.linspace(700, 3300, 200)
    ys = 1800 + 700 * np.sin(xs / 150.0)
    curve = Curve(np.stack([xs, ys], axis=1))
    p = plan_curve(curve, 4000, 3600, size=SIZE)
    seen = set()
    for box in p.boxes:
        key = (box.x0, box.y0)
        assert key not in seen, "生成了位置相同的重复裁切框"
        seen.add(key)
        assert box.new_interval is not None
        assert box.new_interval[1] - box.new_interval[0] > 1e-6


# --------------------------------------------------------------------------- #
# 边界
# --------------------------------------------------------------------------- #
def test_small_image_is_covered_and_centered_without_clamping():
    curve, p = plan([(50, 40), (500, 400)], 600, 500)
    assert len(p.boxes) == 1
    assert p.boxes[0].size == SIZE
    assert p.boxes[0].center_to_curve <= 0.75
    assert_no_gap(p)
    # 小图不允许放大：裁切框只需覆盖整幅原图即可
    box = p.boxes[0]
    assert box.x0 <= 0 and box.y0 <= 0
    assert box.x1 >= 600 and box.y1 >= 500


def test_curve_near_border_is_clamped_but_still_covered():
    curve, p = plan([(100, 120), (1600, 120)], 3000, 3000)
    assert_no_gap(p)
    assert_all_boxes_add_coverage(p)
    assert_boxes_inside(p.boxes, 3000, 3000)
    assert any(b.center_to_curve > 0.75 for b in p.boxes)   # 受边界限制


def test_allow_out_of_bounds_keeps_center_exactly_on_curve():
    curve = Curve([(100, 120), (1600, 120)])
    p = plan_curve(curve, 3000, 3000, size=SIZE, allow_out_of_bounds=True)
    assert_no_gap(p)
    for box in p.boxes:
        assert box.center_to_curve <= 0.75
        assert box.center_error <= 0.75


def test_summarize_reports_gaps_after_manual_move():
    curve = Curve([(1000, 1000), (3000, 1000)])
    p = plan_curve(curve, 4000, 3000, size=SIZE)
    assert_no_gap(p)
    moved = [b.copy() for b in p.boxes]
    moved[1].x0 += 400          # 人为制造空隙
    summary = summarize_curve(curve, moved)
    assert summary.gap_length > 0
    assert len(summary.gaps) >= 1
