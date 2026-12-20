from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Sequence
from weakref import WeakValueDictionary

from src.entities.task import Plot, Task
from src.entities.upload import UploadImage
from src.config import (
    MAX_ACTIVE_TASKS,
    ODM_DIR,
    ODM_FEATURE_QUALITY,
    ODM_MAX_CONCURRENCY,
    ODM_PC_QUALITY,
)
from src.usecases.ports import TaskPort
from src.usecases.ports.odm import OdmPort
from src.utility.imagery import create_orthophoto_preview, extract_orthophoto_tiff
from src.utility.image_export import EXPORT_MEDIA_TYPES, convert_image_export
from src.utility.formulas import normalize_rgb_formula
from src.utility.marker_detection import detect_white_marker_corners
from src.utility.plant_detection import detect_plants
from src.utility.patrol_evidence import patrol_revision
from src.utility.spectral import generate_spectral_image
from src.utility.region_statistics import (
    calculate_plots_statistics,
    calculate_region_statistics,
    validate_polygon,
)

_ASSET_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _asset_lock(path: Path) -> asyncio.Lock:
    """Share a lock between requests for the same cached artifact."""
    key = str(path)
    lock = _ASSET_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _ASSET_LOCKS[key] = lock
    return lock


def _validate_task_id(task_id: str) -> None:
    """校驗任務 ID 是否有效。"""
    if not task_id or not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("任務 ID 不得為空")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
        raise ValueError("任務 ID 格式無效")


def _validate_task_name(name: str) -> None:
    """校驗任務名稱是否有效。"""
    if not name or not isinstance(name, str) or not name.strip():
        raise ValueError("任務名稱不得為空")


def _validate_task_creation(id: str, name: str, images: int) -> None:
    """校驗任務建立參數合法性。"""
    _validate_task_id(id)
    _validate_task_name(name)
    if images < 0:
        raise ValueError("相片數量不得小於 0")


def _validate_progress(progress: int) -> None:
    """校驗進度數值合法性。"""
    if not isinstance(progress, int) or progress < 0 or progress > 100:
        raise ValueError("進度值必須介於 0 至 100 之間")


def _validate_plots_payload(plots_data: Any) -> None:
    """校驗前端傳入之整包小區資料結構。"""
    if not isinstance(plots_data, list):
        raise ValueError("小區資料必須為列表清單")


def _validate_coords_json(coords: str, plot_number: int) -> None:
    """校驗小區座標格式是否為合法多邊形頂點 JSON 陣列。"""
    try:
        points = json.loads(coords)
        if not isinstance(points, list) or len(points) < 3:
            raise ValueError(f"小區 [{plot_number}] 多邊形頂點數必須大於等於 3")
        for pt in points:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                raise ValueError(f"小區 [{plot_number}] 頂點格式必須為 [x, y]")
            x, y = float(pt[0]), float(pt[1])
            if not (-0.05 <= x <= 1.05 and -0.05 <= y <= 1.05):
                raise ValueError(f"小區 [{plot_number}] 正規化座標超出有效範圍 (0~1): [{x}, {y}]")
    except (json.JSONDecodeError, TypeError) as e:
        raise ValueError(f"小區 [{plot_number}] 座標 JSON 格式無效: {e}")


def _parse_plot_item(item: dict[str, Any] | Plot) -> Plot:
    """解析並正規化單一小區資料結構。"""
    if isinstance(item, Plot):
        plot_number = item.plot_number
        coords = str(item.coords).strip()
        is_control = bool(item.is_control)
        treatment = "" if is_control else str(item.treatment).strip()
        dose = "" if is_control else str(item.dose).strip()
        metrics = dict(item.metrics) if item.metrics else {}
    elif isinstance(item, dict):
        plot_number = int(item.get("plot_number", 0))
        coords = str(item.get("coords", "")).strip()
        is_control = bool(item.get("is_control", False))
        treatment = "" if is_control else str(item.get("treatment", "")).strip()
        dose = "" if is_control else str(item.get("dose", "")).strip()
        metrics = dict(item.get("metrics", {}))
    else:
        raise ValueError(f"不支援的小區資料型別: {type(item)}")

    if plot_number <= 0:
        raise ValueError(f"小區編號必須為大於 0 之整數，當前為: {plot_number}")
    if not coords:
        raise ValueError(f"小區 [{plot_number}] 座標不得為空")
    _validate_coords_json(coords, plot_number)

    return Plot(
        plot_number=plot_number,
        coords=coords,
        is_control=is_control,
        treatment=treatment,
        dose=dose,
        metrics=metrics,
    )


def _validate_plots_uniqueness(plots: list[Plot]) -> None:
    """校驗小區列表之編號唯一性。"""
    seen_numbers: set[int] = set()
    for p in plots:
        if p.plot_number in seen_numbers:
            raise ValueError(f"小區編號不可重複: {p.plot_number}")
        seen_numbers.add(p.plot_number)


def _merge_plot_metrics(
    incoming_plots: list[Plot], existing_plots: list[Plot]
) -> list[Plot]:
    """增量保護既有小區指標：若傳入小區未帶指標，自動保留舊有已計算之 metrics。"""
    existing_metrics_map = {
        p.plot_number: p.metrics for p in existing_plots if p.metrics
    }
    merged: list[Plot] = []
    for incoming in incoming_plots:
        final_metrics = incoming.metrics or existing_metrics_map.get(
            incoming.plot_number, {}
        )
        merged.append(
            Plot(
                plot_number=incoming.plot_number,
                coords=incoming.coords,
                is_control=incoming.is_control,
                treatment=incoming.treatment,
                dose=incoming.dose,
                metrics=final_metrics,
            )
        )
    return merged


def _validate_messages_content(new_messages: str | bytes) -> None:
    """校驗新增對話訊息內容。"""
    if not new_messages:
        raise ValueError("對話內容不得為空")


SCENARIO_CONTROL_COLOR = "#94a3b8"
SCENARIO_TREATMENT_PALETTE = [
    "#10b981",
    "#8b5cf6",
    "#f59e0b",
    "#0ea5e9",
    "#ec4899",
    "#f97316",
    "#06b6d4",
    "#84cc16",
    "#e11d48",
]
VALID_DYNAMIC_FIELD_TYPES = {"text", "number", "select", "date", "boolean"}
DOSE_KEY_HINTS = ("dose", "dosage", "rate", "dilution", "concentration", "劑量", "倍數", "濃度", "施用量")


def _normalize_dynamic_fields(raw_fields: Any) -> list[dict[str, Any]]:
    """校驗並正規化動態表單欄位定義清單。"""
    if not isinstance(raw_fields, list):
        return []
    normalized_fields: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, raw in enumerate(raw_fields):
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or f"field_{idx + 1}").strip()
        if not key or key in seen_keys:
            key = f"field_{idx + 1}"
        seen_keys.add(key)

        label = str(raw.get("label") or key).strip()
        raw_type = str(raw.get("type") or "text").strip().lower()
        field_type = raw_type if raw_type in VALID_DYNAMIC_FIELD_TYPES else "text"

        field_def: dict[str, Any] = {
            "key": key,
            "label": label,
            "type": field_type,
        }
        unit = str(raw.get("unit") or "").strip()
        if unit:
            field_def["unit"] = unit
        if field_type == "select":
            raw_opts = raw.get("options")
            options = [str(o).strip() for o in raw_opts if str(o).strip()] if isinstance(raw_opts, list) else []
            field_def["options"] = options
        placeholder = str(raw.get("placeholder") or "").strip()
        if placeholder:
            field_def["placeholder"] = placeholder
        if "required" in raw:
            field_def["required"] = bool(raw.get("required"))
        normalized_fields.append(field_def)
    return normalized_fields


def _is_dose_like_field(field: dict[str, Any]) -> bool:
    key_lower = str(field.get("key", "")).lower()
    label_lower = str(field.get("label", "")).lower()
    return any(hint in key_lower or hint in label_lower for hint in DOSE_KEY_HINTS)


def _format_dynamic_value(val: Any, field: dict[str, Any]) -> str:
    if val is None or val == "":
        return ""
    if field.get("type") == "boolean":
        return "是" if bool(val) else "否"
    text = str(val).strip()
    if not text:
        return ""
    unit = str(field.get("unit") or "").strip()
    if unit and field.get("type") == "number" and not text.endswith(unit):
        return f"{text}{unit}"
    return text


def _normalize_recommended_formulas(raw_formulas: Any) -> list[str]:
    """將情境推薦之純 RGB 光譜指標正規化並去重（保留順序）。"""
    if not isinstance(raw_formulas, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_formulas:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            canonical = normalize_rgb_formula(item)
        except ValueError:
            continue
        if canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    return result


def _append_unique_suffix(base: str, suffix: str) -> str:
    trimmed_base = base.strip()
    trimmed_suffix = suffix.strip()
    if not trimmed_suffix:
        return trimmed_base
    if not trimmed_base:
        return trimmed_suffix
    if trimmed_base == trimmed_suffix or trimmed_base.endswith(f" · {trimmed_suffix}"):
        return trimmed_base
    return f"{trimmed_base} · {trimmed_suffix}"


def _build_extra_fields(
    entries: list[dict[str, Any]],
    group_fields: list[dict[str, Any]],
    excluded_keys: set[str],
) -> list[dict[str, Any]]:
    fields = [f for f in group_fields if f["key"] not in excluded_keys]
    seen_keys = set(excluded_keys) | {f["key"] for f in fields}
    extra_keys: set[str] = set()
    for entry in entries:
        if entry.get("is_control"):
            continue
        vals = entry.get("values")
        if isinstance(vals, dict):
            for k in vals:
                if k not in seen_keys:
                    extra_keys.add(str(k))
    for k in sorted(extra_keys):
        fields.append({"key": k, "label": k, "type": "text"})
    return fields


def _disambiguate_scenario_categories(
    sanitized: list[dict[str, Any]],
    group_fields: list[dict[str, Any]],
    primary_field: dict[str, Any] | None,
    dose_field: dict[str, Any] | None,
) -> None:
    excluded_keys = {f["key"] for f in (primary_field, dose_field) if f is not None}
    extra_fields = _build_extra_fields(sanitized, group_fields, excluded_keys)

    def _entry_key(entry: dict[str, Any]) -> tuple[str, str]:
        return (
            str(entry.get("treatment") or "").strip(),
            str(entry.get("dose") or "").strip(),
        )

    def _apply_treatment(entry: dict[str, Any], next_treatment: str) -> None:
        dose_text = str(entry.get("dose") or "").strip()
        entry["treatment"] = next_treatment
        parts = [p for p in (next_treatment, dose_text) if p]
        if parts:
            entry["name"] = " ".join(parts)

    def _disambiguate_bucket(
        entries: list[dict[str, Any]],
        allow_numeric_fallback: bool,
        all_used_keys: set[tuple[str, str]],
    ) -> None:
        distinguishing_fields = [
            field
            for field in extra_fields
            if len(
                {
                    _format_dynamic_value((e.get("values") or {}).get(field["key"]), field)
                    for e in entries
                }
            )
            > 1
        ]

        next_treatments: list[str] = []
        for entry in entries:
            values = entry.get("values") or {}
            next_trt = str(entry.get("treatment") or "").strip()
            if distinguishing_fields:
                suffix_parts = [
                    _format_dynamic_value(values.get(field["key"]), field)
                    or f"{field['label']}未填"
                    for field in distinguishing_fields
                ]
                next_trt = _append_unique_suffix(next_trt, " · ".join(suffix_parts))
            next_treatments.append(next_trt)

        if allow_numeric_fallback:
            bucket_used: set[tuple[str, str]] = set()
            for pos, entry in enumerate(entries):
                dose_text = str(entry.get("dose") or "").strip()
                next_trt = next_treatments[pos]
                candidate_key = (next_trt, dose_text)
                collides_in_bucket = candidate_key in bucket_used
                collides_globally = candidate_key in all_used_keys and candidate_key != _entry_key(entry)
                if collides_in_bucket or collides_globally:
                    tag_idx = pos + 1
                    tagged = f"{next_trt} (#{tag_idx})" if next_trt else f"(#{tag_idx})"
                    while (tagged, dose_text) in bucket_used or (tagged, dose_text) in all_used_keys:
                        tag_idx += 1
                        tagged = f"{next_trt} (#{tag_idx})" if next_trt else f"(#{tag_idx})"
                    next_trt = tagged
                bucket_used.add((next_trt, dose_text))
                all_used_keys.add((next_trt, dose_text))
                _apply_treatment(entry, next_trt)
        else:
            for pos, entry in enumerate(entries):
                _apply_treatment(entry, next_treatments[pos])

    # Pass 1: Disambiguate rows sharing the same base (treatment, dose) using extra fields.
    base_buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in sanitized:
        if entry.get("is_control"):
            continue
        base_buckets.setdefault(_entry_key(entry), []).append(entry)
    for entries in base_buckets.values():
        if len(entries) > 1:
            _disambiguate_bucket(entries, False, set())

    # Pass 2: Guarantee global uniqueness (handles second-order collisions and identical rows).
    global_buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in sanitized:
        if entry.get("is_control"):
            continue
        global_buckets.setdefault(_entry_key(entry), []).append(entry)
    all_keys = set(global_buckets.keys())
    for entries in global_buckets.values():
        if len(entries) > 1:
            _disambiguate_bucket(entries, True, all_keys)


def _normalize_scenario_data(scenario_data: dict[str, Any]) -> dict[str, Any]:
    """正規化情境特徵資料（相容 v1/v2），確保對照組 (CK) 恆為首列且數量嚴格恰為 1。"""
    normalized = dict(scenario_data)

    if "recommended_formulas" in normalized:
        rec = _normalize_recommended_formulas(normalized.get("recommended_formulas"))
        if rec:
            normalized["recommended_formulas"] = rec
        else:
            normalized.pop("recommended_formulas", None)

    has_v2_schema = (
        normalized.get("version") == 2
        or "group_fields" in normalized
        or "metadata_fields" in normalized
    )

    group_fields: list[dict[str, Any]] = []
    if has_v2_schema:
        normalized["version"] = 2
        normalized["metadata_fields"] = _normalize_dynamic_fields(normalized.get("metadata_fields"))
        raw_meta_vals = normalized.get("metadata_values")
        normalized["metadata_values"] = dict(raw_meta_vals) if isinstance(raw_meta_vals, dict) else {}
        group_fields = _normalize_dynamic_fields(normalized.get("group_fields"))
        normalized["group_fields"] = group_fields

    raw_categories = normalized.get("categories")
    if not isinstance(raw_categories, list):
        raw_categories = []

    if len(raw_categories) == 0:
        if has_v2_schema:
            normalized["categories"] = [
                {
                    "id": "ck",
                    "name": "對照組 (CK)",
                    "color": SCENARIO_CONTROL_COLOR,
                    "is_control": True,
                    "values": {},
                    "treatment": "",
                    "dose": "",
                }
            ]
        return normalized

    control_item: dict[str, Any] | None = None
    treatment_items: list[dict[str, Any]] = []
    for cat in raw_categories:
        if not isinstance(cat, dict):
            continue
        item = dict(cat)
        if bool(item.get("is_control", False)) and control_item is None:
            control_item = item
        else:
            item["is_control"] = False
            treatment_items.append(item)

    if control_item is None and treatment_items:
        control_item = treatment_items.pop(0)
        control_item["is_control"] = True

    sanitized: list[dict[str, Any]] = []
    if control_item is not None:
        ck_name = str(control_item.get("name") or "").strip() or "對照組 (CK)"
        ck_entry: dict[str, Any] = {
            "id": str(control_item.get("id") or "ck"),
            "name": ck_name,
            "color": SCENARIO_CONTROL_COLOR,
            "is_control": True,
            "treatment": "",
            "dose": "",
        }
        if has_v2_schema:
            ck_entry["values"] = {}
        sanitized.append(ck_entry)

    dose_field = next((f for f in group_fields if _is_dose_like_field(f)), None)
    primary_field = next((f for f in group_fields if f is not dose_field), None)

    for idx, item in enumerate(treatment_items):
        color = str(item.get("color") or "").strip() or SCENARIO_TREATMENT_PALETTE[idx % len(SCENARIO_TREATMENT_PALETTE)]
        entry: dict[str, Any] = {
            "id": str(item.get("id") or f"grp-{idx + 1}"),
            "color": color,
            "is_control": False,
        }

        if has_v2_schema:
            raw_vals = item.get("values")
            values: dict[str, Any] = dict(raw_vals) if isinstance(raw_vals, dict) else {}
            entry["values"] = values

            primary_text = _format_dynamic_value(values.get(primary_field["key"]), primary_field) if primary_field else ""
            dose_text = _format_dynamic_value(values.get(dose_field["key"]), dose_field) if dose_field else ""

            explicit_name = str(item.get("name") or "").strip()
            parts = [p for p in (primary_text, dose_text) if p]
            derived_name = " ".join(parts) if parts else (explicit_name or f"處理組 {idx + 1}")

            entry["name"] = explicit_name or derived_name
            has_v2_vals = bool(primary_text or dose_text or values)
            fallback_trt = "" if (group_fields and has_v2_vals) else str(item.get("treatment") or "").strip()
            entry["treatment"] = primary_text or fallback_trt or (dose_text if (group_fields and dose_text) else entry["name"])
            entry["dose"] = dose_text if dose_field else ""
        else:
            trt = str(item.get("treatment") or "").strip()
            dose = str(item.get("dose") or "").strip()
            name = str(item.get("name") or "").strip() or " ".join(p for p in (trt, dose) if p) or f"處理組 {idx + 1}"
            entry["name"] = name
            entry["treatment"] = trt
            entry["dose"] = dose

        sanitized.append(entry)

    if has_v2_schema and group_fields:
        _disambiguate_scenario_categories(sanitized, group_fields, primary_field, dose_field)

    normalized["categories"] = sanitized
    return normalized


def _build_odm_processing_options() -> list[dict[str, Any]]:
    """建立專用 2D 正射圖高效拼接參數，裁剪無效 3D 產物以極大化運算效能。"""
    return [
        {"name": "max-concurrency", "value": ODM_MAX_CONCURRENCY},
        {"name": "skip-3dmodel", "value": True},
        {"name": "skip-report", "value": True},
        {"name": "pc-quality", "value": ODM_PC_QUALITY},
        {"name": "feature-quality", "value": ODM_FEATURE_QUALITY},
    ]


class TaskUseCase:
    """任務用例（業務編排層）：協調航拍任務生命週期、小區配置與對話歷史業務流程。"""

    def __init__(self, task_port: TaskPort, odm_port: OdmPort) -> None:
        self.task_port = task_port
        self.odm_port = odm_port

    async def create_task(
        self, name: str, files: list[UploadImage]
    ) -> Task:
        """主流程：接收空拍相片清單、派送 NodeODM 拼圖並持久化建立任務。"""
        _validate_task_name(name)
        if not files:
            raise ValueError("上傳相片清單不得為空")

        if await self.odm_port.count_active_tasks() >= MAX_ACTIVE_TASKS:
            raise RuntimeError(f"目前已有 {MAX_ACTIVE_TASKS} 個待處理任務，請稍後再試")

        uuid_str = await self.odm_port.create_task(
            files=files,
            name=name,
            options=_build_odm_processing_options(),
        )
        task = Task(id=uuid_str, name=name, images=len(files), progress=0)
        try:
            await self.task_port.add_task(task)
        except Exception:
            await self.odm_port.remove_task(uuid_str)
            raise
        return task

    async def init_chunked_task(self, name: str) -> str:
        """初始化分批上傳任務，確認全站同時處理額度並向 NodeODM 取得任務 UUID。"""
        _validate_task_name(name)
        if await self.odm_port.count_active_tasks() >= MAX_ACTIVE_TASKS:
            raise RuntimeError(f"目前已有 {MAX_ACTIVE_TASKS} 個待處理任務，請稍後再試")
        return await self.odm_port.init_task_upload(
            name=name,
            options=_build_odm_processing_options(),
        )

    async def upload_chunked_task_files(
        self, task_id: str, files: list[UploadImage]
    ) -> None:
        """將單批已驗證影像轉送至 NodeODM 分批上傳工作階段。"""
        _validate_task_id(task_id)
        if not files:
            raise ValueError("上傳相片清單不得為空")
        await self.odm_port.upload_task_files(task_id=task_id, files=files)

    async def commit_chunked_task(
        self, task_id: str, name: str, total_images: int
    ) -> Task:
        """提交分批上傳任務至 NodeODM 佇列並寫入資料庫。"""
        _validate_task_id(task_id)
        _validate_task_name(name)
        if total_images < 1:
            raise ValueError("上傳相片數量必須大於 0")
        if await self.odm_port.count_active_tasks() >= MAX_ACTIVE_TASKS:
            raise RuntimeError(f"目前已有 {MAX_ACTIVE_TASKS} 個待處理任務，請稍後再試")

        committed_id = await self.odm_port.commit_task_upload(task_id=task_id)
        task = Task(id=committed_id, name=name, images=total_images, progress=0)
        try:
            await self.task_port.add_task(task)
        except Exception:
            await self.odm_port.remove_task(committed_id)
            raise
        return task

    async def get_task(self, task_id: str) -> Task:
        """依據 task_id 查詢任務，若不存在則由 Port 拋出 KeyError。"""
        _validate_task_id(task_id)
        return await self.task_port.get_task(task_id)

    async def get_tasks(self) -> list[Task]:
        """查詢所有任務實體清單。"""
        return await self.task_port.get_tasks()

    async def sync_task_progress(self, task_id: str) -> tuple[Task, int | None]:
        """向 NodeODM 查詢最新進度與狀態碼，同步持久化至資料庫並回傳 (Task, status_code)。"""
        _validate_task_id(task_id)
        await self.get_task(task_id)
        code = None
        try:
            info = await self.odm_port.get_task_info(task_id)
            progress = int(info.get("progress", 0))
            code = info.get("status", {}).get("code")
            task = await self.update_task_progress(task_id, progress=progress)
            return task, code
        except Exception:
            task = await self.get_task(task_id)
            return task, None

    async def get_task_info(self, task_id: str) -> Task:
        """主流程：查詢任務最新狀態（優先向 NodeODM 同步進度後回傳）。"""
        task, _ = await self.sync_task_progress(task_id)
        return task

    async def update_task_progress(
        self,
        task_id: str,
        progress: int,
        images_count: int | None = None,
    ) -> Task:
        """更新指定任務進度與照片數量，回傳更新後實體。"""
        _validate_task_id(task_id)
        _validate_progress(progress)
        data: dict[str, Any] = {"progress": progress}
        if images_count is not None:
            data["imagesCount"] = images_count
        await self.task_port.update_task(task_id, data)
        return await self.task_port.get_task(task_id)

    async def delete_task(self, task_id: str) -> None:
        """主流程：調度 NodeODM 遠端任務移除、本機影像暫存清除與資料庫任務刪除。"""
        _validate_task_id(task_id)
        await self.get_task(task_id)
        await self._cleanup_task_assets(task_id)
        await self.task_port.delete_task(task_id)

    async def _cleanup_task_assets(self, task_id: str) -> None:
        """私有子流程：清理遠端 NodeODM 任務與本地暫存影像檔。"""
        try:
            await self.odm_port.remove_task(task_id)
        except Exception:
            pass

        for f in ODM_DIR.glob("*"):
            if f.stem != task_id and not f.name.startswith(f"{task_id}_"):
                continue
            if f.suffix not in {".png", ".tif", ".tiff", ".jpg", ".pdf"}:
                continue
            try:
                f.unlink()
            except Exception:
                pass

    async def get_orthophoto_path(self, task_id: str) -> Path:
        """主流程：取得航拍正射圖成果路徑，必要時自 NodeODM 下載資產並解壓轉換快取。"""
        _validate_task_id(task_id)
        await self.get_task(task_id)
        file_path = ODM_DIR / f"{task_id}.png"
        async with _asset_lock(file_path):
            if not file_path.exists():
                tiff_path = await self.get_orthophoto_tiff_path(task_id)
                await asyncio.to_thread(create_orthophoto_preview, tiff_path, file_path)
        return file_path

    async def get_orthophoto_tiff_path(self, task_id: str) -> Path:
        """Retrieve the original TIFF, including for legacy PNG-only cached tasks."""
        await self.get_task(task_id)
        file_path = ODM_DIR / f"{task_id}.tif"
        async with _asset_lock(file_path):
            if not file_path.exists():
                zip_bytes = await self.odm_port.download_task_assets(task_id, asset="all.zip")
                if not zip_bytes:
                    raise KeyError("正射圖尚未生成或無法取得")
                await asyncio.to_thread(extract_orthophoto_tiff, zip_bytes, file_path)
        return file_path

    async def get_spectral_image_path(
        self, task_id: str, formula: str = "VARI"
    ) -> Path:
        """主流程：取得或計算指定專案在特定植生指標（如 VARI）下之光譜熱圖路徑。"""
        _validate_task_id(task_id)
        await self.get_task(task_id)
        formula_id = normalize_rgb_formula(formula)
        spectral_file_path = ODM_DIR / f"{task_id}_{formula_id}.png"
        async with _asset_lock(spectral_file_path):
            if not spectral_file_path.exists():
                ortho_path = await self.get_orthophoto_path(task_id)
                await asyncio.to_thread(generate_spectral_image, ortho_path, spectral_file_path, formula_id)
        return spectral_file_path

    async def get_region_statistics(self, task_id: str, points: list[tuple[float, float]]) -> dict:
        """Calculate statistics for current, potentially unsaved plot geometry."""
        validate_polygon(points)
        path = await self.get_orthophoto_path(task_id)
        return await asyncio.to_thread(calculate_region_statistics, path, points)

    async def get_plots_statistics(self, task_id: str) -> dict[str, Any]:
        """Batch-calculate RGB & spectral statistics for all saved plots plus CK baseline."""
        _validate_task_id(task_id)
        task = await self.get_task(task_id)
        path = await self.get_orthophoto_path(task_id)
        plots_dicts = [
            {
                "plot_number": p.plot_number,
                "coords": p.coords,
                "is_control": p.is_control,
                "treatment": p.treatment,
                "dose": p.dose,
            }
            for p in task.plots
        ]
        revision = patrol_revision(task, path)
        batch = await asyncio.to_thread(calculate_plots_statistics, path, plots_dicts)
        batch["patrol_revision"] = revision
        return batch

    async def get_image_export_path(self, task_id: str, formula: str, file_format: str) -> Path:
        """Orchestrate a read-only export independently of plots and workflow steps."""
        task = await self.get_task(task_id)
        if task.progress != 100:
            raise RuntimeError("正射影像尚未完成拼接，請完成後再下載")
        if file_format not in EXPORT_MEDIA_TYPES:
            raise ValueError("不支援的匯出格式")
        formula_id = "rgb" if formula.strip().casefold() == "rgb" else normalize_rgb_formula(formula)
        if formula_id == "rgb" and file_format == "tiff":
            return await self.get_orthophoto_tiff_path(task_id)
        output = ODM_DIR / f"{task_id}_{formula_id}.{file_format}"
        async with _asset_lock(output):
            if not output.exists():
                source = await self._get_export_source(task_id, formula_id)
                georeference = await self.get_orthophoto_tiff_path(task_id) if file_format == "tiff" else None
                await asyncio.to_thread(convert_image_export, source, output, file_format, georeference)
        return output

    async def _get_export_source(self, task_id: str, formula: str) -> Path:
        """Select a complete RGB image or the same spectral rendering used on screen."""
        if formula == "rgb":
            return await self.get_orthophoto_path(task_id)
        return await self.get_spectral_image_path(task_id, formula)

    async def get_plots(self, task_id: str) -> list[Plot]:
        """查詢指定任務之小區列表（確保任務存在）。"""
        _validate_task_id(task_id)
        await self.task_port.get_task(task_id)
        return await self.task_port.get_plots(task_id)

    async def update_plots(
        self,
        task_id: str,
        plots_data: list[Plot] | list[dict[str, Any]],
    ) -> list[Plot]:
        """接收前端傳送之整包座標與設定 JSON，校驗結構、保護既有指標並儲存。"""
        _validate_task_id(task_id)
        _validate_plots_payload(plots_data)

        # 確保任務存在並取得既有小區以保留既有 metrics
        task = await self.task_port.get_task(task_id)
        parsed_plots = [_parse_plot_item(item) for item in plots_data]
        _validate_plots_uniqueness(parsed_plots)

        merged_plots = _merge_plot_metrics(parsed_plots, task.plots)
        await self.task_port.update_plots(task_id, merged_plots)
        persisted_plots = await self.task_port.get_plots(task_id)
        expected_numbers = {p.plot_number for p in merged_plots}
        persisted_numbers = {p.plot_number for p in persisted_plots}
        if len(persisted_plots) != len(merged_plots) or persisted_numbers != expected_numbers:
            raise RuntimeError(
                f"小區儲存驗證失敗：預期 {len(merged_plots)} 個小區，資料庫實際為 {len(persisted_plots)} 個"
            )
        return persisted_plots

    async def update_scenario(
        self,
        task_id: str,
        scenario_data: dict[str, Any],
    ) -> dict[str, Any]:
        """校驗並更新指定任務之試驗情境特徵。"""
        _validate_task_id(task_id)
        if not isinstance(scenario_data, dict):
            raise ValueError("情境資料格式不正確，必須為字典結構")
        await self.task_port.get_task(task_id)
        normalized_scenario = _normalize_scenario_data(scenario_data)
        await self.task_port.update_scenario(task_id, normalized_scenario)
        persisted_task = await self.task_port.get_task(task_id)
        persisted_scenario = persisted_task.scenario or {}
        expected_cats = normalized_scenario.get("categories")
        persisted_cats = persisted_scenario.get("categories")
        if isinstance(expected_cats, list) and (
            not isinstance(persisted_cats, list) or len(persisted_cats) != len(expected_cats)
        ):
            actual_len = len(persisted_cats) if isinstance(persisted_cats, list) else 0
            raise RuntimeError(
                f"情境表單儲存驗證失敗：預期 {len(expected_cats)} 個組別，資料庫實際為 {actual_len} 個"
            )
        return persisted_scenario

    async def get_messages(self, task_id: str, channel: str = "default") -> list[Any]:
        """查詢指定任務之對話歷史列表（確保任務存在）。"""
        _validate_task_id(task_id)
        await self.task_port.get_task(task_id)
        return await self.task_port.get_messages(task_id, channel=channel)

    async def append_messages(
        self, task_id: str, new_messages: str | bytes, channel: str = "default"
    ) -> None:
        """新增序列化之對話歷史記錄至指定任務（確保任務存在）。"""
        _validate_task_id(task_id)
        _validate_messages_content(new_messages)
        await self.task_port.get_task(task_id)
        await self.task_port.add_messages(task_id, new_messages, channel=channel)

    async def clear_messages(self, task_id: str, channel: str = "default") -> None:
        """清空指定任務之對話歷史（確保任務存在）。"""
        _validate_task_id(task_id)
        await self.task_port.get_task(task_id)
        await self.task_port.clear_messages(task_id, channel=channel)

    async def suggest_plots(
        self, task_id: str, existing: list[list[tuple[float, float]]]
    ) -> dict:
        ortho_path = await self.get_orthophoto_path(task_id)
        return await asyncio.to_thread(detect_plants, ortho_path, existing)

    async def detect_plot_markers(
        self, task_id: str, roi: Sequence[float] | None = None
    ) -> list[list[float]]:
        """主流程：調度影像運算工具自動偵測田區四角白色定位牌。"""
        _validate_task_id(task_id)
        ortho_path = await self.get_orthophoto_path(task_id)
        corners = await asyncio.to_thread(detect_white_marker_corners, ortho_path, roi)
        return corners

