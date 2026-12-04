"""原图画布：曲线绘制、裁切框检查与调整。

画布只保存「原图像素坐标」，缩放 / 平移 / 窗口变化只影响显示变换，
不会改变任何保存的坐标。
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QPainter, QPainterPath,
                           QPen, QPolygonF)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..geometry import Curve
from ..planner import DEFAULT_BOX_SIZE, CropBox, clamp_box_start
from ..view import ViewTransform

__all__ = ["ImageCanvas", "CURVE_COLORS", "curve_color", "box_caption"]

CURVE_COLORS = [
    "#ff5252", "#40c4ff", "#ffd740", "#69f0ae", "#e040fb", "#ff9100",
    "#18ffff", "#b2ff59", "#f06292", "#7c4dff", "#aeea00", "#ff6e40",
]


def curve_color(index: int) -> QColor:
    return QColor(CURVE_COLORS[int(index) % len(CURVE_COLORS)])


def box_caption(curve_index: int, tile_index: int) -> str:
    return "C%02d-T%04d" % (int(curve_index) + 1, int(tile_index) + 1)


class ImageCanvas(QWidget):
    """支持缩放 / 平移 / 画曲线 / 拖动裁切框的画布。"""

    curveCommitted = Signal(object)      # 完成一条曲线：np.ndarray (N, 2)
    confirmRequested = Signal()          # 按下 Enter：请求执行当前阶段的确认操作
    stepRequested = Signal(int)          # 上/下方向键：+1 推进阶段，-1 回退阶段
    imageStepRequested = Signal(int)     # 鼠标滚轮：+1 下一张，-1 上一张
    selectionChanged = Signal()
    boxGeometryChanged = Signal()        # 裁切框位置改变（含拖动中）
    boxEditFinished = Signal()           # 裁切框调整结束
    cursorMoved = Signal(float, float)
    statusMessage = Signal(str)

    MODE_DRAW = "draw"
    MODE_ADJUST = "adjust"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)

        self._array = None
        self._qimage = None
        self._display = None
        self._display_scale = 0.0
        self._view = ViewTransform()
        self._mode = self.MODE_DRAW
        self._curves: list[Curve] = []
        self._plans = []
        self._boxes: list[CropBox] = []
        self._selected_curve = -1
        self._selected_box = -1
        self._draft: list[tuple] = []
        self._drawing = False
        self._panning = False
        self._pan_origin = None
        self._drag_box = -1
        self._drag_grab = (0.0, 0.0)
        self._space_down = False
        self._snap = True
        self._box_size = DEFAULT_BOX_SIZE
        self._hover_pos = None

    # ------------------------------------------------------------------ #
    # 数据
    # ------------------------------------------------------------------ #
    def set_image(self, array: np.ndarray | None) -> None:
        self._array = array
        if array is None:
            self._qimage = None
            self._display = None
            self.update()
            return
        h, w = int(array.shape[0]), int(array.shape[1])
        self._qimage = QImage(array.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self._display = None
        self._display_scale = 0.0
        self._rebuild_display(force=True)
        self.update()

    @property
    def image_array(self):
        return self._array

    @property
    def image_size(self):
        if self._array is None:
            return (0, 0)
        return (int(self._array.shape[1]), int(self._array.shape[0]))

    def set_curves(self, curves) -> None:
        self._curves = list(curves)
        self.update()

    def set_boxes(self, boxes) -> None:
        self._boxes = list(boxes)
        self.update()

    def set_plans(self, plans) -> None:
        self._plans = list(plans)
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == self.MODE_DRAW:
            self._selected_box = -1
        self.update()

    @property
    def mode(self) -> str:
        return self._mode

    def set_snap(self, enabled: bool) -> None:
        self._snap = bool(enabled)

    def set_box_size(self, size: int) -> None:
        self._box_size = int(size)

    def selected_box_index(self) -> int:
        return self._selected_box

    def selected_curve_index(self) -> int:
        return self._selected_curve

    def select_box(self, index: int) -> None:
        if index != self._selected_box:
            self._selected_box = int(index)
            if index >= 0 and index < len(self._boxes):
                self._selected_curve = int(self._boxes[index].curve_index)
            self.selectionChanged.emit()
            self.update()

    def select_curve(self, index: int) -> None:
        if index != self._selected_curve:
            self._selected_curve = int(index)
            self.selectionChanged.emit()
            self.update()

    # ------------------------------------------------------------------ #
    # 视图
    # ------------------------------------------------------------------ #
    @property
    def view_transform(self) -> ViewTransform:
        return self._view

    def fit_to_window(self) -> None:
        if self._array is None:
            return
        w, h = self.image_size
        self._view.fit(self.width(), self.height(), w, h)
        self._rebuild_display(force=True)
        self.update()

    def zoom_by(self, factor: float) -> None:
        self._view.zoom_at(self.width() / 2.0, self.height() / 2.0, factor)
        self._rebuild_display()
        self.update()

    def _rebuild_display(self, force: bool = False) -> None:
        if self._qimage is None:
            self._display = None
            return
        w, h = self._qimage.width(), self._qimage.height()
        target = int(max(64, min(w, w * self._view.scale * self.devicePixelRatioF())))
        if force or self._display is None or self._display_scale <= 0 or \
                abs(target - self._display_scale) > 0.3 * self._display_scale:
            if target >= w:
                self._display = self._qimage
                self._display_scale = float(w)
            else:
                self._display = self._qimage.scaled(target, max(1, int(round(h * target / w))),
                                                    Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self._display_scale = float(target)

    def image_to_screen(self, point):
        return self._view.image_to_screen(point)

    def screen_to_image(self, point):
        return self._view.screen_to_image(point)

    # ------------------------------------------------------------------ #
    # 绘制
    # ------------------------------------------------------------------ #
    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#1e1f22"))
        if self._display is not None:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.save()
            painter.translate(self._view.ox, self._view.oy)
            painter.scale(self._view.scale, self._view.scale)
            w, h = self.image_size
            painter.drawImage(QRectF(0, 0, w, h), self._display)
            painter.restore()

            painter.save()
            painter.translate(self._view.ox, self._view.oy)
            painter.scale(self._view.scale, self._view.scale)
            self._paint_overlays(painter)
            painter.restore()

            self._paint_labels(painter)
        else:
            painter.setPen(QColor("#9aa0a6"))
            painter.drawText(self.rect(), Qt.AlignCenter, "请选择文件夹并选择一张图片")
        painter.end()

    def _paint_overlays(self, painter: QPainter) -> None:
        w, h = self.image_size
        # 曲线
        for i, curve in enumerate(self._curves):
            if curve is None or curve.is_empty:
                continue
            color = curve_color(i)
            selected = (i == self._selected_curve)
            pen = QPen(color)
            pen.setCosmetic(True)
            pen.setWidth(3 if selected else 2)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline(self._polygon(curve.points))
            if selected:
                pen2 = QPen(QColor(255, 255, 255, 120))
                pen2.setCosmetic(True)
                pen2.setWidth(6)
                painter.setPen(pen2)
                painter.drawPolyline(self._polygon(curve.points))
        # 覆盖 / 未覆盖 / 重叠
        for plan in self._plans:
            idx = int(plan.curve_index)
            color = curve_color(idx)
            owner = self._curve_obj(idx)
            if owner is None:
                continue
            for seg in self._interval_polygons(owner, getattr(plan, "covered", None)):
                pen = QPen(QColor(color.red(), color.green(), color.blue(), 230))
                pen.setCosmetic(True)
                pen.setWidth(5)
                painter.setPen(pen)
                painter.drawPolyline(seg)
            for seg in self._interval_polygons(owner, getattr(plan, "overlaps", None)):
                pen = QPen(QColor("#ffab00"))
                pen.setCosmetic(True)
                pen.setWidth(3)
                pen.setStyle(Qt.DashDotLine)
                painter.setPen(pen)
                painter.drawPolyline(seg)
            for seg in self._interval_polygons(owner, getattr(plan, "gaps", None)):
                pen = QPen(QColor("#ff1744"))
                pen.setCosmetic(True)
                pen.setWidth(4)
                pen.setStyle(Qt.SolidLine)
                painter.setPen(pen)
                painter.drawPolyline(seg)
        # 正在绘制的曲线
        if self._draft:
            pen = QPen(QColor("#ffffff"))
            pen.setCosmetic(True)
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawPolyline(self._polygon(np.asarray(self._draft, dtype=np.float64)))
        # 裁切框
        for i, box in enumerate(self._boxes):
            self._paint_box(painter, i, box, i == self._selected_box)

    def _interval_polygons(self, curve, intervals):
        """把曲线的若干弧长区间转成折线多边形（用于高亮覆盖 / 标出未覆盖区段）。"""
        if curve is None or intervals is None:
            return []
        arr = np.asarray(intervals, dtype=np.float64)
        if arr.size == 0:
            return []
        out = []
        for s, e in arr.reshape(-1, 2):
            pts = curve.points_between(float(s), float(e), 400)
            if len(pts) >= 2:
                out.append(self._polygon(pts))
        return out

    def _curve_obj(self, index: int):
        if 0 <= index < len(self._curves):
            return self._curves[index]
        return None

    def _polygon(self, points) -> QPolygonF:
        pts = np.asarray(points, dtype=np.float64)
        poly = QPolygonF()
        for x, y in pts:
            poly.append(QPointF(float(x), float(y)))
        return poly

    def _paint_box(self, painter: QPainter, index: int, box: CropBox, selected: bool) -> None:
        color = curve_color(box.curve_index)
        pen = QPen(QColor("#ffffff") if selected else color)
        pen.setCosmetic(True)
        pen.setWidth(3 if selected else 2)
        if box.clamped:
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(box.x0, box.y0, box.size, box.size))
        cx, cy = box.actual_center
        pen2 = QPen(QColor("#ffffff") if selected else color)
        pen2.setCosmetic(True)
        pen2.setWidth(2)
        painter.setPen(pen2)
        r = 6.0 / max(self._view.scale, 1e-6)
        painter.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        painter.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
        if selected:
            pen3 = QPen(QColor("#ffffff"))
            pen3.setCosmetic(True)
            pen3.setWidth(1)
            painter.setPen(pen3)
            painter.setBrush(QColor(255, 255, 255, 40))
            painter.drawRect(QRectF(box.x0, box.y0, box.size, box.size))

    def _paint_labels(self, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        tile_no = {}
        for i, box in enumerate(self._boxes):
            key = int(box.curve_index)
            n = tile_no.get(key, 0)
            tile_no[key] = n + 1
            sx, sy = self._view.image_to_screen(box.x0, box.y0)
            text = box_caption(box.curve_index, n - 1)
            painter.setPen(QColor("#000000"))
            painter.drawText(QPointF(sx + 4, sy + 15), text)
            painter.setPen(QColor("#ffffff") if i == self._selected_box else curve_color(box.curve_index))
            painter.drawText(QPointF(sx + 3, sy + 14), text)
        for i, curve in enumerate(self._curves):
            if curve is None or curve.is_empty:
                continue
            ax, ay = curve.point_at(min(curve.length * 0.02, curve.length))
            sx, sy = self._view.image_to_screen(ax, ay)
            painter.setPen(QColor("#000000"))
            painter.drawText(QPointF(sx + 7, sy - 5), "#%d" % (i + 1))
            painter.setPen(curve_color(i))
            painter.drawText(QPointF(sx + 6, sy - 6), "#%d" % (i + 1))

    # ------------------------------------------------------------------ #
    # 鼠标 / 键盘
    # ------------------------------------------------------------------ #
    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._rebuild_display()

    def wheelEvent(self, event):  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if event.modifiers() & Qt.ControlModifier:
            if self._array is None:
                return
            # Ctrl + 滚轮：以光标为中心缩放
            factor = 1.25 if delta > 0 else 1 / 1.25
            pos = event.position()
            self._view.zoom_at(pos.x(), pos.y(), factor)
            self._rebuild_display()
            self.update()
            return
        # 直接上下滚动：切换上一张 / 下一张图片
        self.imageStepRequested.emit(-1 if delta > 0 else 1)
        event.accept()

    def _hit_curve(self, image_pt, tol_px: float = 8.0):
        best, best_d = -1, float("inf")
        tol = tol_px / max(self._view.scale, 1e-6)
        for i, curve in enumerate(self._curves):
            if curve is None or curve.is_empty:
                continue
            _s, d = curve.project(image_pt)
            if d < best_d:
                best, best_d = i, d
        if best_d <= tol:
            return best
        return -1

    def _hit_box(self, image_pt):
        x, y = image_pt
        for i in range(len(self._boxes) - 1, -1, -1):
            box = self._boxes[i]
            if box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1:
                return i
        return -1

    def mousePressEvent(self, event):  # noqa: N802
        self.setFocus(Qt.MouseFocusReason)
        if self._array is None:
            return
        pos = event.position()
        image_pt = self._view.screen_to_image(pos.x(), pos.y())
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._space_down):
            self._panning = True
            self._pan_origin = (pos.x(), pos.y())
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.RightButton:
            idx = self._hit_curve(image_pt)
            self.select_curve(idx)
            self.statusMessage.emit("已选中曲线 #%d" % (idx + 1) if idx >= 0 else "未选中曲线")
            return
        if event.button() != Qt.LeftButton:
            return
        if self._mode == self.MODE_DRAW:
            if event.modifiers() & Qt.ControlModifier:
                idx = self._hit_curve(image_pt)
                self.select_curve(idx)
                self.statusMessage.emit("已选中曲线 #%d" % (idx + 1) if idx >= 0 else "未选中曲线")
                return
            self._drawing = True
            self._draft = [self._clamp_point(image_pt)]
            self.update()
        else:
            idx = self._hit_box(image_pt)
            if idx >= 0:
                self.select_box(idx)
                self._drag_box = idx
                box = self._boxes[idx]
                self._drag_grab = (image_pt[0] - box.x0, image_pt[1] - box.y0)
                self.setCursor(Qt.SizeAllCursor)
            else:
                self.select_box(-1)

    def mouseMoveEvent(self, event):  # noqa: N802
        pos = event.position()
        if self._array is not None:
            ix, iy = self._view.screen_to_image(pos.x(), pos.y())
            self.cursorMoved.emit(float(ix), float(iy))
        if self._panning and self._pan_origin is not None:
            dx = pos.x() - self._pan_origin[0]
            dy = pos.y() - self._pan_origin[1]
            self._pan_origin = (pos.x(), pos.y())
            self._view.pan_pixels(dx, dy)
            self.update()
            return
        if self._drawing:
            image_pt = self._clamp_point(self._view.screen_to_image(pos.x(), pos.y()))
            if not self._draft or math.hypot(image_pt[0] - self._draft[-1][0],
                                             image_pt[1] - self._draft[-1][1]) >= 1.2:
                self._draft.append(image_pt)
                self.update()
            return
        if self._drag_box >= 0:
            self._move_box_to(self._drag_box, self._view.screen_to_image(pos.x(), pos.y()))
            return

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self._panning and event.button() in (Qt.MiddleButton, Qt.LeftButton):
            self._panning = False
            self.unsetCursor()
            return
        if self._drawing and event.button() == Qt.LeftButton:
            self._drawing = False
            pts = np.asarray(self._draft, dtype=np.float64)
            self._draft = []
            if len(pts) >= 2:
                self.curveCommitted.emit(pts)
            elif len(pts) == 1:
                self.statusMessage.emit("曲线太短，已忽略（请按住左键拖动绘制）")
            self.update()
            return
        if self._drag_box >= 0 and event.button() == Qt.LeftButton:
            self._drag_box = -1
            self.unsetCursor()
            self.boxEditFinished.emit()

    def keyPressEvent(self, event):  # noqa: N802
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():        # 长按 Enter 不重复触发
                self.confirmRequested.emit()
            event.accept()
            return
        if key == Qt.Key_Space:
            self._space_down = True
            self.setCursor(Qt.OpenHandCursor)
            return
        arrows = (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down)
        if key in arrows:
            step = 10.0 if event.modifiers() & Qt.ShiftModifier else 1.0
            dx = -step if key == Qt.Key_Left else (step if key == Qt.Key_Right else 0.0)
            dy = -step if key == Qt.Key_Up else (step if key == Qt.Key_Down else 0.0)
            vertical = key in (Qt.Key_Up, Qt.Key_Down)
            if vertical and not (event.modifiers() & Qt.ControlModifier):
                # 上/下方向键：按阶段循环推进 / 回退
                self.stepRequested.emit(-1 if key == Qt.Key_Up else 1)
                event.accept()
                return
            if self._selected_box >= 0 and self._selected_box < len(self._boxes):
                # 左/右方向键、Ctrl+上/下方向键：微调裁切框（1 像素，Shift 为 10 像素）
                self.nudge_box(self._selected_box, dx, dy)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key_Space:
            self._space_down = False
            self.unsetCursor()
        super().keyReleaseEvent(event)

    # ------------------------------------------------------------------ #
    # 编辑
    # ------------------------------------------------------------------ #
    def _clamp_point(self, point):
        w, h = self.image_size
        x = min(max(float(point[0]), 0.0), float(w))
        y = min(max(float(point[1]), 0.0), float(h))
        return (x, y)

    def _curve_of_box(self, box: CropBox):
        return self._curve_obj(int(box.curve_index))

    def _apply_box_position(self, index: int, x0: int, y0: int, center=None) -> None:
        box = self._boxes[index]
        w, h = self.image_size
        allow_out = self._plans_allow_out_of_bounds()
        nx = clamp_box_start(int(x0), w, self._box_size, allow_out)
        ny = clamp_box_start(int(y0), h, self._box_size, allow_out)
        box.x0, box.y0 = nx, ny
        if center is not None:
            box.center = (float(center[0]), float(center[1]))
        else:
            box.center = box.actual_center

    def _plans_allow_out_of_bounds(self) -> bool:
        return bool(getattr(self, "_allow_out_of_bounds", False))

    def set_allow_out_of_bounds(self, enabled: bool) -> None:
        self._allow_out_of_bounds = bool(enabled)

    def _move_box_to(self, index: int, image_pt) -> None:
        box = self._boxes[index]
        if self._snap:
            curve = self._curve_of_box(box)
            if curve is not None and not curve.is_empty:
                s, _d = curve.project(image_pt)
                cx, cy = curve.point_at(s)
                self._apply_box_position(index, int(math.floor(cx - self._box_size / 2.0 + 0.5)),
                                         int(math.floor(cy - self._box_size / 2.0 + 0.5)),
                                         center=(cx, cy))
                self.boxGeometryChanged.emit()
                self.update()
                return
        gx, gy = self._drag_grab
        self._apply_box_position(index, int(math.floor(image_pt[0] - gx + 0.5)),
                                 int(math.floor(image_pt[1] - gy + 0.5)))
        self.boxGeometryChanged.emit()
        self.update()

    def nudge_box(self, index: int, dx: float, dy: float) -> None:
        box = self._boxes[index]
        if self._snap:
            curve = self._curve_of_box(box)
            if curve is not None and not curve.is_empty:
                cx, cy = box.actual_center
                s, _d = curve.project((cx + dx, cy + dy))
                ncx, ncy = curve.point_at(s)
                self._apply_box_position(index, int(math.floor(ncx - self._box_size / 2.0 + 0.5)),
                                         int(math.floor(ncy - self._box_size / 2.0 + 0.5)),
                                         center=(ncx, ncy))
                self.boxGeometryChanged.emit()
                self.boxEditFinished.emit()
                self.update()
                return
        self._apply_box_position(index, box.x0 + int(round(dx)), box.y0 + int(round(dy)))
        self.boxGeometryChanged.emit()
        self.boxEditFinished.emit()
        self.update()
