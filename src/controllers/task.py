from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from pydantic_ai import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.usage import UsageLimits
from sqlmodel import Session

from src.agents import ChatDeps, agent, scenario_agent, spectral_agent
from src.agents.pydantic_agent import _normalize_interview_question
from src.agents.patrol import interpret_crop
from src.config import MAX_IMAGES, MAX_UPLOAD_BYTES
from src.controllers.dependencies import (
    get_task_repo,
    get_task_usecase,
)
from src.controllers.limits import SUBMISSION_LOCK, consume_chat_quota
from src.controllers.uploads import prepare_upload_batch, prepare_uploads
from src.entities.task import ModelMessageResponse, Task, Version
from src.database import get_session
from src.presenter.response_wrapper import success_response
from src.usecases.ports.task import TaskPort
from src.usecases.patrol_review import review_plot
from src.usecases.task import TaskUseCase
from src.utility.formulas import get_algorithm_list, normalize_rgb_formula
from src.utility.image_export import EXPORT_MEDIA_TYPES, export_filename
from src.utility.prompt_guard import check_prompt_injection

router = APIRouter(tags=["task"])


# ============================================================================
# 請求模型宣告 (Request Schemas)
# ============================================================================

class PostChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    project_id: str = "home"
    mode: Literal["default", "scenario", "spectral"] = "default"
    selected_plot_numbers: list[int] = Field(default_factory=list)
    current_formula: str = "rgb"


class PlotItemPayload(BaseModel):
    plot_number: int
    coords: str
    is_control: bool = False
    treatment: str = ""
    dose: str = ""
    metrics: dict[str, float] = Field(default_factory=dict)


class UpdatePlotsPayload(BaseModel):
    plots: list[PlotItemPayload]


class PatrolReviewPayload(BaseModel, extra="forbid"):
    plot_number: int = Field(strict=True, ge=1)
    formulas: list[Literal["VARI", "NDYI", "GLI", "EXG", "MPRI"]] = Field(min_length=1, max_length=5)
    patrol_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class DetectMarkersPayload(BaseModel):
    roi: list[float] | None = None


NormalizedCoordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class DetectPlotsPayload(BaseModel):
    existing: list[Annotated[
        list[tuple[NormalizedCoordinate, NormalizedCoordinate]], Field(min_length=3)
    ]] = Field(default_factory=list)


class RegionStatisticsPayload(BaseModel):
    points: list[tuple[NormalizedCoordinate, NormalizedCoordinate]] = Field(min_length=3, max_length=100)


class UpdateScenarioPayload(BaseModel):
    scenario: dict[str, Any] = Field(default_factory=dict)


class InitOdmTaskPayload(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    total_images: int = Field(ge=1)
    total_bytes: int = Field(ge=1)


@dataclass
class _PendingUploadSession:
    task_id: str
    name: str
    expected_images: int
    uploaded_images: int = 0
    uploaded_bytes: int = 0
    created_at: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_UPLOAD_SESSION_TTL_SECONDS = 7200.0
_UPLOAD_SESSIONS: dict[str, _PendingUploadSession] = {}


def _prune_expired_upload_sessions() -> None:
    """移除超過 TTL 的分批上傳工作階段暫存紀錄。"""
    now = time.monotonic()
    expired = [
        key
        for key, session in _UPLOAD_SESSIONS.items()
        if now - session.created_at > _UPLOAD_SESSION_TTL_SECONDS
    ]
    for key in expired:
        _UPLOAD_SESSIONS.pop(key, None)


# ============================================================================
# 內部輔助與序列化子函式 (Helpers & Serializers)
# ============================================================================

def _task_to_dict(task: Task) -> dict[str, Any]:
    """將 Task 實體序列化為符合前端專案結構之字典。"""
    return {
        "id": task.id,
        "name": task.name,
        "images": task.images,
        "progress": task.progress,
        "plots": [asdict(p) for p in task.plots],
        "scenario": task.scenario,
    }


def _format_sse_data(payload: dict[str, Any]) -> bytes:
    """將字典資料包裝為標準 Server-Sent Events (SSE) 二進位資料。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


def _is_task_finished(progress: int, status_code: int | None) -> bool:
    """判斷 NodeODM 任務是否已完成或終止（成功、失敗或取消）。"""
    if progress >= 100:
        return True
    return status_code in (30, 40, 50)


def _to_model_message_response(m: ModelMessage) -> ModelMessageResponse | None:
    """將 Pydantic AI 的 ModelMessage 轉為前端畫布規範的訊息實體。"""
    if isinstance(m, ModelRequest):
        for part in m.parts:
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return ModelMessageResponse(
                    key=part.timestamp.isoformat(),
                    role="user",
                    versions=[Version(id="1", content=part.content)],
                )
        return None
    if isinstance(m, ModelResponse):
        for part in m.parts:
            if isinstance(part, TextPart):
                return ModelMessageResponse(
                    key=m.timestamp.isoformat(),
                    role="assistant",
                    versions=[Version(id="1", content=part.content)],
                )
        return None
    return None


def _format_initial_user_event(prompt: str) -> bytes:
    """包裝並回傳即時回顯給前端的使用者提問 JSON 事件。"""
    event = ModelMessageResponse(
        key=datetime.now(tz=timezone.utc).isoformat(),
        role="user",
        versions=[Version(id="1", content=prompt)],
    )
    return json.dumps(asdict(event), ensure_ascii=False).encode("utf-8") + b"\n"


def _format_scenario_updated_event(scenario: dict[str, Any]) -> bytes:
    """包裝並回傳即時同步給前端的情境表單更新 JSON 事件。"""
    payload = {"type": "scenario_updated", "scenario": scenario}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n"


def _format_interview_question_event(question: dict[str, Any]) -> bytes:
    """包裝並回傳即時同步給前端的結構化訪談問題卡片 JSON 事件。"""
    payload = {"type": "interview_question", "question": question}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n"


def _extract_pending_interview_question(messages: list[ModelMessage]) -> dict[str, Any] | None:
    """從對話歷史末尾擷取尚未被使用者回覆的結構化訪談問題（若有表單更新或新提問則視為已結束）。"""
    pending: dict[str, Any] | None = None
    for m in messages:
        if isinstance(m, ModelRequest):
            if any(isinstance(p, UserPromptPart) for p in m.parts):
                pending = None
        elif isinstance(m, ModelResponse):
            for part in m.parts:
                if isinstance(part, ToolCallPart):
                    if part.tool_name == "upsert_trial_scenario_form":
                        pending = None
                    elif part.tool_name == "ask_clarifying_question":
                        try:
                            args = part.args_as_dict()
                            pending = _normalize_interview_question(
                                question=str(args.get("question") or ""),
                                options=args.get("options") if isinstance(args.get("options"), list) else [],
                                is_multi_select=bool(args.get("is_multi_select", False)),
                                allow_custom=bool(args.get("allow_custom", True)),
                                step_label=str(args.get("step_label") or ""),
                                can_generate_now=bool(args.get("can_generate_now", False)),
                            )
                        except Exception:
                            pass
    return pending


async def _stream_agent_dialogue(
    prompt: str,
    project_id: str,
    usecase: TaskUseCase,
    task_port: TaskPort,
    mode: Literal["default", "scenario", "spectral"] = "default",
    selected_plot_numbers: list[int] | None = None,
    current_formula: str = "rgb",
) -> AsyncGenerator[bytes, None]:
    """調度 Pydantic AI 串流對話，依據任務生命週期與對話頻道決定持久化位置。"""
    yield _format_initial_user_event(prompt)

    guard = check_prompt_injection(prompt)
    if guard.blocked:
        refusal = f"{guard.reason} 請聚焦於本專案的田間試驗與光譜影像分析。"
        m = ModelResponse(parts=[TextPart(refusal)], timestamp=datetime.now(timezone.utc))
        converted = _to_model_message_response(m)
        if converted:
            yield json.dumps(asdict(converted), ensure_ascii=False).encode("utf-8") + b"\n"
        return

    is_task_scoped = bool(project_id and project_id != "home")
    channel: Literal["default", "spectral"] = "spectral" if mode == "spectral" else "default"
    messages = await usecase.get_messages(project_id, channel=channel) if is_task_scoped else []
    deps = ChatDeps(
        project_id=project_id,
        task_port=task_port,
        selected_plot_numbers=list(selected_plot_numbers or []),
        current_formula=current_formula or "rgb",
    )
    if mode == "scenario":
        active_agent = scenario_agent
    elif mode == "spectral":
        active_agent = spectral_agent
    else:
        active_agent = agent
    emitted_scenario_count = 0
    emitted_question_count = 0

    limits = UsageLimits(request_limit=6, tool_calls_limit=6, output_tokens_limit=6000)
    try:
        async with active_agent.run_stream(prompt, message_history=messages, deps=deps, usage_limits=limits) as result:
            while emitted_scenario_count < len(deps.scenario_events):
                yield _format_scenario_updated_event(deps.scenario_events[emitted_scenario_count])
                emitted_scenario_count += 1
            while emitted_question_count < len(deps.question_events):
                yield _format_interview_question_event(deps.question_events[emitted_question_count])
                emitted_question_count += 1

            async for text in result.stream_output(debounce_by=0.01):
                while emitted_scenario_count < len(deps.scenario_events):
                    yield _format_scenario_updated_event(deps.scenario_events[emitted_scenario_count])
                    emitted_scenario_count += 1
                while emitted_question_count < len(deps.question_events):
                    yield _format_interview_question_event(deps.question_events[emitted_question_count])
                    emitted_question_count += 1
                m = ModelResponse(parts=[TextPart(text)], timestamp=result.timestamp)
                converted = _to_model_message_response(m)
                if converted:
                    yield json.dumps(asdict(converted), ensure_ascii=False).encode("utf-8") + b"\n"

        while emitted_scenario_count < len(deps.scenario_events):
            yield _format_scenario_updated_event(deps.scenario_events[emitted_scenario_count])
            emitted_scenario_count += 1
        while emitted_question_count < len(deps.question_events):
            yield _format_interview_question_event(deps.question_events[emitted_question_count])
            emitted_question_count += 1

        if is_task_scoped:
            await usecase.append_messages(project_id, result.new_messages_json(), channel=channel)
    except Exception as exc:
        err_msg = f"抱歉，AI 助理連線遇到問題：{exc}"
        m = ModelResponse(parts=[TextPart(err_msg)], timestamp=datetime.now(timezone.utc))
        converted = _to_model_message_response(m)
        if converted:
            yield json.dumps(asdict(converted), ensure_ascii=False).encode("utf-8") + b"\n"


async def _generate_task_progress_events(
    task_id: str,
    request: Request,
    usecase: TaskUseCase,
) -> AsyncGenerator[bytes, None]:
    """輪詢 NodeODM 並即時向客戶端推播 SSE 任務進度事件。"""
    try:
        task = await usecase.get_task(task_id)
    except KeyError:
        yield _format_sse_data({"error": f"Task not found: {task_id}"})
        return

    # 連線首刻主動同步最新狀態並立即推播
    task, code = await usecase.sync_task_progress(task_id)
    last_emitted_progress = task.progress
    yield _format_sse_data(_task_to_dict(task))

    if _is_task_finished(last_emitted_progress, code):
        return

    while True:
        if await request.is_disconnected():
            break
        await asyncio.sleep(1.0)

        task, code = await usecase.sync_task_progress(task_id)
        if task.progress != last_emitted_progress or _is_task_finished(task.progress, code):
            last_emitted_progress = task.progress
            yield _format_sse_data(_task_to_dict(task))

        if _is_task_finished(task.progress, code):
            break


# ============================================================================
# 控制器主流程調度端點 (Task Router Orchestrator Endpoints)
# ============================================================================

@router.post("/odm-task")
async def create_odm_task(
    name: Annotated[str, Form()],
    files: list[UploadFile] = File(...),
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：接收空拍相片、派送 NodeODM 拼圖並持久化建立任務。"""
    files_payload = await prepare_uploads(files)
    async with SUBMISSION_LOCK:
        task = await usecase.create_task(name=name, files=files_payload)
    return success_response(data={"id": task.id, "name": task.name})


@router.post("/odm-task/init")
async def init_odm_task_upload(
    payload: InitOdmTaskPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """初始化分批上傳任務：檢查張數與容量上限並向 NodeODM 取得暫存 UUID。"""
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(400, "任務名稱不得為空")
    if payload.total_images > MAX_IMAGES:
        raise HTTPException(400, f"每個任務需要 1 至 {MAX_IMAGES} 張照片")
    if payload.total_bytes > MAX_UPLOAD_BYTES:
        raise HTTPException(
            413, f"每個任務上傳總量不得超過 {MAX_UPLOAD_BYTES // 1024 // 1024} MiB"
        )

    _prune_expired_upload_sessions()
    async with SUBMISSION_LOCK:
        task_id = await usecase.init_chunked_task(name=clean_name)
    _UPLOAD_SESSIONS[task_id] = _PendingUploadSession(
        task_id=task_id,
        name=clean_name,
        expected_images=payload.total_images,
    )
    return success_response(data={"upload_id": task_id, "name": clean_name})


@router.post("/odm-task/upload/{upload_id}")
async def upload_odm_task_batch(
    upload_id: str,
    files: list[UploadFile] = File(...),
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """上傳單批已驗證航拍影像至 NodeODM 分批上傳工作階段。"""
    _prune_expired_upload_sessions()
    session = _UPLOAD_SESSIONS.get(upload_id)
    if session is None:
        raise HTTPException(404, "找不到對應的上傳工作階段或已過期")

    async with session.lock:
        if _UPLOAD_SESSIONS.get(upload_id) is not session:
            raise HTTPException(404, "找不到對應的上傳工作階段或已過期")
        remaining_images = MAX_IMAGES - session.uploaded_images
        remaining_bytes = MAX_UPLOAD_BYTES - session.uploaded_bytes
        files_payload = await prepare_upload_batch(
            files,
            remaining_images=remaining_images,
            remaining_bytes=remaining_bytes,
        )
        await usecase.upload_chunked_task_files(upload_id, files_payload)
        session.uploaded_images += len(files_payload)
        session.uploaded_bytes += sum(item.size for item in files_payload)
        return success_response(
            data={
                "uploaded_images": session.uploaded_images,
                "uploaded_bytes": session.uploaded_bytes,
            }
        )


@router.post("/odm-task/commit/{upload_id}")
async def commit_odm_task_upload(
    upload_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """提交分批上傳任務，開始進行 NodeODM 正射影像拼接。"""
    _prune_expired_upload_sessions()
    session = _UPLOAD_SESSIONS.get(upload_id)
    if session is None:
        raise HTTPException(404, "找不到對應的上傳工作階段或已過期")

    async with session.lock:
        if _UPLOAD_SESSIONS.get(upload_id) is not session:
            raise HTTPException(404, "找不到對應的上傳工作階段或已過期")
        if session.uploaded_images < 1:
            raise HTTPException(400, f"每個任務需要 1 至 {MAX_IMAGES} 張照片")
        async with SUBMISSION_LOCK:
            task = await usecase.commit_chunked_task(
                upload_id, session.name, session.uploaded_images
            )
        _UPLOAD_SESSIONS.pop(upload_id, None)
        return success_response(
            data={"id": task.id, "name": task.name, "images": task.images}
        )


@router.delete("/odm-task/upload/{upload_id}")
async def cancel_odm_task_upload(upload_id: str) -> JSONResponse:
    """取消並移除分批上傳工作階段紀錄。"""
    _UPLOAD_SESSIONS.pop(upload_id, None)
    return success_response()


@router.get("/odm-task-info/{task_id}")
async def get_odm_task_info(
    task_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：查詢任務最新進度、同步持久化並回傳任務資訊。"""
    task = await usecase.get_task_info(task_id)
    return success_response(data=_task_to_dict(task))


@router.get("/odm-task-stream/{task_id}")
async def stream_odm_task_progress(
    task_id: str,
    request: Request,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> StreamingResponse:
    """主流程：建立 Server-Sent Events (SSE) 串流推播任務進度。"""
    await usecase.get_task(task_id)
    stream = _generate_task_progress_events(task_id, request, usecase)
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/odm-task-orthophoto/{task_id}")
async def get_odm_task_orthophoto(
    task_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> FileResponse:
    """主流程：取得航拍正射圖成果（必要時由 UseCase 自 NodeODM 下載轉換快取）。"""
    file_path = await usecase.get_orthophoto_path(task_id)
    return FileResponse(file_path, media_type="image/png")


@router.get("/odm-task-formulas")
async def get_odm_task_formulas() -> JSONResponse:
    """主流程：查詢系統目前支援之純 RGB 植生／色彩指標清單。"""
    rgb_algos = [
        {
            "id": a["id"],
            "label": a.get("label", a["id"]),
            "badge": a.get("badge", "RGB 可見光"),
            "expr": a["expr"],
            "help": str(a.get("help", "")),
            "limitation": str(a.get("limitation", "")),
            "range": a.get("range", (-1, 1)),
        }
        for a in get_algorithm_list()
    ]
    return success_response(data=rgb_algos)


@router.get("/odm-task-spectral/{task_id}")
async def get_odm_task_spectral(
    task_id: str,
    formula: str = "VARI",
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> FileResponse:
    """主流程：取得或計算指定專案在特定植生指標（如 VARI）下之光譜熱圖。"""
    file_path = await usecase.get_spectral_image_path(task_id, formula)
    return FileResponse(file_path, media_type="image/png")


@router.get("/odm-task-list")
async def get_odm_task_list(
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：查詢所有任務清單。"""
    tasks = await usecase.get_tasks()
    return success_response(data=[_task_to_dict(t) for t in tasks])


@router.post("/region-statistics/{task_id}")
async def get_region_statistics(
    task_id: str,
    payload: RegionStatisticsPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """Read all RGB algorithm statistics for the supplied normalized polygon."""
    statistics = await usecase.get_region_statistics(task_id, payload.points)
    return success_response(data=statistics)


@router.get("/plots-statistics/{task_id}")
async def get_plots_statistics(
    task_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """Batch-read RGB & spectral statistics for all saved plots, CK baseline, and treatment groups."""
    statistics = await usecase.get_plots_statistics(task_id)
    return success_response(data=statistics)


@router.post("/patrol-review/{task_id}")
async def post_patrol_review(
    task_id: str,
    payload: PatrolReviewPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
    session: Session = Depends(get_session),
) -> JSONResponse:
    result = await review_plot(
        usecase, task_id, payload.plot_number, payload.formulas, payload.patrol_revision,
        reserve=lambda: consume_chat_quota(session), interpret=interpret_crop,
    )
    return success_response(data=result)


@router.get("/odm-task-export/{task_id}")
async def export_odm_task_image(
    task_id: str,
    file_format: Annotated[Literal["tiff", "jpg", "pdf"], Query(alias="format")] = "tiff",
    formula: str = "rgb",
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> FileResponse:
    """Download a complete image attachment without modifying task state."""
    task = await usecase.get_task(task_id)
    formula_id = "rgb" if formula.strip().casefold() == "rgb" else normalize_rgb_formula(formula)
    path = await usecase.get_image_export_path(task_id, formula_id, file_format)
    return FileResponse(
        path,
        media_type=EXPORT_MEDIA_TYPES[file_format],
        filename=export_filename(task.name, task_id, formula_id, file_format),
    )


@router.delete("/odm-task/{task_id}")
async def delete_odm_task(
    task_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：刪除指定任務與關聯影像資產。"""
    await usecase.delete_task(task_id)
    return success_response()


@router.get("/plots/{task_id}")
async def get_plots(
    task_id: str,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：查詢指定航拍任務之小區列表。"""
    plots = await usecase.get_plots(task_id)
    return success_response(data=[asdict(p) for p in plots])


@router.put("/plots/{task_id}")
async def update_plots(
    task_id: str,
    payload: UpdatePlotsPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：整包批次更新指定航拍任務之小區幾何座標與處理設定。"""
    plots_data = [p.model_dump() for p in payload.plots]
    updated_plots = await usecase.update_plots(task_id, plots_data)
    return success_response(data=[asdict(p) for p in updated_plots])


@router.patch("/scenario/{task_id}")
async def update_task_scenario(
    task_id: str,
    payload: UpdateScenarioPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：更新指定航拍任務之試驗情境特徵。"""
    updated_scenario = await usecase.update_scenario(task_id, payload.scenario)
    return success_response(data=updated_scenario)


@router.post("/detect-plots/{task_id}")
async def detect_plots(
    task_id: str,
    payload: DetectPlotsPayload,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    suggestions = await usecase.suggest_plots(task_id, payload.existing)
    return success_response(data=suggestions)


@router.post("/detect-markers/{task_id}")
async def detect_markers(
    task_id: str,
    payload: DetectMarkersPayload | None = None,
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：自動偵測空拍圖中田間 4 個白色定位標記牌座標。"""
    roi = payload.roi if payload else None
    corners = await usecase.detect_plot_markers(task_id, roi)
    return success_response(data={"corners": corners})


@router.post("/chat")
async def post_chat(
    request: PostChatRequest,
    usecase: TaskUseCase = Depends(get_task_usecase),
    task_port: TaskPort = Depends(get_task_repo),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    """主流程：接收使用者提問並啟動 Pydantic AI Agent 串流回應。"""
    if request.project_id and request.project_id != "home":
        await usecase.get_task(request.project_id)
    consume_chat_quota(session)
    stream = _stream_agent_dialogue(
        request.prompt,
        request.project_id,
        usecase,
        task_port,
        mode=request.mode,
        selected_plot_numbers=request.selected_plot_numbers,
        current_formula=request.current_formula,
    )
    return StreamingResponse(stream, media_type="text/plain")


@router.get("/chat")
@router.get("/chat/")
async def get_chat(
    project_id: str = "home",
    channel: Literal["default", "spectral"] = "default",
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> Response:
    """主流程：查詢指定專案與頻道之對話歷史列表。"""
    if not project_id or project_id == "home":
        return Response(b"", media_type="text/plain")
    msgs = await usecase.get_messages(project_id, channel=channel)

    serialized = []
    for m in msgs:
        converted = _to_model_message_response(m)
        if converted:
            serialized.append(json.dumps(asdict(converted), ensure_ascii=False).encode("utf-8"))
    if channel == "default":
        pending_question = _extract_pending_interview_question(msgs)
        if pending_question:
            serialized.append(
                json.dumps({"type": "interview_question", "question": pending_question}, ensure_ascii=False).encode("utf-8")
            )
    return Response(b"\n".join(serialized), media_type="text/plain")


@router.delete("/chat")
@router.delete("/chat/")
async def delete_chat(
    project_id: str = "home",
    channel: Literal["default", "spectral"] = "default",
    usecase: TaskUseCase = Depends(get_task_usecase),
) -> JSONResponse:
    """主流程：清空指定專案與頻道之對話歷史紀錄。"""
    if project_id and project_id != "home":
        await usecase.clear_messages(project_id, channel=channel)
    return success_response()
