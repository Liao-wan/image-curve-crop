"""侧栏面板：图片列表与裁切结果预览。"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QGroupBox, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..project import ImageStatus, status_label

__all__ = ["ImageListPanel", "PreviewPanel", "array_to_pixmap"]


STATUS_COLORS = {
    ImageStatus.UNPROCESSED.value: "#9aa0a6",
    ImageStatus.DRAWING.value: "#40c4ff",
    ImageStatus.PENDING.value: "#ffd740",
    ImageStatus.DONE.value: "#69f0ae",
    ImageStatus.SKIPPED.value: "#b0bec5",
    ImageStatus.ERROR.value: "#ff5252",
}


def array_to_pixmap(array: np.ndarray) -> QPixmap:
    h, w = int(array.shape[0]), int(array.shape[1])
    img = QImage(np.ascontiguousarray(array).data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img)


class ImageListPanel(QWidget):
    """左侧：图片列表 + 状态筛选 + 统计。"""

    imageSelected = Signal(int)
    filterChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.addWidget(QLabel("状态筛选："))
        self.filter_box = QComboBox()
        self.filter_box.addItem("全部", "all")
        for status in (ImageStatus.UNPROCESSED, ImageStatus.DRAWING, ImageStatus.PENDING,
                       ImageStatus.DONE, ImageStatus.SKIPPED, ImageStatus.ERROR):
            self.filter_box.addItem(status_label(status), status.value)
        self.filter_box.currentIndexChanged.connect(
            lambda _i: self.filterChanged.emit(self.filter_box.currentData()))
        top.addWidget(self.filter_box, 1)
        layout.addLayout(top)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setAlternatingRowColors(True)
        self.list.currentRowChanged.connect(self._on_row_changed)
        layout.addWidget(self.list, 1)

        self.stats = QLabel("-")
        self.stats.setWordWrap(True)
        font = QFont()
        font.setPointSize(9)
        self.stats.setFont(font)
        layout.addWidget(self.stats)

        self._rows = []
        self._filter = "all"

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._rows):
            self.imageSelected.emit(self._rows[row])

    def set_filter(self, value: str) -> None:
        self._filter = value

    def populate(self, project, current: int = 0, block: bool = True) -> None:
        if block:
            self.list.blockSignals(True)
        self.list.clear()
        self._rows = []
        keep_row = 0
        for index, entry in enumerate(project.images):
            if self._filter != "all" and entry.status != self._filter:
                continue
            item = QListWidgetItem("%4d  %s" % (index + 1, entry.name))
            item.setToolTip("%s\n%s  %dx%d\n%s" % (entry.name, status_label(entry.status),
                                                   entry.width, entry.height, entry.error or ""))
            item.setForeground(QColor(STATUS_COLORS.get(entry.status, "#ffffff")))
            self.list.addItem(item)
            self._rows.append(index)
            if index == current:
                keep_row = self.list.count() - 1
        if self._rows:
            self.list.setCurrentRow(keep_row)
        if block:
            self.list.blockSignals(False)
        self._update_stats(project)

    def _update_stats(self, project) -> None:
        counts = project.count_by_status()
        parts = ["%s %d" % (status_label(s), counts.get(s.value, 0))
                 for s in (ImageStatus.UNPROCESSED, ImageStatus.DRAWING, ImageStatus.PENDING,
                           ImageStatus.DONE, ImageStatus.SKIPPED, ImageStatus.ERROR)
                 if counts.get(s.value, 0)]
        total = len(project.images)
        done = counts.get(ImageStatus.DONE.value, 0)
        percent = (100.0 * done / total) if total else 0.0
        self.stats.setText("共 %d 张 | 已完成 %d（%.1f%%）\n%s" % (total, done, percent, "  ".join(parts)))

    def select_index(self, index: int) -> None:
        if index in self._rows:
            self.list.setCurrentRow(self._rows.index(index))

    def current_project_index(self) -> int:
        row = self.list.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return -1


class PreviewPanel(QWidget):
    """右侧：裁切结果缩略图 + 选中小图的大图预览（大图按需生成，避免占用内存）。"""

    tileSelected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)

        self.group_thumbs = QGroupBox("裁切结果缩略图")
        v1 = QVBoxLayout(self.group_thumbs)
        self.thumb_list = QListWidget()
        self.thumb_list.setViewMode(QListWidget.IconMode)
        self.thumb_list.setIconSize(QSize(150, 150))
        self.thumb_list.setGridSize(QSize(168, 195))
        self.thumb_list.setResizeMode(QListWidget.Adjust)
        self.thumb_list.setMovement(QListWidget.Static)
        self.thumb_list.setSpacing(3)
        self.thumb_list.currentRowChanged.connect(self._on_row_changed)
        v1.addWidget(self.thumb_list)
        layout.addWidget(self.group_thumbs, 3)

        self.group_big = QGroupBox("大图预览（1024x1024，与导出一致）")
        v2 = QVBoxLayout(self.group_big)
        self.big = QLabel("暂无裁切结果")
        self.big.setAlignment(Qt.AlignCenter)
        self.big.setMinimumHeight(280)
        self.big.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.big.setStyleSheet("background:#1e1f22;color:#9aa0a6;")
        v2.addWidget(self.big, 1)
        self.info = QLabel("-")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        font = QFont()
        font.setPointSize(9)
        self.info.setFont(font)
        v2.addWidget(self.info)
        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color:#ff6e40;")
        v2.addWidget(self.warning)
        layout.addWidget(self.group_big, 2)

        self._thumbs = []
        self._infos = []
        self._warnings = []
        self._big = None
        self._selected = -1

    def _on_row_changed(self, row: int) -> None:
        self._selected = row
        self._big = None
        self._update_big()
        if row >= 0:
            self.tileSelected.emit(row)

    def set_tiles(self, thumbs, captions, infos, warnings) -> None:
        self.thumb_list.blockSignals(True)
        self.thumb_list.clear()
        self._thumbs = list(thumbs)
        self._infos = list(infos)
        self._warnings = list(warnings)
        for pix, caption in zip(self._thumbs, captions):
            item = QListWidgetItem(caption)
            item.setIcon(pix)
            item.setTextAlignment(Qt.AlignHCenter)
            self.thumb_list.addItem(item)
        if self.thumb_list.count():
            self.thumb_list.setCurrentRow(0)
        else:
            self._selected = -1
        self.thumb_list.blockSignals(False)
        self._big = None
        self._update_big()

    def select_row(self, row: int) -> None:
        if row != self.thumb_list.currentRow():
            self.thumb_list.setCurrentRow(row)
        else:
            self._on_row_changed(row)

    def current_row(self) -> int:
        return self.thumb_list.currentRow()

    def set_big(self, pixmap) -> None:
        self._big = pixmap
        self._update_big()

    def update_info(self, row: int, text: str, warning: str) -> None:
        if 0 <= row < len(self._infos):
            self._infos[row] = text
            self._warnings[row] = warning
            if row == self._selected:
                self.info.setText(text)
                self.warning.setText(warning)

    def clear(self) -> None:
        self.set_tiles([], [], [], [])

    def _update_big(self) -> None:
        if self._big is not None and self._selected >= 0:
            self.big.setPixmap(self._big.scaled(self.big.size(), Qt.KeepAspectRatio,
                                                Qt.SmoothTransformation))
            self.big.setText("")
        else:
            self.big.setPixmap(QPixmap())
            self.big.setText("正在生成预览…" if self._selected >= 0 else "暂无裁切结果")
        if 0 <= self._selected < len(self._infos):
            self.info.setText(self._infos[self._selected])
            self.warning.setText(self._warnings[self._selected])
        else:
            self.info.setText("-")
            self.warning.setText("")

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._update_big()
