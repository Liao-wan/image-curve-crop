"""离屏 GUI 端到端测试：扫描 -> 画曲线 -> 生成裁切框 -> 导出 -> 项目恢复。"""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image
from PySide6.QtTest import QTest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QMessageBox

from curve_crop.gui.main_window import MainWindow
from curve_crop.project import ImageStatus
from tests.conftest import make_image, save_image

pytestmark = pytest.mark.gui


def wait_for(app, condition, timeout=120.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def no_dialogs(monkeypatch):
    """自动化测试中屏蔽模态对话框。"""
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self.buttons()[0])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)


def _press(canvas, kind, x, y, button=Qt.LeftButton, buttons=Qt.LeftButton):
    event = QMouseEvent(kind, QPointF(x, y), button, buttons, Qt.NoModifier)
    if kind == QEvent.MouseButtonPress:
        canvas.mousePressEvent(event)
    elif kind == QEvent.MouseMove:
        canvas.mouseMoveEvent(event)
    else:
        canvas.mouseReleaseEvent(event)


def draw_curve(canvas, image_points):
    screen = [canvas.image_to_screen(p) for p in image_points]
    _press(canvas, QEvent.MouseButtonPress, *screen[0])
    for a, b in zip(screen[:-1], screen[1:]):
        for t in np.linspace(0.0, 1.0, 6)[1:]:
            _press(canvas, QEvent.MouseMove, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    _press(canvas, QEvent.MouseButtonRelease, *screen[-1])


@pytest.fixture
def window(qapp, tmp_path, no_dialogs):
    folder = tmp_path / "数据集"
    folder.mkdir()
    save_image(folder / "img2.jpg", make_image(1600, 1400, 1))
    save_image(folder / "img10.jpg", make_image(1400, 1300, 2))
    save_image(folder / "tiny.jpg", make_image(600, 500, 3))
    win = MainWindow(folder=str(folder))
    win.show()
    assert wait_for(qapp, lambda: win.project is not None and win.image is not None), "扫描/载入超时"
    yield win
    win.close()
    qapp.processEvents()


def test_window_scans_and_loads_first_image(qapp, window):
    assert len(window.project.images) == 3
    assert [e.name for e in window.project.images] == ["img2.jpg", "img10.jpg", "tiny.jpg"]
    assert window.phase == "draw"
    assert window.entry.status == ImageStatus.DRAWING.value
    assert window.canvas.image_size == (1600, 1400)


def test_draw_plan_export_flow(qapp, window, tmp_path):
    entry = window.entry
    draw_curve(window.canvas, [(200.0, 700.0), (1400.0, 700.0)])
    assert len(entry.curves) == 1
    assert entry.curves[0][0] == pytest.approx([200.0, 700.0], abs=0.01)

    window.on_finish_curves()
    assert wait_for(qapp, lambda: bool(entry.boxes) and window.phase == "adjust"), "生成裁切框超时"
    summary = entry.summarize()
    assert summary.ok, "存在未覆盖区段"
    for box in summary.boxes:
        assert box.center_to_curve <= 0.75
        assert box.size == 1024
    assert entry.status == ImageStatus.PENDING.value

    # 预览与导出使用同一套裁切逻辑
    assert wait_for(qapp, lambda: window.preview.thumb_list.count() == len(entry.boxes))

    window.on_export_current()
    assert wait_for(qapp, lambda: entry.status == ImageStatus.DONE.value
                    and window._export_worker is not None
                    and not window._export_worker.isRunning()), "导出超时"
    out_dir = window.project.out_dir
    files = sorted(p.name for p in out_dir.glob("*.jpg"))
    assert len(files) == len(entry.boxes)
    assert files[0].startswith("img2_C01_T")
    for name in files:
        with Image.open(out_dir / name) as img:
            assert img.size == (1024, 1024)
    assert (out_dir / "manifest.csv").is_file()
    assert window.project.project_path.is_file()

    # 导出后自动跳到下一张未处理图片
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "img10.jpg")


def test_small_image_flow(qapp, window):
    window.select_image(2)
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "tiny.jpg"
                    and window.image is not None)
    window.canvas.set_mode(window.canvas.MODE_DRAW)
    draw_curve(window.canvas, [(60.0, 60.0), (540.0, 440.0)])
    window.on_finish_curves()
    entry = window.entry
    assert wait_for(qapp, lambda: bool(entry.boxes) and window.phase == "adjust")
    assert entry.summarize().ok
    window.on_export_current()
    assert wait_for(qapp, lambda: entry.status == ImageStatus.DONE.value
                    and window._export_worker is not None
                    and not window._export_worker.isRunning())
    for name in [p.name for p in window.project.out_dir.glob("tiny*.jpg")]:
        with Image.open(window.project.out_dir / name) as img:
            assert img.size == (1024, 1024)


def test_project_recovery_after_restart(qapp, tmp_path, no_dialogs):
    folder = tmp_path / "恢复测试"
    folder.mkdir()
    save_image(folder / "a.jpg", make_image(1500, 1300, 1))
    win = MainWindow(folder=str(folder))
    win.show()
    assert wait_for(qapp, lambda: win.project is not None and win.image is not None)
    draw_curve(win.canvas, [(400.0, 650.0), (1100.0, 650.0)])
    win.save_project()
    curves = [list(c) for c in win.entry.curves]
    win.close()
    qapp.processEvents()

    win2 = MainWindow()
    win2.show()
    win2.open_folder_path(str(folder))
    assert wait_for(qapp, lambda: win2.project is not None and win2.image is not None)
    assert len(win2.project.images) == 1
    assert win2.entry.curves == curves
    assert win2.entry.status in (ImageStatus.DRAWING.value, ImageStatus.PENDING.value)
    win2.close()
    qapp.processEvents()


def test_skip_image_marks_status(qapp, window):
    entry = window.entry
    window.on_skip_image()
    assert entry.status == ImageStatus.SKIPPED.value
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name != entry.name)


# ---------------------------------------------------------------- Enter 确认 -- #
def test_enter_confirms_phase1_then_phase2_and_advances(qapp, window):
    """Enter 在阶段一生成裁切框、在阶段二导出，并自动切换到下一张。"""
    entry = window.entry
    window.chk_auto_next.setChecked(False)          # 即使关闭自动跳转，Enter 也必须切换下一张
    assert window.project.auto_next is False

    draw_curve(window.canvas, [(300.0, 700.0), (1300.0, 700.0)])
    window.on_confirm()                              # 阶段一：确认
    assert wait_for(qapp, lambda: bool(entry.boxes) and window.phase == "adjust"), "Enter 未生成裁切框"
    assert entry.status == ImageStatus.PENDING.value
    assert entry.summarize().ok

    window.on_confirm()                              # 阶段二：确认并导出
    assert wait_for(qapp, lambda: entry.status == ImageStatus.DONE.value
                    and window._export_worker is not None
                    and not window._export_worker.isRunning()), "Enter 未触发导出"
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "img10.jpg"),         "导出后没有自动切换到下一张"
    assert window.phase == "draw"


def test_enter_key_event_is_wired_to_confirm(qapp, window):
    """真实按键事件（QtTest）也必须触发阶段确认。"""
    from PySide6.QtTest import QTest

    entry = window.entry
    draw_curve(window.canvas, [(300.0, 700.0), (1300.0, 700.0)])
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key_Return)
    assert wait_for(qapp, lambda: bool(entry.boxes) and window.phase == "adjust"), "Enter 按键未生效"

    QTest.keyClick(window, Qt.Key_Return)            # 焦点在窗口上同样生效
    assert wait_for(qapp, lambda: entry.status == ImageStatus.DONE.value
                    and window._export_worker is not None
                    and not window._export_worker.isRunning())
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "img10.jpg")


def test_enter_without_curve_skips_image(qapp, window):
    """阶段一没有画线时按 Enter 直接跳过当前图片并切到下一张。"""
    entry = window.entry
    assert entry.curves == []
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key_Return)
    assert entry.boxes == []
    assert entry.status == ImageStatus.SKIPPED.value
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "img10.jpg"),         "未跳过并切换到下一张"
    assert window.phase == "draw"


def test_enter_works_after_auto_advance(qapp, window):
    """导出自动切到下一张后，新图片（0 条曲线）再按 Enter 仍能继续跳过，界面不会卡住。"""
    draw_curve(window.canvas, [(300.0, 700.0), (1300.0, 700.0)])
    window.on_confirm()                                  # 阶段一：生成
    assert wait_for(qapp, lambda: bool(window.entry.boxes) and window.phase == "adjust")
    window.on_confirm()                                  # 阶段二：导出并自动跳下一张
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "img10.jpg"
                    and window.image is not None), "导出后没有切换/载入下一张"
    assert window.phase == "draw" and window.entry.curves == []

    # 新图片没有画线：Enter 必须继续跳过，而不是无反应
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key_Return)
    assert wait_for(qapp, lambda: window.project.images[1].status == ImageStatus.SKIPPED.value), \
        "自动切换后 Enter 无反应（卡住）"
    assert wait_for(qapp, lambda: window.entry is not None and window.entry.name == "tiny.jpg")
    assert window.phase == "draw"


def test_enter_skip_walks_through_all_images(qapp, window):
    """连续按 Enter（不画线）可以一路跳过，直到提示全部处理完毕。"""
    window.canvas.setFocus()
    for expected in ("img10.jpg", "tiny.jpg"):
        QTest.keyClick(window.canvas, Qt.Key_Return)
        assert wait_for(qapp, lambda e=expected: window.entry is not None
                        and window.entry.name == e and window.image is not None), \
            "未跳到 %s" % expected
    QTest.keyClick(window.canvas, Qt.Key_Return)
    assert wait_for(qapp, lambda: "完毕" in window.status_label.text())
    assert all(e.status == ImageStatus.SKIPPED.value for e in window.project.images)
