"""端到端测试：从文件夹到小图 + manifest，全程不依赖 GUI。"""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from curve_crop.exporter import MANIFEST_HEADER, build_tile
from curve_crop.geometry import Curve
from curve_crop.imaging import list_images
from curve_crop.pipeline import collect_tile_jobs, export_entries, target_files, write_manifest
from curve_crop.planner import plan_curve
from curve_crop.project import ImageStatus, Project, build_entries
from tests.conftest import make_image, save_image

SIZE = 1024


def prepare(tmp_path, name="img2.jpg", shape=(1600, 1400), curves=None):
    save_image(tmp_path / name, make_image(shape[0], shape[1], 1))
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    entry = project.images[0]
    entry.curves = curves or [[[500.0, 700.0], [1300.0, 700.0]]]
    plan = plan_curve(Curve(entry.curves[0]), entry.width, entry.height)
    entry.boxes = list(plan.boxes)
    entry.status = ImageStatus.PENDING.value
    return project, entry


def test_end_to_end_export(tmp_path):
    project, entry = prepare(tmp_path)
    before = hashlib.sha256((tmp_path / "img2.jpg").read_bytes()).hexdigest()
    result = export_entries(project, overwrite=True)
    assert result["errors"] == []
    assert len(result["files"]) == len(entry.boxes)
    out_dir = project.out_dir
    assert out_dir.is_dir()

    for job in collect_tile_jobs(entry):
        path = out_dir / job.out_name
        assert path.is_file(), "缺少导出文件 %s" % path
        with Image.open(path) as img:
            assert img.size == (SIZE, SIZE), "导出小图不是严格 1024x1024"
            arr = np.asarray(img.convert("RGB"))
        expected = build_tile(np.asarray(Image.open(tmp_path / "img2.jpg").convert("RGB")),
                              job.box.x0, job.box.y0, SIZE)
        assert np.abs(arr.astype(np.int16) - expected.astype(np.int16)).mean() < 3.0

    after = hashlib.sha256((tmp_path / "img2.jpg").read_bytes()).hexdigest()
    assert before == after, "原图被修改了"
    assert entry.status == ImageStatus.DONE.value


def test_manifest_contents(tmp_path):
    project, entry = prepare(tmp_path)
    export_entries(project, overwrite=True)
    manifest = project.out_dir / "manifest.csv"
    assert manifest.is_file()
    with open(manifest, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == MANIFEST_HEADER
    assert len(rows) == 1 + len(entry.boxes)
    for row in rows[1:]:
        assert row[0] == "img2.jpg"
        assert row[1] == "1"                       # 曲线编号
        assert row[10].startswith("img2_C01_T")    # 输出文件名
        assert row[10].endswith(".jpg")
        assert row[7]                              # 覆盖弧长区间非空
        assert row[9]                              # 边界补齐情况非空


def test_no_silent_overwrite(tmp_path):
    project, entry = prepare(tmp_path)
    first = export_entries(project, overwrite=True)
    assert first["skipped"] == []
    second = export_entries(project, overwrite=False)
    assert second["files"] == []
    assert len(second["skipped"]) == len(entry.boxes)


def test_target_files_lists_existing_outputs(tmp_path):
    project, entry = prepare(tmp_path)
    files = target_files(project, [0])
    assert len(files) == len(entry.boxes)
    assert all(not f.exists() for f in files)
    export_entries(project, overwrite=True)
    assert all(f.exists() for f in target_files(project, [0]))


def test_small_image_exports_exact_size(tmp_path):
    project, entry = prepare(tmp_path, name="tiny.jpg", shape=(600, 500),
                             curves=[[[50.0, 40.0], [500.0, 420.0]]])
    export_entries(project, overwrite=True)
    for job in collect_tile_jobs(entry):
        path = project.out_dir / job.out_name
        with Image.open(path) as img:
            assert img.size == (SIZE, SIZE)
            arr = np.asarray(img.convert("RGB"))
        # 小图不允许放大：内容应包含镜像补齐（不是纯黑边）
        assert arr[0, 0].tolist() != [0, 0, 0] or arr[SIZE // 2, SIZE // 2].tolist() != [0, 0, 0]


def test_corrupt_image_is_reported_and_skipped(tmp_path):
    save_image(tmp_path / "good.jpg", make_image(1300, 1200, 1))
    (tmp_path / "bad.jpg").write_bytes(b"broken")
    project = Project(folder=str(tmp_path))
    project.images = build_entries(tmp_path, out_dir=project.out_dir)
    bad = [e for e in project.images if e.name == "bad.jpg"][0]
    assert bad.status == ImageStatus.ERROR.value
    good = [e for e in project.images if e.name == "good.jpg"][0]
    good.curves = [[[400.0, 500.0], [1000.0, 500.0]]]
    plan = plan_curve(Curve(good.curves[0]), good.width, good.height)
    good.boxes = list(plan.boxes)
    bad.boxes = []
    result = export_entries(project, overwrite=True)
    assert result["errors"] == []
    assert len(result["files"]) == len(good.boxes)
    assert good.status == ImageStatus.DONE.value


def test_export_directory_is_excluded_from_scan(tmp_path):
    project, entry = prepare(tmp_path)
    export_entries(project, overwrite=True)
    found = [p.name for p in list_images(tmp_path, out_dir=project.out_dir)]
    assert found == ["img2.jpg"]


def test_multiple_curves_get_separate_numbers(tmp_path):
    curves = [[[400.0, 500.0], [1200.0, 500.0]], [[400.0, 900.0], [1200.0, 900.0]]]
    project, entry = prepare(tmp_path, shape=(1600, 1600), curves=curves)
    entry.boxes = []
    for i, pts in enumerate(entry.curves):
        entry.boxes.extend(plan_curve(Curve(pts, index=i), entry.width, entry.height).boxes)
    export_entries(project, overwrite=True)
    jobs = collect_tile_jobs(entry)
    numbers = sorted({(j.curve_no) for j in jobs})
    assert numbers == [1, 2]
    for job in jobs:
        path = project.out_dir / job.out_name
        assert path.is_file()
        assert ("_C%02d_T%04d" % (job.curve_no, job.tile_no)) in job.out_name


def test_manifest_after_reload(tmp_path):
    project, entry = prepare(tmp_path)
    export_entries(project, overwrite=True)
    project.save()
    reloaded = Project.load(project.project_path, folder=tmp_path)
    write_manifest(reloaded)
    with open(reloaded.out_dir / "manifest.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 1 + len(entry.boxes)
