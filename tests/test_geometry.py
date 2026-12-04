"""几何计算测试：弧长参数化、矩形覆盖、区间运算。"""
from __future__ import annotations

import math

import numpy as np
import pytest

from curve_crop.geometry import Curve, merge_intervals, multi_cover_intervals, subtract_intervals


def test_arc_length_parameterization():
    curve = Curve([(0, 0), (300, 400)])
    assert curve.length == pytest.approx(500.0)
    assert curve.point_at(0) == pytest.approx((0.0, 0.0))
    assert curve.point_at(250) == pytest.approx((150.0, 200.0))
    assert curve.point_at(500) == pytest.approx((300.0, 400.0))
    assert curve.point_at(999) == pytest.approx((300.0, 400.0))
    assert curve.point_at(-5) == pytest.approx((0.0, 0.0))


def test_project_returns_nearest_point_and_distance():
    curve = Curve([(0, 0), (100, 0)])
    s, d = curve.project((50, 30))
    assert s == pytest.approx(50.0)
    assert d == pytest.approx(30.0)
    s, d = curve.project((-40, 0))
    assert s == pytest.approx(0.0)


def test_horizontal_rect_coverage():
    curve = Curve([(0, 100), (1000, 100)])
    intervals = curve.rect_intervals(200, 0, 400, 200)
    assert intervals.shape == (1, 2)
    assert intervals[0].tolist() == pytest.approx([200.0, 400.0])


def test_vertical_rect_coverage():
    curve = Curve([(50, 0), (50, 1000)])
    intervals = curve.rect_intervals(0, 100, 100, 300)
    assert intervals[0].tolist() == pytest.approx([100.0, 300.0])


def test_diagonal_rect_coverage():
    curve = Curve([(0, 0), (1000, 1000)])
    # 中心在 (500,500) 的 200x200 正方形：对角线穿过，覆盖弧长 200*sqrt(2)
    intervals = curve.rect_intervals(400, 400, 600, 600)
    assert len(intervals) == 1
    length = intervals[0][1] - intervals[0][0]
    assert length == pytest.approx(200 * math.sqrt(2), rel=1e-6)


def test_curved_path_coverage_is_not_straight_line_assumption():
    # 半圆：从 (100,0) 到 (700,0)，半径 300
    angles = np.linspace(0, math.pi, 200)
    pts = np.stack([400 - 300 * np.cos(angles), 300 * np.sin(angles)], axis=1)
    curve = Curve(pts)
    intervals = curve.rect_intervals(350, -50, 450, 500)
    assert len(intervals) == 1
    # 半圆半径 300：|x-400| <= 50 对应 |cos| <= 1/6，弧长可解析求出
    expected_start = 300.0 * math.acos(1.0 / 6.0)
    expected_end = 300.0 * (math.pi - math.acos(1.0 / 6.0))
    assert intervals[0][0] == pytest.approx(expected_start, rel=1e-4)
    assert intervals[0][1] == pytest.approx(expected_end, rel=1e-4)
    assert intervals[0][1] - intervals[0][0] == pytest.approx(
        300.0 * (math.pi - 2 * math.acos(1.0 / 6.0)), rel=1e-4)


def test_curve_leaving_and_returning_gives_two_intervals():
    # 曲线绕出一个正方形窗口后又回到窗口内
    pts = [(0, 50), (100, 50), (100, 900), (200, 900), (200, 50), (300, 50)]
    curve = Curve(pts)
    intervals = curve.rect_intervals(-10, 0, 310, 200)
    assert len(intervals) == 2
    # 进入窗口后先向下走到 y=200 才离开；再次回到窗口时同样只到 y=200
    assert intervals[0][0] == pytest.approx(0.0)
    assert intervals[0][1] == pytest.approx(250.0)
    assert intervals[1][0] == pytest.approx(curve.length - 250.0)
    assert intervals[1][1] == pytest.approx(curve.length)
    covered = intervals[0][1] - intervals[0][0] + intervals[1][1] - intervals[1][0]
    assert covered == pytest.approx(500.0)


def test_square_window_loop_fully_inside():
    pts = [(100, 100), (900, 100), (900, 900), (100, 900), (100, 100)]
    curve = Curve(pts)
    intervals = curve.rect_intervals(0, 0, 1000, 1000)
    assert curve.covers_all(intervals)


def test_interval_helpers():
    merged = merge_intervals([[0, 10], [5, 20], [30, 40]])
    assert merged.tolist() == [[0.0, 20.0], [30.0, 40.0]]
    rest = subtract_intervals([[0, 100]], [[20, 30], [50, 60]])
    assert rest.tolist() == [[0.0, 20.0], [30.0, 50.0], [60.0, 100.0]]
    multi = multi_cover_intervals([[[0, 50]], [[25, 80]], [[70, 100]]], 2)
    assert multi.tolist() == [[25.0, 50.0], [70.0, 80.0]]


def test_points_between_and_simplification():
    curve = Curve([(0, 0), (100, 0), (200, 0), (300, 0)])
    seg = curve.points_between(50, 150)
    assert seg[0].tolist() == pytest.approx([50.0, 0.0])
    assert seg[-1].tolist() == pytest.approx([150.0, 0.0])
    from curve_crop.geometry import simplify_points

    dense = [(i, 0.1 * ((i % 3) - 1)) for i in range(200)]
    assert len(simplify_points(dense, 0.5)) < len(dense)


def test_degenerate_curve():
    curve = Curve([(10, 10)])
    assert curve.length == 0.0
    assert curve.is_degenerate
    intervals = curve.rect_intervals(0, 0, 20, 20)
    assert intervals.shape == (1, 2)
    assert curve.rect_intervals(100, 100, 200, 200).shape == (0, 2)
