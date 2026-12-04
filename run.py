"""启动脚本：python run.py [图片文件夹]

本地离线运行的图片曲线标注与裁切工具。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    try:
        from curve_crop.gui.app import main as gui_main
    except ImportError as exc:  # pragma: no cover
        print("缺少依赖：%s" % exc)
        print("请先执行：pip install -r requirements.txt")
        return 2
    return gui_main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
