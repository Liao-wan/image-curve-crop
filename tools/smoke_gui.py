"""真实平台启动冒烟测试（打开窗口 -> 扫描 -> 自动关闭）。

用法：
    python tools/smoke_gui.py [图片文件夹] [--seconds 8]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", default=str(ROOT / "demo_images"))
    parser.add_argument("--seconds", type=float, default=8.0)
    args = parser.parse_args()

    from PySide6.QtCore import QTimer

    from curve_crop.gui.app import create_app
    from curve_crop.gui.main_window import MainWindow

    app = create_app([])
    window = MainWindow(folder=args.folder)
    window.show()
    state = {"ok": False}

    def check():
        if window.project is not None and window.image is not None:
            state["ok"] = True
            print("启动成功：%d 张图片，当前 %s，画布 %s，阶段 %s"
                  % (len(window.project.images), window.entry.name,
                     window.canvas.image_size, window.phase))
            app.quit()

    timer = QTimer()
    timer.timeout.connect(check)
    timer.start(200)
    QTimer.singleShot(int(args.seconds * 1000), app.quit)
    app.exec()
    window.close()
    if not state["ok"]:
        print("启动失败或超时")
    return 0 if state["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
