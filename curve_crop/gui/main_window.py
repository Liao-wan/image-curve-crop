"""主窗口：两阶段工作流（画曲线 -> 检查与调整裁切框 -> 导出）。"""
from __future__ import annotations

import traceback
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QFont, QKeySequence, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QProgressBar, QPushButton,
                               QSplitter, QToolBar, QVBoxLayout, QWidget)

from ..exporter import build_tile, format_interval, format_intervals, padding_info, padding_text
from ..pipeline import collect_tile_jobs, target_files
from ..planner import DEFAULT_BOX_SIZE
from ..project import (PROJECT_FILENAME, ImageStatus, Project, status_label)
from .canvas import ImageCanvas
from .panels import ImageListPanel, PreviewPanel, array_to_pixmap
from .workers import ExportWorker, LoadImageWorker, PlanWorker, PreviewWorker, ScanWorker

APP_TITLE = "图片曲线标注与裁切工具"
DEFAULT_OUT_NAME = "裁切结果_1024"
MAX_PREVIEW_TILES = 300
THUMB_CACHE_LIMIT = 256      # 缩略图有限缓存（按需淘汰）
BIG_CACHE_LIMIT = 8


class MainWindow(QMainWindow):
    def __init__(self, folder=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("%s v1.0（本地离线处理）" % APP_TITLE)
        self.resize(1560, 960)

        self.project = None
        self.current = -1
        self.image = None
        self.phase = "idle"          # idle | draw | adjust
        self._load_token = 0
        self._tile_jobs = []
        self._box_rows = {}
        self._row_boxes = {}
        self._pending_issues = []

        self._scan_worker = None
        self._plan_worker = None
        self._export_worker = None
        self._load_worker = None
        self._preview_worker = None
        self._merge_project = None
        self._preview_token = 0
        self._preview_keys = []
        self._preview_captions = []
        self._preview_infos = []
        self._preview_warnings = []
        self._thumb_cache = OrderedDict()
        self._big_cache = OrderedDict()
        self._export_advance = None
        self._busy = False
        self._confirming = False

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.save_project)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self.rebuild_previews)

        self._build_ui()
        self._update_actions()
        self.set_status("请点击工具栏「选择文件夹」开始。")
        if folder:
            QTimer.singleShot(0, lambda: self.open_folder_path(folder))

    # ================================================================== #
    # 界面搭建
    # ================================================================== #
    def _build_ui(self) -> None:
        self.canvas = ImageCanvas()
        self.canvas.curveCommitted.connect(self.on_curve_committed)
        self.canvas.boxGeometryChanged.connect(self.on_box_geometry_changed)
        self.canvas.boxEditFinished.connect(self.on_box_edit_finished)
        self.canvas.selectionChanged.connect(self.on_canvas_selection)
        self.canvas.confirmRequested.connect(self.on_confirm)
        self.canvas.stepRequested.connect(self.on_step)
        self.canvas.imageStepRequested.connect(self.on_image_step)
        self.canvas.statusMessage.connect(self.flash)
        self.canvas.cursorMoved.connect(self.on_cursor_moved)

        self.list_panel = ImageListPanel()
        self.list_panel.imageSelected.connect(self.select_image)
        self.list_panel.filterChanged.connect(self.on_filter_changed)

        self.preview = PreviewPanel()
        self.preview.tileSelected.connect(self.on_tile_selected)

        self.info_bar = QLabel("-")
        self.info_bar.setWordWrap(True)
        self.info_bar.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.warn_bar = QLabel("")
        self.warn_bar.setWordWrap(True)
        self.warn_bar.setStyleSheet("color:#ffab00;")

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(2, 2, 2, 2)
        cl.addWidget(self.info_bar)
        cl.addWidget(self.canvas, 1)
        cl.addWidget(self.warn_bar)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(2, 2, 2, 2)
        rl.addWidget(self.preview, 1)
        rl.addWidget(self._build_phase_panel())

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.list_panel)
        splitter.addWidget(center)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([300, 820, 440])
        self.setCentralWidget(splitter)

        self._build_toolbar()
        self._build_statusbar()

    def _build_phase_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        g1 = QGroupBox("阶段一：画曲线")
        v1 = QVBoxLayout(g1)
        self.btn_undo = QPushButton("撤销上一条曲线")
        self.btn_delete_curve = QPushButton("删除选中曲线")
        self.btn_clear = QPushButton("清空曲线重画")
        self.btn_finish = QPushButton("完成曲线并生成裁切预览")
        self.btn_finish.setToolTip("对当前图片生成最少量的 1024×1024 裁切框（快捷键 Enter）")
        self.btn_undo.clicked.connect(self.on_undo_curve)
        self.btn_delete_curve.clicked.connect(self.on_delete_curve)
        self.btn_clear.clicked.connect(self.on_clear_curves)
        self.btn_finish.clicked.connect(self.on_finish_curves)
        for b in (self.btn_undo, self.btn_delete_curve, self.btn_clear, self.btn_finish):
            v1.addWidget(b)
        layout.addWidget(g1)

        g2 = QGroupBox("阶段二：检查与调整裁切框")
        v2 = QVBoxLayout(g2)
        self.btn_back = QPushButton("返回修改曲线")
        self.btn_regen = QPushButton("重新生成裁切框")
        self.btn_export = QPushButton("确认并导出当前图片")
        self.btn_export.setToolTip("导出当前图片的小图（会先确认并检查覆盖情况），导出完成后自动切换到下一张。\n"
                                   "快捷键 Enter / 下箭头：保存并导出，不弹成功提示（失败才提示）")
        self.btn_skip = QPushButton("跳过当前图片")
        self.btn_skip.setToolTip("标记为已跳过并跳到下一张；未绘制曲线时按 Enter 等同于本操作")
        self.btn_back.clicked.connect(self.on_back_to_curves)
        self.btn_regen.clicked.connect(self.on_regenerate)
        self.btn_export.clicked.connect(lambda: self.on_export_current())
        self.btn_skip.clicked.connect(self.on_skip_image)
        for b in (self.btn_back, self.btn_regen, self.btn_export, self.btn_skip):
            v2.addWidget(b)
        layout.addWidget(g2)

        hint = QLabel(
            "快捷键：Enter＝阶段确认（阶段一生成裁切框，未画曲线时＝跳过当前图片；阶段二导出并跳到下一张）。\n"
            "↑/↓＝按阶段循环推进/回退（未划线 → 已划线 → 阶段二 → 保存并导出 → 下一张），全程无确认弹窗。\n"
            "鼠标滚轮＝上一张/下一张图片（Ctrl+滚轮缩放）；←/→、Ctrl+↑/↓＝微调裁切框 1 像素（Shift 为 10 像素）。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#888;")
        layout.addWidget(hint)

        g3 = QGroupBox("批量")
        v3 = QVBoxLayout(g3)
        self.btn_export_all = QPushButton("导出全部已生成裁切框的图片")
        self.btn_export_all.clicked.connect(self.on_export_all)
        v3.addWidget(self.btn_export_all)

        self.btn_clear_unplanned = QPushButton("清除未生成裁切框的曲线")
        self.btn_clear_unplanned.setToolTip(
            "一次性清除所有「已画曲线但还没生成裁切框」的图片上的曲线，并把它们重置为「未处理」；\n"
            "已经生成过裁切框（含已导出）的图片不受影响。")
        self.btn_clear_unplanned.clicked.connect(self.on_clear_unplanned_curves)
        v3.addWidget(self.btn_clear_unplanned)
        layout.addWidget(g3)
        return panel

    def _build_toolbar(self) -> None:
        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        self.addToolBar(tb)

        act_folder = QAction("选择文件夹", self)
        act_folder.triggered.connect(self.choose_folder)
        tb.addAction(act_folder)

        act_project = QAction("重新载入项目", self)
        act_project.triggered.connect(self.reload_project)
        tb.addAction(act_project)

        tb.addSeparator()

        act_fit = QAction("适应窗口", self)
        act_fit.setShortcut(QKeySequence("F"))
        act_fit.triggered.connect(lambda: self.canvas.fit_to_window())
        tb.addAction(act_fit)

        act_zoom_in = QAction("放大", self)
        act_zoom_in.triggered.connect(lambda: self.canvas.zoom_by(1.25))
        tb.addAction(act_zoom_in)

        act_zoom_out = QAction("缩小", self)
        act_zoom_out.triggered.connect(lambda: self.canvas.zoom_by(1 / 1.25))
        tb.addAction(act_zoom_out)

        tb.addSeparator()
        self.chk_snap = QCheckBox("裁切框吸附到曲线")
        self.chk_snap.setChecked(True)
        self.chk_snap.toggled.connect(self.on_snap_toggled)
        tb.addWidget(self.chk_snap)

        self.chk_oob = QCheckBox("允许越界（镜像补齐，中心严格落在曲线上）")
        self.chk_oob.setChecked(False)
        self.chk_oob.toggled.connect(self.on_oob_toggled)
        tb.addWidget(self.chk_oob)

        self.chk_auto_next = QCheckBox("导出后自动跳到下一张未处理图片")
        self.chk_auto_next.setChecked(True)
        self.chk_auto_next.toggled.connect(self.on_auto_next_toggled)
        tb.addWidget(self.chk_auto_next)

        act_undo = QAction("撤销曲线", self)
        act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        act_undo.triggered.connect(self.on_undo_curve)
        self.addAction(act_undo)

        act_del = QAction("删除选中曲线", self)
        act_del.setShortcut(QKeySequence("Delete"))
        act_del.triggered.connect(self.on_delete_curve)
        self.addAction(act_del)

        # 阶段确认快捷键 Enter：
        #   阶段一 -> 完成曲线并生成裁切预览；阶段二 -> 确认并导出（导出完成后自动跳下一张）
        self.act_confirm = QAction("阶段确认", self)
        self.act_confirm.setShortcuts([QKeySequence("Return"), QKeySequence("Enter")])
        self.act_confirm.triggered.connect(self.on_confirm)
        self.addAction(self.act_confirm)

    def _build_statusbar(self) -> None:
        self.status_label = QLabel("就绪")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.progress)

    # ================================================================== #
    # 小工具
    # ================================================================== #
    @property
    def entry(self):
        if self.project is None or self.current < 0 or self.current >= len(self.project.images):
            return None
        return self.project.images[self.current]

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def flash(self, text: str) -> None:
        self.statusBar().showMessage(text, 4000)

    def show_progress(self, value: int, total: int) -> None:
        self.progress.setVisible(True)
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(value)

    def hide_progress(self) -> None:
        self.progress.setVisible(False)
        self.progress.setValue(0)

    def set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = bool(busy)
        self.setEnabled(not busy)
        if busy:
            self.set_status(text or "处理中…")
        else:
            self.hide_progress()

    def save_project(self) -> None:
        if self.project is None:
            return
        try:
            self.project.save()
        except Exception as exc:  # noqa: BLE001
            self.flash("项目保存失败：%s" % exc)

    def schedule_save(self) -> None:
        self._save_timer.start()

    # ================================================================== #
    # 打开 / 扫描 / 恢复
    # ================================================================== #
    def choose_folder(self) -> None:
        start = self.project.folder if self.project else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择图片文件夹", start)
        if folder:
            self.open_folder_path(folder)

    def open_folder_path(self, folder) -> None:
        folder = str(Path(folder))
        project_file = Path(folder) / PROJECT_FILENAME
        if project_file.is_file():
            box = QMessageBox(self)
            box.setWindowTitle("发现已有项目")
            box.setText("该文件夹中存在项目文件：\n%s\n\n是否恢复上次未完成的工作？" % project_file)
            b_restore = box.addButton("恢复项目", QMessageBox.AcceptRole)
            b_rescan = box.addButton("重新扫描（放弃已有标注）", QMessageBox.DestructiveRole)
            box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is b_restore:
                self.load_project_file(folder, project_file)
                return
            if box.clickedButton() is not b_rescan:
                return
        self.start_scan(folder, None)

    def reload_project(self) -> None:
        if self.project is None:
            self.choose_folder()
            return
        project_file = self.project.project_path
        if not project_file.is_file():
            QMessageBox.information(self, "提示", "当前文件夹没有项目文件：\n%s" % project_file)
            return
        self.load_project_file(self.project.folder, project_file)

    def load_project_file(self, folder, project_file) -> None:
        try:
            project = Project.load(project_file, folder=folder)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "项目文件损坏", "无法读取项目文件：\n%s\n\n将重新扫描文件夹。" % exc)
            self.start_scan(folder, None)
            return
        self._pending_issues = project.verify_files()
        self.start_scan(folder, project)

    def start_scan(self, folder, merge_project) -> None:
        self._merge_project = merge_project
        out_dir = merge_project.out_dir if merge_project is not None else Path(folder) / DEFAULT_OUT_NAME
        self.set_busy(True, "正在扫描文件夹…")
        self.show_progress(0, 1)
        self._scan_worker = ScanWorker(folder, out_dir, self)
        self._scan_worker.progress.connect(lambda i, t, n: self.show_progress(i, t))
        self._scan_worker.finished_ok.connect(lambda entries: self.on_scan_done(folder, entries, merge_project))
        self._scan_worker.failed.connect(self.on_worker_failed)
        self._scan_worker.start()

    def on_scan_done(self, folder, entries, merge_project) -> None:
        self.set_busy(False)
        self.hide_progress()
        if merge_project is None:
            project = Project(folder=folder)
            project.images = entries
            project.allow_out_of_bounds = self.chk_oob.isChecked()
            project.auto_next = self.chk_auto_next.isChecked()
            project.snap_to_curve = self.chk_snap.isChecked()
            self.project = project
            self.save_project()
            self.current = -1
        else:
            project = merge_project
            self.project = project
            self._merge_entries(project, entries)
            self._report_issues(project)
        self.chk_oob.setChecked(bool(project.allow_out_of_bounds))
        self.chk_auto_next.setChecked(bool(project.auto_next))
        self.chk_snap.setChecked(bool(project.snap_to_curve))
        self.canvas.set_snap(project.snap_to_curve)
        self.canvas.set_box_size(project.box_size)
        self.canvas.set_allow_out_of_bounds(project.allow_out_of_bounds)
        self.list_panel.populate(project, max(0, project.current))
        if not project.images:
            QMessageBox.information(self, "提示", "该文件夹中没有找到 JPG/JPEG 图片。")
            self._update_actions()
            return
        index = project.current if 0 <= project.current < len(project.images) else 0
        self.current = -1
        self.select_image(index)
        self._update_actions()

    def _merge_entries(self, project, disk_entries) -> None:
        """把磁盘现状合并进已有项目：保留标注数据，更新尺寸/指纹，标记缺失文件。"""
        old = {e.rel_path: e for e in project.images}
        merged = []
        for e in disk_entries:
            prev = old.get(e.rel_path)
            if prev is not None:
                prev.width = e.width
                prev.height = e.height
                prev.file_size = e.file_size
                prev.mtime = e.mtime
                prev.fingerprint = e.fingerprint
                if prev.status == ImageStatus.ERROR.value and not prev.error.startswith("文件"):
                    prev.status = ImageStatus.UNPROCESSED.value
                    prev.error = ""
                merged.append(prev)
            else:
                merged.append(e)
        for entry in project.images:
            if entry.rel_path not in {e.rel_path for e in disk_entries}:
                entry.status = ImageStatus.ERROR.value
                entry.error = "文件已被移动或删除"
                merged.append(entry)
        project.images = merged

    def _report_issues(self, project) -> None:
        issues = self._pending_issues
        lines = []
        for issue in issues:
            if issue["kind"] == "missing":
                issue["entry"].status = ImageStatus.ERROR.value
                issue["entry"].error = "文件已被移动或删除"
                lines.append("· 文件已不存在：%s（已标记为「读取失败」，可跳过）" % issue["entry"].rel_path)
            elif issue["kind"] == "changed":
                issue["entry"].status = ImageStatus.UNPROCESSED.value
                issue["entry"].error = "文件内容已变化，请重新确认标注"
                lines.append("· 文件内容已变化：%s（已重置为「未处理」）" % issue["entry"].rel_path)
        if lines:
            QMessageBox.warning(self, "项目校验提示",
                                "检测到以下变化：\n\n%s\n\n共 %d 项。" % ("\n".join(lines), len(lines)))

    # ================================================================== #
    # 选择图片 / 载入
    # ================================================================== #
    def select_image(self, index: int) -> None:
        if self.project is None or index < 0 or index >= len(self.project.images):
            return
        if index == self.current and self.image is not None:
            return
        self.save_project()
        self.current = index
        self.project.current = index
        entry = self.entry
        if entry.status == ImageStatus.UNPROCESSED.value:
            entry.status = ImageStatus.DRAWING.value
        self.image = None
        self.canvas.set_image(None)
        self.canvas.set_curves([])
        self.canvas.set_boxes([])
        self.canvas.set_plans([])
        self.preview.clear()
        self._tile_jobs = []
        self._set_phase("adjust" if entry.boxes else "draw", refresh=False)
        self._refresh_info()
        self._update_actions()
        self.list_panel.populate(self.project, index)
        if entry.status == ImageStatus.ERROR.value:
            self.warn_bar.setText("该图片读取失败：%s\n可点击「跳过当前图片」继续。" % entry.error)
        self._load_token += 1
        self._load_worker = LoadImageWorker(self._load_token, entry.path(self.project.folder), self)
        self._load_worker.loaded.connect(self.on_image_loaded)
        self._load_worker.start()
        self.set_status("正在载入图片：%s" % entry.name)

    def on_image_loaded(self, token, array, error, meta) -> None:
        if token != self._load_token:
            return
        entry = self.entry
        if entry is None:
            return
        if array is None:
            entry.status = ImageStatus.ERROR.value
            entry.error = error
            self.image = None
            QMessageBox.warning(self, "读取失败",
                                "图片读取失败：\n%s\n\n可点击「跳过当前图片」继续处理后面的图片。" % error)
            self._refresh_info()
            self._update_actions()
            self.list_panel.populate(self.project, self.current)
            return
        self.image = array
        entry.width = int(array.shape[1])
        entry.height = int(array.shape[0])
        self.canvas.set_image(array)
        self.canvas.set_box_size(self.project.box_size)
        self.canvas.set_allow_out_of_bounds(self.project.allow_out_of_bounds)
        self.canvas.fit_to_window()
        self._refresh_canvas()
        self._refresh_info()
        self.schedule_save()
        self._schedule_preview()
        self.set_status("已载入：%s（%d×%d）" % (entry.name, entry.width, entry.height))

    def on_filter_changed(self, value: str) -> None:
        self.list_panel.set_filter(value)
        if self.project is not None:
            self.list_panel.populate(self.project, self.current)

    def on_cursor_moved(self, x: float, y: float) -> None:
        if self.image is None:
            return
        self.flash("原图坐标：%.1f, %.1f    缩放 %.0f%%" % (x, y, self.canvas.view_transform.scale * 100))

    # ================================================================== #
    # 界面刷新
    # ================================================================== #
    def _refresh_info(self) -> None:
        entry = self.entry
        if entry is None:
            self.info_bar.setText("-")
            return
        phase_text = {"draw0": "阶段一：画曲线（未划线）",
                      "draw1": "阶段一：画曲线（已划线 %d 条）" % len(entry.curves),
                      "adjust": "阶段二：检查与调整裁切框%s" % ("（已手工调整）" if entry.manual else ""),
                      }.get(self.current_stage(), "")
        extra = ""
        if entry.boxes:
            extra = " | 裁切框 %d 个" % len(entry.boxes)
        self.info_bar.setText(
            "图片 %d/%d：%s   %d×%d   状态：%s   %s   曲线 %d 条%s"
            % (self.current + 1, len(self.project.images), entry.name,
               entry.width, entry.height, status_label(entry.status), phase_text,
               len(entry.curves), extra))

    def _refresh_canvas(self) -> None:
        entry = self.entry
        if entry is None:
            return
        curves = entry.as_curves()
        self.canvas.set_curves(curves)
        self.canvas.set_boxes(entry.boxes if self.phase == "adjust" else [])
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        entry = self.entry
        if entry is None:
            return
        summary = entry.summarize(self.project.box_size)
        self.canvas.set_plans(summary.plans)
        self._update_warnings(summary)
        self._refresh_info()

    def _update_warnings(self, summary) -> None:
        messages = []
        for plan in summary.plans:
            if len(plan.gaps):
                messages.append("曲线 %d 存在未覆盖区段（共 %.1f 像素），请「重新生成裁切框」或调整裁切框。"
                                % (plan.curve_index + 1, plan.gap_length))
            if plan.overlap_length > 0:
                messages.append("曲线 %d 有 %.1f 像素的相邻小图重叠区段（画布上以橙色点划线标出）。"
                                % (plan.curve_index + 1, plan.overlap_length))
        for plan in summary.plans:
            for box in plan.boxes:
                if box.center_to_curve > 0.75:
                    messages.append("有裁切框中心偏离曲线 %.1f 像素（受图片边界限制，可勾选「允许越界」）。"
                                    % box.center_to_curve)
                    break
            else:
                continue
            break
        self.warn_bar.setText("\n".join(messages))
        if messages:
            self.warn_bar.setStyleSheet("color:#ffab00;")
        else:
            self.warn_bar.setText("覆盖检查：整条曲线均已被裁切框覆盖。")
            self.warn_bar.setStyleSheet("color:#69f0ae;")

    def _schedule_preview(self) -> None:
        self._preview_timer.start()

    def _cache_put(self, cache, key, value, limit) -> None:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)

    def rebuild_previews(self) -> None:
        """在后台线程裁切缩略图（与导出使用同一 build_tile），界面不阻塞。"""
        entry = self.entry
        if self.image is None or entry is None or not entry.boxes:
            self.preview.clear()
            self._tile_jobs = []
            self._update_actions()
            return
        jobs = collect_tile_jobs(entry, self.project.box_size)[:MAX_PREVIEW_TILES]
        self._tile_jobs = jobs
        summary = entry.summarize(self.project.box_size)
        plan_by_curve = {p.curve_index: p for p in summary.plans}
        self._preview_keys = []
        self._preview_captions = []
        self._preview_infos = []
        self._preview_warnings = []
        pending = []
        self._box_rows = {}
        self._row_boxes = {}
        for row, job in enumerate(jobs):
            box = job.box
            key = (entry.name, int(box.x0), int(box.y0), int(box.size))
            self._preview_keys.append(key)
            captions = ["C%02d-T%04d" % (job.curve_no, job.tile_no)]
            self._preview_captions.append(captions[0])
            cx, cy = box.actual_center
            pad = padding_info(box.x0, box.y0, box.size, entry.width, entry.height)
            new_iv = format_interval(*box.new_interval) if box.new_interval else "（无新增覆盖）"
            self._preview_infos.append(
                "%s / %s\n裁切中心 (%.1f, %.1f)   左上 (%d, %d)   尺寸 %d×%d\n"
                "覆盖弧长区间 %s\n本框新增弧长 %s\n边界补齐：%s\n中心到曲线距离 %.2f 像素"
                % (entry.name, captions[0], cx, cy, box.x0, box.y0, box.size, box.size,
                   format_intervals(box.intervals), new_iv, padding_text(pad), box.center_to_curve))
            warn = []
            if box.center_to_curve > 0.75:
                warn.append("中心偏离曲线 %.1f 像素（受图片边界限制）。" % box.center_to_curve)
            if box.new_interval is None:
                warn.append("该裁切框没有新增曲线覆盖内容，属于多余小图，建议删除或重新生成。")
            plan = plan_by_curve.get(int(box.curve_index))
            if plan is not None and len(plan.gaps):
                warn.append("所在曲线仍有未覆盖区段，共 %.1f 像素。" % plan.gap_length)
            self._preview_warnings.append("\n".join(warn))
            self._box_rows[id(box)] = row
            self._row_boxes[row] = row
            if key not in self._thumb_cache:
                pending.append(job)
        if pending:
            self._preview_token += 1
            token = self._preview_token
            self.preview.clear()
            self.set_status("正在后台生成裁切预览…")
            keys = []
            for job in pending:
                keys.append((entry.name, int(job.box.x0), int(job.box.y0), int(job.box.size)))
            self._preview_worker = PreviewWorker(token, self.image, pending, self.project.box_size, self)
            self._preview_worker.done.connect(
                lambda tok, tiles: self.on_preview_ready(tok, tiles, keys))
            self._preview_worker.start()
            self._update_actions()
            return
        self._apply_preview_tiles()

    def on_preview_ready(self, token, tiles, keys) -> None:
        if token != self._preview_token:
            return
        for tile, key in zip(tiles, keys):
            pix = array_to_pixmap(tile)
            self._cache_put(self._thumb_cache,
                            key, pix.scaled(150, 150, Qt.KeepAspectRatio, Qt.SmoothTransformation),
                            THUMB_CACHE_LIMIT)
        self._apply_preview_tiles()

    def _apply_preview_tiles(self) -> None:
        thumbs = [self._thumb_cache.get(k) for k in self._preview_keys]
        if any(t is None for t in thumbs):
            return
        self.preview.set_tiles(thumbs, self._preview_captions,
                               self._preview_infos, self._preview_warnings)
        self._update_actions()
        self.set_status("预览已更新（%d 个小图）。" % len(thumbs))

    def on_tile_selected(self, row: int) -> None:
        entry = self.entry
        if entry is None or self.image is None or row < 0 or row >= len(self._tile_jobs):
            return
        box = self._tile_jobs[row].box
        key = (entry.name, int(box.x0), int(box.y0), int(box.size))
        pix = self._big_cache.get(key)
        if pix is None:
            tile = build_tile(self.image, box.x0, box.y0, self.project.box_size)
            pix = array_to_pixmap(tile)
            self._cache_put(self._big_cache, key, pix, BIG_CACHE_LIMIT)
        else:
            self._big_cache.move_to_end(key)
        self.preview.set_big(pix)
        try:
            index = entry.boxes.index(box)
        except ValueError:
            index = -1
        if index >= 0 and self.phase == "adjust":
            self.canvas.select_box(index)

    def on_canvas_selection(self) -> None:
        if self.phase != "adjust":
            return
        index = self.canvas.selected_box_index()
        if index < 0:
            return
        entry = self.entry
        if entry is None or index >= len(entry.boxes):
            return
        row = self._box_rows.get(id(entry.boxes[index]))
        if row is not None:
            self.preview.select_row(row)
        self._update_actions()

    # ================================================================== #
    # 阶段切换与操作
    # ================================================================== #
    def _set_phase(self, phase: str, refresh: bool = True) -> None:
        self.phase = phase
        self.canvas.set_mode("draw" if phase == "draw" else "adjust")
        if refresh:
            self._refresh_canvas()
        self._update_actions()

    def _update_actions(self) -> None:
        entry = self.entry
        has_project = self.project is not None
        has_image = self.image is not None
        busy = (self._plan_worker is not None and self._plan_worker.isRunning()) or \
               (self._export_worker is not None and self._export_worker.isRunning())
        draw = self.phase == "draw" and has_image and not busy
        adjust = self.phase == "adjust" and has_image and not busy

        self.btn_undo.setEnabled(draw and bool(entry and entry.curves))
        self.btn_delete_curve.setEnabled(draw and self.canvas.selected_curve_index() >= 0)
        self.btn_clear.setEnabled(draw and bool(entry and entry.curves))
        self.btn_finish.setEnabled(draw and bool(entry and entry.curves))
        self.btn_back.setEnabled(adjust)
        self.btn_regen.setEnabled(adjust and bool(entry and entry.curves))
        self.btn_export.setEnabled(adjust and bool(entry and entry.boxes))
        self.btn_skip.setEnabled(has_project and has_image and not busy)
        self.btn_export_all.setEnabled(has_project and not busy and
                                       any(e.boxes for e in self.project.images))
        self.btn_clear_unplanned.setEnabled(
            has_project and not busy and self._unplanned_entries() != [])
        self.list_panel.setEnabled(has_project and not busy)
        self.canvas.setEnabled(has_image and not busy)
        self.preview.setEnabled(has_image and not busy)

    def on_snap_toggled(self, checked: bool) -> None:
        self.canvas.set_snap(checked)
        if self.project is not None:
            self.project.snap_to_curve = bool(checked)
            self.schedule_save()
        self.flash("裁切框拖动模式：%s" % ("吸附到曲线" if checked else "自由移动"))

    def on_oob_toggled(self, checked: bool) -> None:
        if self.project is not None:
            self.project.allow_out_of_bounds = bool(checked)
            self.canvas.set_allow_out_of_bounds(bool(checked))
            self.schedule_save()
        self.flash("越界策略：%s" % ("允许镜像补齐（中心严格在曲线上）" if checked else "裁切框不超出原图"))

    def on_auto_next_toggled(self, checked: bool) -> None:
        if self.project is not None:
            self.project.auto_next = bool(checked)
            self.schedule_save()

    # -- 阶段确认（Enter） ------------------------------------------------ #
    def on_confirm(self) -> None:
        """Enter 确认键。

        - 阶段一已画曲线 -> 生成裁切预览；阶段一未画曲线 -> 跳过当前图片；
        - 阶段二 -> 确认并导出，导出完成后自动切换到下一张未处理图片。
        """
        if self._confirming:            # 防止事件重入（模态对话框 / 嵌套事件循环）
            return
        if self._busy or self._worker_running():
            self.flash("正在处理中，请稍候…")
            return
        entry = self.entry
        if self.image is None or entry is None:
            self.flash("请先选择一张图片。")
            return
        self._confirming = True
        try:
            if self.phase == "draw":
                if entry.curves:
                    self.on_finish_curves()
                else:
                    # 没有画线时按 Enter：直接跳过当前图片（便于快速挑图）
                    self.flash("未绘制曲线，已按 Enter 跳过当前图片。")
                    self.on_skip_image()
            elif self.phase == "adjust":
                if entry.boxes:
                    self.on_export_current(advance="unprocessed", confirm=False)
                else:
                    self.flash("没有可导出的裁切框，已按 Enter 跳过当前图片。")
                    self.on_skip_image()
        finally:
            self._confirming = False

    def _worker_running(self) -> bool:
        """是否有关键后台任务（扫描/规划/导出）在运行。

        只读的载入与预览线程不阻塞确认操作，否则刚生成裁切框后会有一小段时间按 Enter 无反应。
        """
        for worker in (self._scan_worker, self._plan_worker, self._export_worker):
            if worker is not None and worker.isRunning():
                return True
        return False

    # -- 阶段循环推进（↑/↓）与图片切换（滚轮） ----------------------------- #
    def current_stage(self) -> str:
        """当前阶段：draw0 阶段一未划线 / draw1 阶段一已划线 / adjust 阶段二。"""
        entry = self.entry
        if entry is None:
            return "none"
        if self.phase == "adjust" and entry.boxes:
            return "adjust"
        return "draw1" if entry.curves else "draw0"

    def on_step(self, delta: int) -> None:
        """↑/↓：按「阶段一未划线 -> 阶段一已划线 -> 阶段二 -> 下一张」循环推进，全程无确认弹窗。

        - 未划线 + ↓：跳过当前图片，展示下一张（阶段一未划线）
        - 已划线 + ↓：生成裁切框，进入阶段二
        - 阶段二 + ↓：保存裁切框与项目，展示下一张
        - 阶段二 + ↑：返回修改曲线；阶段一 + ↑：上一张图片
        """
        if self._confirming or self._busy or self._worker_running():
            self.flash("正在处理中，请稍候…")
            return
        entry = self.entry
        if entry is None:
            self.flash("请先选择一张图片。")
            return
        self._confirming = True
        try:
            stage = self.current_stage()
            if delta > 0:
                if stage == "draw0":
                    self.flash("未划线，跳过 %s，展示下一张。" % entry.name)
                    self._mark_skipped(entry)
                    self._cycle_image(1, only_work=True)
                elif stage == "draw1":
                    if self.image is None:
                        self._start_plan()          # 图片仍在后台载入，先按曲线生成裁切框
                    else:
                        self.on_finish_curves()
                else:
                    self.save_project()
                    self.flash("已保存，正在导出：%s" % entry.name)
                    self.on_export_current(advance="work", confirm=False)
            elif stage == "adjust":
                self.on_back_to_curves()
            else:
                self._cycle_image(-1)
        finally:
            self._confirming = False

    def on_image_step(self, delta: int) -> None:
        """鼠标滚轮：上一张 / 下一张图片（首尾循环）。"""
        if self._busy or self._worker_running():
            return
        self._cycle_image(delta)

    def _cycle_image(self, delta: int, only_work: bool = False) -> None:
        """按列表顺序切换图片，首尾循环。

        only_work=True 时优先跳到尚未完成的图片（未处理/绘制中/待确认），
        没有则退回顺序切换。
        """
        project = self.project
        if project is None or not project.images:
            return
        n = len(project.images)
        if n == 1:
            self.select_image(0)
            return
        base = max(0, self.current)
        order = [(base + delta * k) % n for k in range(1, n + 1)]
        target = order[0]
        if only_work:
            done = (ImageStatus.DONE.value, ImageStatus.SKIPPED.value, ImageStatus.ERROR.value)
            target = next((i for i in order if project.images[i].status not in done), order[0])
        self.select_image(target)

    def _mark_skipped(self, entry) -> None:
        if entry.status != ImageStatus.DONE.value:
            entry.status = ImageStatus.SKIPPED.value
        self.save_project()
        self.list_panel.populate(self.project, self.current)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():        # 长按 Enter 不重复触发
                self.on_confirm()
            event.accept()
            return
        super().keyPressEvent(event)

    # -- 画曲线 ---------------------------------------------------------- #
    def on_curve_committed(self, points: np.ndarray) -> None:
        entry = self.entry
        if entry is None:
            return
        from ..geometry import simplify_points

        simplified = simplify_points(points, 0.6)
        if len(simplified) < 2:
            self.flash("曲线太短，已忽略")
            return
        entry.curves.append([[round(float(x), 3), round(float(y), 3)] for x, y in simplified])
        entry.status = ImageStatus.DRAWING.value
        entry.boxes = []
        self.canvas.set_curves(entry.as_curves())
        self.canvas.select_curve(len(entry.curves) - 1)
        self.canvas.set_boxes([])
        self.canvas.set_plans([])
        self.preview.clear()
        self._refresh_info()
        self._update_actions()
        self.list_panel.populate(self.project, self.current)
        self.schedule_save()
        self.flash("已添加曲线 #%d（共 %d 条）" % (len(entry.curves), len(entry.curves)))

    def on_undo_curve(self) -> None:
        entry = self.entry
        if entry is None or not entry.curves or self.phase != "draw":
            return
        entry.curves.pop()
        self._after_curve_change("已撤销上一条曲线，剩余 %d 条" % len(entry.curves))

    def on_delete_curve(self) -> None:
        entry = self.entry
        if entry is None or self.phase != "draw":
            return
        index = self.canvas.selected_curve_index()
        if index < 0 or index >= len(entry.curves):
            QMessageBox.information(self, "提示", "请先用右键或 Ctrl+左键点击要删除的曲线。")
            return
        entry.curves.pop(index)
        entry.boxes = [b for b in entry.boxes if int(b.curve_index) != index]
        for box in entry.boxes:
            if int(box.curve_index) > index:
                box.curve_index = int(box.curve_index) - 1
        self.canvas.select_curve(-1)
        self._after_curve_change("已删除曲线 #%d" % (index + 1))

    def on_clear_curves(self) -> None:
        entry = self.entry
        if entry is None or not entry.curves:
            return
        answer = QMessageBox.question(
            self, "确认清空", "确定要清空当前图片上的全部 %d 条曲线并重新绘制吗？\n裁切框也会一并清除。"
            % len(entry.curves), QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        entry.curves = []
        entry.boxes = []
        entry.manual = False
        self.canvas.select_curve(-1)
        self._after_curve_change("已清空曲线，请重新绘制")

    def _after_curve_change(self, message: str) -> None:
        entry = self.entry
        self.canvas.set_curves(entry.as_curves())
        self.canvas.set_boxes([] if self.phase == "draw" else entry.boxes)
        self.canvas.set_plans([])
        self.preview.clear()
        self._refresh_info()
        self._update_actions()
        self.list_panel.populate(self.project, self.current)
        self.schedule_save()
        self.set_status(message)

    # -- 生成裁切框 ------------------------------------------------------ #
    def on_finish_curves(self) -> None:
        entry = self.entry
        if entry is None or self.image is None:
            return
        if not entry.curves:
            QMessageBox.information(self, "提示", "请先在原图上绘制至少一条曲线（按住鼠标左键拖动）。")
            return
        self._start_plan()

    def on_regenerate(self) -> None:
        entry = self.entry
        if entry is None or not entry.curves:
            return
        if entry.manual:
            answer = QMessageBox.question(
                self, "确认重新生成", "重新生成会放弃手工调整过的裁切框位置，是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self._start_plan()

    def _start_plan(self) -> None:
        entry = self.entry
        if self._plan_worker is not None and self._plan_worker.isRunning():
            return
        self.set_status("正在计算裁切框…")
        self.show_progress(0, max(1, len(entry.curves)))
        self._plan_worker = PlanWorker(self.current, entry.as_curves(), entry.width, entry.height,
                                       self.project.box_size, self.project.allow_out_of_bounds, self)
        self._plan_worker.progress.connect(lambda i, t: self.show_progress(i, t))
        self._plan_worker.finished_ok.connect(self.on_plan_done)
        self._plan_worker.failed.connect(self.on_plan_failed)
        self._plan_worker.finished.connect(lambda: self.hide_progress())
        self._plan_worker.start()
        self._update_actions()

    def on_plan_done(self, index: int, plan) -> None:
        self.hide_progress()
        if index != self.current:
            self._update_actions()
            return
        entry = self.entry
        entry.boxes = []
        for curve_plan in plan.plans:
            entry.boxes.extend(curve_plan.boxes)
        entry.manual = False
        entry.status = ImageStatus.PENDING.value
        self._set_phase("adjust")
        self._refresh_canvas()
        self._schedule_preview()
        self.list_panel.populate(self.project, self.current)
        self.schedule_save()
        self._update_actions()
        total = len(entry.boxes)
        if plan.gaps:
            self.set_status("已生成 %d 个裁切框，但存在未覆盖区段，请检查！" % total)
        else:
            self.set_status("已生成 %d 个裁切框（整条曲线均被覆盖），请检查后导出。" % total)

    def on_plan_failed(self, index: int, message: str) -> None:
        self.hide_progress()
        self._update_actions()
        QMessageBox.critical(self, "生成失败", "裁切框生成失败：\n%s" % message)

    def on_box_geometry_changed(self) -> None:
        entry = self.entry
        if entry is None:
            return
        entry.manual = True
        if entry.status in (ImageStatus.PENDING.value, ImageStatus.DONE.value):
            entry.status = ImageStatus.PENDING.value
        self._refresh_summary()

    def on_box_edit_finished(self) -> None:
        entry = self.entry
        if entry is None:
            return
        entry.manual = True
        self._refresh_summary()
        self._schedule_preview()
        self.list_panel.populate(self.project, self.current)
        self.schedule_save()

    # -- 导出 ------------------------------------------------------------ #
    def on_back_to_curves(self) -> None:
        self._set_phase("draw")
        self.set_status("已返回曲线编辑；修改后请再次点击「完成曲线并生成裁切预览」。")

    def on_skip_image(self) -> None:
        entry = self.entry
        if entry is None:
            return
        self._mark_skipped(entry)
        self.flash("已跳过：%s" % entry.name)
        self._goto_next()

    def _goto_next(self) -> None:
        if self.project is None:
            return
        index = self.project.next_unprocessed(self.current)
        if index < 0:
            self.set_status("所有图片都已处理完毕。")
            return
        self.select_image(index)

    def on_export_current(self, advance=None, confirm: bool = True) -> None:
        """导出当前图片。

        advance: None 不跳转；"unprocessed" 跳到下一张未处理；"work" 跳到下一张未完成。
        confirm: True 总是显示导出确认框；False 仅在「已有同名文件」或「存在未覆盖区段」时提示。
        """
        if self.entry is None or not self.entry.boxes:
            return
        self._do_export([self.current], advance=advance, confirm=confirm)

    def _unplanned_entries(self) -> list:
        """已画曲线、但还没有生成裁切框的图片（不含已导出的图片）。"""
        if self.project is None:
            return []
        return [e for e in self.project.images
                if e.curves and not e.boxes and e.status != ImageStatus.DONE.value]

    def on_clear_unplanned_curves(self) -> None:
        """批量清除「未生成裁切框」图片上的曲线（需确认，不触碰已生成裁切框的图片）。"""
        targets = self._unplanned_entries()
        if not targets:
            QMessageBox.information(self, "提示", "没有需要清除的曲线：所有画过线的图片都已生成裁切框。")
            return
        answer = QMessageBox.question(
            self, "确认批量清除",
            "将清除 %d 张「已画曲线但未生成裁切框」图片上的全部曲线，并把它们重置为「未处理」。\n"
            "已生成裁切框（含已导出）的图片不会受影响。\n\n是否继续？" % len(targets),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        touched_current = False
        for entry in targets:
            entry.curves = []
            entry.manual = False
            entry.boxes = []
            if entry.status != ImageStatus.ERROR.value:
                entry.status = ImageStatus.UNPROCESSED.value
                entry.error = ""
            if entry is self.entry:
                touched_current = True
        self.save_project()
        if touched_current:
            self.canvas.set_curves([])
            self.canvas.set_boxes([])
            self.canvas.set_plans([])
            self.canvas.select_curve(-1)
            self.preview.clear()
            self._tile_jobs = []
            self._set_phase("draw", refresh=False)
            self._refresh_info()
            self._update_actions()
        self.list_panel.populate(self.project, max(0, self.current))
        self.flash("已清除 %d 张图片的曲线（已生成裁切框的图片未受影响）。" % len(targets))
        self.set_status("批量清除完成：%d 张图片已重置为「未处理」。" % len(targets))

    def on_export_all(self) -> None:
        if self.project is None:
            return
        indices = [i for i, e in enumerate(self.project.images) if e.boxes]
        if not indices:
            QMessageBox.information(self, "提示", "还没有任何图片生成过裁切框。")
            return
        self._do_export(indices)

    def _do_export(self, indices, advance=None, confirm: bool = True) -> None:
        project = self.project
        self._export_advance = None
        files = target_files(project, indices)
        existing = [f for f in files if f.exists()]
        total_tiles = len(files)
        summary_lines = []
        for i in indices[:5]:
            entry = project.images[i]
            summary_lines.append("  %s -> %d 个小图" % (entry.name, len(collect_tile_jobs(entry))))
        if len(indices) > 5:
            summary_lines.append("  … 等共 %d 张图片" % len(indices))

        overwrite = True
        # 显式按钮总是确认；键盘流程（Enter / 方向键）只在可能覆盖已有文件时才提示，避免静默覆盖
        if confirm or existing:
            box = QMessageBox(self)
            box.setWindowTitle("确认导出")
            box.setIcon(QMessageBox.Question)
            text = ("即将导出 %d 张图片、共 %d 个小图（严格 1024×1024）：\n%s\n\n输出目录：\n%s\n"
                    % (len(indices), total_tiles, "\n".join(summary_lines), project.out_dir))
            if existing:
                text += "\n注意：其中 %d 个文件已存在，不会静默覆盖。" % len(existing)
            box.setText(text)
            b_over = box.addButton("导出并覆盖已有文件", QMessageBox.AcceptRole)
            b_skip = box.addButton("导出（跳过已存在文件）", QMessageBox.ActionRole)
            box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_over:
                overwrite = True
            elif clicked is b_skip:
                overwrite = False
            else:
                return

        gap_warning = []
        for i in indices:
            s = project.images[i].summarize(project.box_size)
            if not s.ok:
                gap_warning.append(project.images[i].name)
        if gap_warning:
            answer = QMessageBox.question(
                self, "存在未覆盖区段",
                "以下图片仍有未被裁切框覆盖的曲线区段：\n%s\n\n仍然导出吗？"
                % "\n".join(gap_warning[:10]),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return

        self.set_busy(True, "正在导出…")
        self.show_progress(0, len(indices))
        self._export_advance = advance
        self._export_worker = ExportWorker(project, indices, overwrite, project.jpeg_quality, self)
        self._export_worker.progress.connect(lambda i, t, n: self.on_export_progress(i, t, n))
        self._export_worker.finished_ok.connect(self.on_export_done)
        self._export_worker.failed.connect(self.on_worker_failed)
        self._export_worker.start()

    def on_export_progress(self, i: int, total: int, name: str) -> None:
        self.show_progress(i, total)
        self.set_status("导出中 %d/%d：%s" % (i, total, name))

    def on_export_done(self, result) -> None:
        self.set_busy(False)
        self.hide_progress()
        self.save_project()
        self.list_panel.populate(self.project, self.current)
        self._refresh_summary()
        self._update_actions()
        if result["errors"]:
            # 仅在失败时弹窗；成功时只在状态栏提示，避免打断连续处理
            message = ("导出完成，但有 %d 个小图失败。\n输出目录：%s\nmanifest.csv 已更新。"
                       % (len(result["errors"]), self.project.out_dir))
            for name, err in result["errors"][:5]:
                message += "\n  %s：%s" % (name, err)
            QMessageBox.warning(self, "导出失败", message)
        else:
            self.flash("导出完成：%d 个小图" % len(result["files"]))
        text = "导出完成：%d 个小图 -> %s" % (len(result["files"]), self.project.out_dir)
        if result["skipped"]:
            text += "（跳过已存在 %d 个）" % len(result["skipped"])
        if result["errors"]:
            text += "（失败 %d 个）" % len(result["errors"])
        self.set_status(text)
        mode = self._export_advance
        if mode == "work":
            self._cycle_image(1, only_work=True)
        elif mode == "unprocessed" or self.project.auto_next:
            self._goto_next()
        self._export_advance = None

    def on_worker_failed(self, message: str) -> None:
        self.set_busy(False)
        self.hide_progress()
        self._update_actions()
        QMessageBox.critical(self, "错误", message)

    # ================================================================== #
    def closeEvent(self, event):  # noqa: N802
        # 等待所有后台线程结束，避免 Qt 在线程仍在运行时销毁对象
        for worker in (self._scan_worker, self._plan_worker, self._load_worker,
                       self._preview_worker, self._export_worker):
            if worker is not None and worker.isRunning():
                worker.wait(5000)
        self.save_project()
        super().closeEvent(event)
