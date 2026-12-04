"""项目文件测试：保存 / 恢复 / 原子写 / 变更检测。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from curve_crop.geometry import Curve
from curve_crop.planner import plan_curve
from curve_crop.project import ImageStatus, Project, build_entries
from tests.conftest import make_image, save_image


def test_project_roundtrip(tmp_path):
    save_image(tmp_path / "a.jpg", make_image(1600, 1400, 1))
    entries = build_entries(tmp_path, out_dir=tmp_path / "裁切结果_1024")
    assert len(entries) == 1
    project = Project(folder=str(tmp_path))
    project.images = entries
    entry = entries[0]
    entry.curves = [[[600.0, 700.0], [1400.0, 700.0]]]
    curve = Curve(entry.curves[0])
    plan = plan_curve(curve, entry.width, entry.height)
    entry.boxes = list(plan.boxes)
    entry.status = ImageStatus.PENDING.value
    path = project.save()
    assert path.is_file()
    assert not list(tmp_path.glob("*.tmp"))

    loaded = Project.load(path, folder=tmp_path)
    item = loaded.images[0]
    assert item.name == "a.jpg"
    assert item.width == 1600 and item.height == 1400
    assert len(item.curves) == 1
    assert len(item.boxes) == len(entry.boxes)
    assert item.status == ImageStatus.PENDING.value
    assert item.boxes[0].x0 == entry.boxes[0].x0
    assert item.boxes[0].curve_index == entry.boxes[0].curve_index
    # 恢复后重新汇总必须仍然没有未覆盖区段
    summary = item.summarize()
    assert summary.ok


def test_project_json_is_utf8_and_has_chinese_out_dir(tmp_path):
    save_image(tmp_path / "中文 图片.jpg", make_image(1300, 1200, 1))
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    path = project.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["out_dir_name"] == "裁切结果_1024"
    assert data["images"][0]["name"] == "中文 图片.jpg"


def test_verify_files_detects_missing_and_changed(tmp_path):
    save_image(tmp_path / "a.jpg", make_image(1600, 1200, 1))
    save_image(tmp_path / "b.jpg", make_image(1600, 1200, 2))
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    (tmp_path / "a.jpg").unlink()
    save_image(tmp_path / "b.jpg", make_image(1600, 1200, 99))
    issues = project.verify_files()
    kinds = sorted(i["kind"] for i in issues)
    assert kinds == ["changed", "missing"]


def test_scan_new_files(tmp_path):
    save_image(tmp_path / "a.jpg", make_image(1100, 1100, 1))
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    save_image(tmp_path / "b.jpg", make_image(1100, 1100, 2))
    assert project.scan_new_files() == ["b.jpg"]


def test_atomic_save_keeps_previous_content_on_failure(tmp_path, monkeypatch):
    save_image(tmp_path / "a.jpg", make_image(1100, 1100, 1))
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    path = project.save()
    good = path.read_text(encoding="utf-8")

    import curve_crop.project as project_module

    def boom(*_a, **_k):
        raise RuntimeError("模拟写入中断")

    monkeypatch.setattr(project_module.os, "replace", boom)
    with pytest.raises(RuntimeError):
        project.save()
    monkeypatch.undo()
    assert path.read_text(encoding="utf-8") == good
    assert not list(tmp_path.glob("*.tmp"))


def test_next_unprocessed():
    from curve_crop.project import ImageEntry

    project = Project(folder="x")
    project.images = [ImageEntry(name=n, rel_path=n) for n in ("a.jpg", "b.jpg", "c.jpg")]
    project.images[0].status = ImageStatus.DONE.value
    project.images[1].status = ImageStatus.SKIPPED.value
    assert project.next_unprocessed(0) == 2
    project.images[2].status = ImageStatus.DONE.value
    assert project.next_unprocessed(0) == -1
