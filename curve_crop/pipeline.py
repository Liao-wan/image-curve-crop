"""导出流水线：裁切所有图片、写出小图与 manifest.csv。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .exporter import (MANIFEST_NAME, ManifestWriter, build_tile, format_interval,
                       format_intervals, padding_info, padding_text, save_tile,
                       tile_filename)
from .imaging import ImageLoadError, load_image
from .planner import DEFAULT_BOX_SIZE, summarize_curve
from .project import ImageStatus

__all__ = ["TileJob", "collect_tile_jobs", "target_files", "export_entries", "write_manifest"]


@dataclass
class TileJob:
    curve_no: int
    tile_no: int
    box: object
    out_name: str


def collect_tile_jobs(entry, size: int = DEFAULT_BOX_SIZE):
    """按「曲线编号 -> 小图编号」的顺序列出该图片要导出的所有小图。"""
    stem = Path(entry.name).stem
    counters = {}
    jobs = []
    for box in entry.boxes:
        ci = int(box.curve_index)
        if ci < 0 or ci >= len(entry.curves):
            continue
        counters[ci] = counters.get(ci, 0) + 1
        jobs.append(TileJob(curve_no=ci + 1, tile_no=counters[ci], box=box,
                            out_name=tile_filename(stem, ci + 1, counters[ci])))
    return jobs


def target_files(project, indices=None):
    """返回导出会写入的文件路径列表（用于覆盖确认）。"""
    out_dir = project.out_dir
    result = []
    entries = project.images if indices is None else [project.images[i] for i in indices]
    for entry in entries:
        for job in collect_tile_jobs(entry):
            result.append(out_dir / job.out_name)
    return result


def export_entries(project, indices=None, overwrite: bool = True, quality: int = None,
                   on_progress=None, logger=None):
    """导出指定图片的小图，并重写 manifest.csv。

    返回 dict(files=[...], images=n, skipped=[...], errors=[(name, msg)])
    """
    out_dir = Path(project.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    quality = int(quality if quality is not None else project.jpeg_quality)
    size = int(project.box_size)
    entries = list(range(len(project.images))) if indices is None else list(indices)
    files, skipped, errors = [], [], []
    for step, idx in enumerate(entries):
        entry = project.images[idx]
        if on_progress is not None:
            on_progress(step, len(entries), entry.name)
        jobs = collect_tile_jobs(entry, size)
        if not jobs:
            continue
        try:
            image = load_image(entry.path(project.folder))
        except ImageLoadError as exc:
            entry.status = ImageStatus.ERROR.value
            entry.error = str(exc)
            errors.append((entry.name, str(exc)))
            continue
        exported = 0
        for job in jobs:
            target = out_dir / job.out_name
            if target.exists() and not overwrite:
                skipped.append(str(target))
                continue
            tile = build_tile(image, job.box.x0, job.box.y0, size)
            save_tile(tile, target, quality)
            files.append(str(target))
            exported += 1
        entry.exported = exported
        if exported or entry.boxes:
            entry.status = ImageStatus.DONE.value
            entry.error = ""
        if on_progress is not None:
            on_progress(step + 1, len(entries), entry.name)
    write_manifest(project)
    if logger is not None:
        logger("导出完成：%d 张图片，%d 个小图" % (len(entries), len(files)))
    return {"files": files, "images": len(entries), "skipped": skipped, "errors": errors}


def write_manifest(project, path=None) -> Path:
    """根据项目数据重写 manifest.csv（按需重算覆盖区间，与导出使用同一套逻辑）。"""
    target = Path(path) if path else Path(project.out_dir) / MANIFEST_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    with ManifestWriter(target) as writer:
        for entry in project.images:
            if int(entry.exported) <= 0:
                continue
            stem = Path(entry.name).stem
            curves = entry.as_curves()
            by_curve = {}
            for box in entry.boxes:
                by_curve.setdefault(int(box.curve_index), []).append(box)
            for ci in sorted(by_curve):
                if ci < 0 or ci >= len(curves):
                    continue
                curve = curves[ci]
                boxes = by_curve[ci]
                summarize_curve(curve, boxes)
                for ti, box in enumerate(boxes):
                    pad = padding_info(box.x0, box.y0, box.size, entry.width, entry.height)
                    cx, cy = box.actual_center
                    new_iv = ""
                    if getattr(box, "new_interval", None):
                        new_iv = format_interval(box.new_interval[0], box.new_interval[1])
                    writer.write_row([
                        entry.name,
                        ci + 1,
                        ti + 1,
                        "%.1f" % cx,
                        "%.1f" % cy,
                        box.x0,
                        box.y0,
                        format_intervals(box.intervals),
                        new_iv,
                        padding_text(pad),
                        tile_filename(stem, ci + 1, ti + 1),
                    ])
    return target
