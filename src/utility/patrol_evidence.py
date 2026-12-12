"""Bind a patrol review to one saved plot and a single statistics snapshot."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops

from src.entities.task import Plot, Task
from src.utility.region_statistics import _polygon_mask, validate_polygon


def patrol_revision(task: Task, path: Path) -> str:
    stat = path.stat()
    plots = [(p.plot_number, p.coords, p.is_control, p.treatment, p.dose) for p in task.plots]
    snapshot = (task.id, task.scenario, plots, stat.st_size, stat.st_mtime_ns)
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def require_revision(task: Task, path: Path, revision: str) -> None:
    if not path.is_file() or patrol_revision(task, path) != revision:
        raise RuntimeError("影像、情境或小區已更新，請重新載入專案後再複查。")


def plot_alerts(batch: dict[str, Any], number: int, formulas: list[str]) -> list[dict]:
    alerts = [
        row for formula in formulas for row in batch["outliers"].get(formula, [])
        if row["plot_number"] == number and row["formula_id"] == formula
    ]
    if not alerts:
        raise RuntimeError("該小區在指定指標下沒有可複查的警示，請更新統計。")
    return alerts


def _masked_crop(image: Image.Image, polygon: np.ndarray) -> Image.Image:
    points = polygon * np.array(image.size)
    x, y = np.floor(points.min(axis=0)).astype(int)
    right, bottom = np.ceil(points.max(axis=0)).astype(int)
    box = (int(x), int(y), int(right), int(bottom))
    # Mask at source resolution before resampling so neighbouring plots cannot bleed in.
    crop = image.crop(box).convert("RGBA")
    rows = max(1, 262144 // crop.width)
    mask = Image.new("L", crop.size)
    for start in range(box[1], box[3], rows):
        strip = (box[0], start, box[2], min(box[3], start + rows))
        inside = _polygon_mask(points, strip)
        mask.paste(Image.fromarray(inside), (0, start - box[1]))
    mask = ImageChops.multiply(mask, crop.getchannel("A"))
    if not mask.getbbox():
        raise ValueError("小區無有效影像像素，請檢查標註範圍。")
    masked = Image.new("RGB", crop.size, "white")
    masked.paste(crop, mask=mask)
    masked.thumbnail((768, 768))
    return masked


def patrol_image(path: Path, plot: Plot) -> bytes:
    """Never fall back to a whole-field thumbnail, or forward image metadata."""
    polygon = validate_polygon(json.loads(plot.coords))
    try:
        with Image.open(path) as image:
            cropped = _masked_crop(image, polygon)
        buf = BytesIO()
        cropped.save(buf, format="PNG")
        return buf.getvalue()
    except OSError as exc:
        raise RuntimeError("無法讀取原圖，請改用人工複查。") from exc
