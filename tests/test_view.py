"""视图变换与画布坐标一致性测试。"""
from __future__ import annotations

import math
import random

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from curve_crop.gui.canvas import ImageCanvas
from curve_crop.view import ViewTransform
from tests.conftest import make_image


def test_view_roundtrip_and_operations():
    view = ViewTransform()
    view.fit(800, 600, 1600, 1200)
    assert view.scale == pytest.approx(0.4866, rel=1e-3)
    for _ in range(50):
        x, y = random.uniform(-500, 2000), random.uniform(-500, 2000)
        sx, sy = view.image_to_screen(x, y)
        ix, iy = view.screen_to_image(sx, sy)
        assert ix == pytest.approx(x)
        assert iy == pytest.approx(y)


def test_zoom_keeps_anchor_point_fixed():
    view = ViewTransform().fit(800, 600, 1600, 1200)
    ax, ay = 300.0, 200.0
    before = view.screen_to_image(ax, ay)
    view.zoom_at(ax, ay, 2.5)
    after = view.screen_to_image(ax, ay)
    assert after[0] == pytest.approx(before[0])
    assert after[1] == pytest.approx(before[1])
    assert view.scale == pytest.approx(0.4866 * 2.5, rel=1e-3)


def test_pan_does_not_change_scale():
    view = ViewTransform().fit(800, 600, 1600, 1200)
    scale = view.scale
    view.pan_pixels(120, -80)
    assert view.scale == scale


def _mouse(widget, kind, x, y, button=Qt.LeftButton, buttons=Qt.LeftButton):
    event = QMouseEvent(kind, QPointF(x, y), button, buttons, Qt.NoModifier)
    if kind == QEvent.MouseButtonPress:
        widget.mousePressEvent(event)
    elif kind == QEvent.MouseMove:
        widget.mouseMoveEvent(event)
    else:
        widget.mouseReleaseEvent(event)


def _draw(canvas, screen_points):
    captured = []
    canvas.curveCommitted.connect(lambda pts: captured.append(np.asarray(pts)))
    _mouse(canvas, QEvent.MouseButtonPress, *screen_points[0])
    for pt in screen_points[1:]:
        _mouse(canvas, QEvent.MouseMove, pt[0], pt[1])
    _mouse(canvas, QEvent.MouseButtonRelease, *screen_points[-1])
    assert captured, "没有捕获到曲线"
    return captured[0]


def test_canvas_stores_image_coordinates_independent_of_zoom_and_pan(qapp):
    canvas = ImageCanvas()
    canvas.resize(900, 700)
    canvas.set_image(make_image(1600, 1200, 1))
    canvas.set_mode(ImageCanvas.MODE_DRAW)
    canvas.fit_to_window()

    screen_points = [(150, 150), (300, 250), (450, 400), (600, 320)]
    expected = [canvas.screen_to_image(p) for p in screen_points]
    drawn = _draw(canvas, screen_points)
    assert drawn[0].tolist() == pytest.approx(list(expected[0]))
    assert drawn[-1].tolist() == pytest.approx(list(expected[-1]))

    # 缩放 + 平移 + 窗口变化后：把「原图坐标」重新投影到屏幕再绘制，
    # 保存下来的坐标必须完全不变（视图变换不影响标注坐标）
    canvas.view_transform.zoom_at(100, 100, 2.7)
    canvas.view_transform.pan_pixels(-137, 91)
    canvas.resize(640, 520)
    again_screen = [canvas.image_to_screen(p) for p in expected]
    again = _draw(canvas, again_screen)
    assert again[0].tolist() == pytest.approx(list(expected[0]), abs=1e-6)
    assert again[-1].tolist() == pytest.approx(list(expected[-1]), abs=1e-6)
    assert len(again) == len(drawn)


def test_curve_points_unchanged_by_view_change(qapp):
    from curve_crop.geometry import Curve

    canvas = ImageCanvas()
    canvas.resize(800, 600)
    canvas.set_image(make_image(1200, 900, 2))
    curve = Curve([(300.0, 200.0), (800.0, 600.0)], index=0)
    before = curve.points.copy()
    canvas.set_curves([curve])
    canvas.fit_to_window()
    canvas.view_transform.zoom_at(10, 10, 4.0)
    canvas.view_transform.pan_pixels(50, 50)
    assert np.array_equal(curve.points, before)


def test_arrow_key_nudge_is_one_and_ten_pixels(qapp):
    from curve_crop.planner import CropBox

    canvas = ImageCanvas()
    canvas.resize(900, 700)
    canvas.set_image(make_image(1600, 1200, 1))
    canvas.set_mode(ImageCanvas.MODE_ADJUST)
    canvas.set_allow_out_of_bounds(True)
    box = CropBox(x0=400, y0=300, size=1024, curve_index=0, center=(912.0, 812.0))
    canvas.set_boxes([box])
    canvas.set_snap(False)
    canvas.select_box(0)
    canvas.nudge_box(0, 1, 0)
    assert box.x0 == 401
    canvas.nudge_box(0, 0, 10)
    assert box.y0 == 310
    canvas.nudge_box(0, -1, -10)
    assert (box.x0, box.y0) == (400, 300)


def test_canvas_snap_drag_keeps_center_on_curve(qapp):
    from curve_crop.geometry import Curve
    from curve_crop.planner import CropBox

    canvas = ImageCanvas()
    canvas.resize(900, 700)
    canvas.set_image(make_image(2000, 1600, 1))
    canvas.set_mode(ImageCanvas.MODE_ADJUST)
    canvas.set_allow_out_of_bounds(True)
    curve = Curve([(400.0, 800.0), (1600.0, 800.0)])
    canvas.set_curves([curve])
    box = CropBox(x0=400, y0=288, size=1024, curve_index=0, center=(912.0, 800.0))
    canvas.set_boxes([box])
    canvas.set_snap(True)
    canvas._drag_grab = (0.0, 0.0)
    canvas._move_box_to(0, (1200.0, 800.0))
    assert box.actual_center[0] == pytest.approx(1200.0, abs=0.51)
    assert box.actual_center[1] == pytest.approx(800.0, abs=0.01)
    assert box.center_to_curve == pytest.approx(0.0, abs=1e-9)
