"""Coordinate one read-only patrol review."""
import asyncio
from collections.abc import Awaitable, Callable

from src.entities.task import Plot, Task
from src.usecases.task import TaskUseCase, _normalize_recommended_formulas
from src.utility.formulas import RGB_ALGORITHMS
from src.utility.patrol_evidence import patrol_image, plot_alerts, require_revision

Interpret = Callable[[bytes, list[dict]], Awaitable[dict[str, str]]]


def _find_plot(task: Task, number: int) -> Plot:
    if task.progress != 100:
        raise RuntimeError("請等待正射影像拼接完成。")
    matches = [p for p in task.plots if p.plot_number == number]
    if len(matches) != 1:
        raise KeyError("找不到唯一對應的小區，請重新載入專案。")
    return matches[0]


def _check_scope(task: Task, formulas: list[str]) -> None:
    allowed = _normalize_recommended_formulas(task.scenario.get("recommended_formulas"))
    if len(set(formulas)) != len(formulas) or not set(formulas).issubset(allowed or RGB_ALGORITHMS):
        raise ValueError("指標重複或不在本次試驗範圍內。")


async def review_plot(
    tasks: TaskUseCase,
    task_id: str,
    number: int,
    formulas: list[str],
    revision: str,
    reserve: Callable[[], None],
    interpret: Interpret,
) -> dict:
    task = await tasks.get_task(task_id)
    plot = _find_plot(task, number)
    _check_scope(task, formulas)
    path = await tasks.get_orthophoto_path(task_id)
    require_revision(task, path, revision)
    batch = await tasks.get_plots_statistics(task_id)
    if batch["patrol_revision"] != revision:
        raise RuntimeError("小區資料已更新，請重新載入專案。")
    alerts = plot_alerts(batch, number, formulas)
    image = await asyncio.to_thread(patrol_image, path, plot)
    require_revision(await tasks.get_task(task_id), path, revision)
    reserve()
    analysis = await interpret(image, alerts)
    require_revision(await tasks.get_task(task_id), path, revision)
    return {
        "task_id": task_id, "plot_number": number, "patrol_revision": revision,
        "evidence": alerts, "analysis": analysis,
    }
