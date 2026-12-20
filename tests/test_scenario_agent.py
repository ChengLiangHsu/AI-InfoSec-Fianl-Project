from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.test import TestModel

from src.agents.pydantic_agent import (
    ChatDeps,
    DynamicFieldInput,
    InterviewQuestionOption,
    TrialGroupInput,
    ask_clarifying_question,
    scenario_agent,
    upsert_trial_scenario_form,
)
from src.controllers.task import _extract_pending_interview_question, _stream_agent_dialogue
from src.entities.task import Plot, Task
from src.usecases.ports.task import TaskPort
from src.usecases.task import SCENARIO_CONTROL_COLOR, _normalize_scenario_data


class _InMemoryTaskPort(TaskPort):
    def __init__(self, task: Task) -> None:
        self.task = task
        self.saved_scenarios: list[dict[str, Any]] = []
        self.messages_log: list[Any] = []

    async def add_task(self, task: Task) -> None:
        self.task = task

    async def get_task(self, task_id: str) -> Task:
        if task_id != self.task.id:
            raise KeyError(task_id)
        return self.task

    async def get_tasks(self) -> list[Task]:
        return [self.task]

    async def update_task(self, task_id: str, data: dict[str, Any]) -> None:
        pass

    async def delete_task(self, task_id: str) -> None:
        pass

    async def get_plots(self, task_id: str) -> list[Plot]:
        return self.task.plots

    async def update_plots(self, task_id: str, plots: list[Plot]) -> None:
        self.task.plots = plots

    async def update_scenario(self, task_id: str, scenario: dict[str, Any]) -> None:
        self.task.scenario = scenario
        self.saved_scenarios.append(scenario)

    async def get_messages(self, task_id: str, channel: str = "default") -> list[Any]:
        return []

    async def add_messages(
        self, task_id: str, new_messages: str | bytes, channel: str = "default"
    ) -> None:
        self.messages_log.append((channel, new_messages))

    async def clear_messages(self, task_id: str, channel: str = "default") -> None:
        self.messages_log.clear()


class _DummyUseCase:
    def __init__(self, port: _InMemoryTaskPort) -> None:
        self.port = port

    async def get_messages(self, task_id: str, channel: str = "default") -> list[Any]:
        return await self.port.get_messages(task_id, channel=channel)

    async def append_messages(
        self, task_id: str, new_messages: str | bytes, channel: str = "default"
    ) -> None:
        await self.port.add_messages(task_id, new_messages, channel=channel)


def test_normalize_v2_pesticide_scenario_enforces_locked_ck_and_units() -> None:
    raw = {
        "version": 2,
        "type": "pesticide",
        "title": "稻熱病藥效試驗",
        "metadata_fields": [
            {"key": "crop", "label": "作物", "type": "text"},
            {"key": "spray_date", "label": "施藥日期", "type": "date"},
        ],
        "metadata_values": {"crop": "水稻", "spray_date": "2026-11-20"},
        "group_fields": [
            {"key": "treatment", "label": "藥劑名稱", "type": "text", "required": True},
            {"key": "dose", "label": "稀釋倍數", "type": "number", "unit": "倍", "required": True},
            {"key": "method", "label": "噴施方式", "type": "select", "options": ["葉面噴灑", "無人機"]},
        ],
        "categories": [
            {
                "name": "",
                "is_control": False,
                "values": {"treatment": "快得寧", "dose": 500, "method": "葉面噴灑"},
            },
            {
                "name": "未施藥對照 (CK)",
                "color": "#ff0000",
                "is_control": True,
                "values": {"treatment": "should_clear"},
            },
            {
                "name": "重複對照",
                "is_control": True,
                "values": {"treatment": "亞托敏", "dose": 1000, "method": "無人機"},
            },
        ],
    }

    normalized = _normalize_scenario_data(raw)
    assert normalized["version"] == 2
    cats = normalized["categories"]
    assert len(cats) == 3

    # CK must always be index 0 with fixed color and empty values
    assert cats[0]["is_control"] is True
    assert cats[0]["name"] == "未施藥對照 (CK)"
    assert cats[0]["color"] == SCENARIO_CONTROL_COLOR
    assert cats[0]["values"] == {}
    assert cats[0]["treatment"] == ""
    assert cats[0]["dose"] == ""

    # Remaining categories must not be control and derive name/treatment/dose
    assert cats[1]["is_control"] is False
    assert cats[1]["name"] == "快得寧 500倍"
    assert cats[1]["treatment"] == "快得寧"
    assert cats[1]["dose"] == "500倍"

    assert cats[2]["is_control"] is False
    assert cats[2]["treatment"] == "亞托敏"
    assert cats[2]["dose"] == "1000倍"


def test_normalize_v2_variety_scenario_without_dose_field() -> None:
    raw = {
        "version": 2,
        "type": "variety",
        "title": "水稻品種比較試驗",
        "group_fields": [
            {"key": "variety", "label": "品種名稱", "type": "text", "required": True},
            {"key": "organic", "label": "有機栽培", "type": "boolean"},
        ],
        "categories": [
            {"name": "標準對照 (CK)", "is_control": True},
            {"values": {"variety": "台農71號", "organic": True}},
            {"values": {"variety": "台南11號", "organic": False}},
        ],
    }

    normalized = _normalize_scenario_data(raw)
    cats = normalized["categories"]
    assert cats[0]["is_control"] is True
    assert cats[1]["name"] == "台農71號"
    assert cats[1]["treatment"] == "台農71號"
    assert cats[1]["dose"] == ""
    assert cats[2]["name"] == "台南11號"
    assert cats[2]["dose"] == ""


def test_upsert_trial_scenario_form_tool_saves_and_records_event() -> None:
    task = Task(id="proj-1", name="水稻田區", images=10, progress=100)
    port = _InMemoryTaskPort(task)
    deps = ChatDeps(project_id="proj-1", task_port=port)

    class _FakeCtx:
        def __init__(self, d: ChatDeps) -> None:
            self.deps = d

    res = asyncio.run(
        upsert_trial_scenario_form(
            _FakeCtx(deps),  # type: ignore[arg-type]
            scenario_type="variety",
            title="水稻品種試驗",
            description="比較不同水稻品種生長勢",
            control_label="標準對照 (CK)",
            metadata_fields=[DynamicFieldInput(key="crop", label="作物", type="text")],
            metadata_values={"crop": "水稻"},
            group_fields=[
                DynamicFieldInput(key="variety", label="品種名稱", type="text", required=True),
                DynamicFieldInput(key="sowing_date", label="播種日期", type="date"),
            ],
            groups=[
                TrialGroupInput(values={"variety": "台農71號", "sowing_date": "2026-08-01"}),
                TrialGroupInput(values={"variety": "高雄147號", "sowing_date": "2026-08-01"}),
            ],
        )
    )

    assert res["status"] == "saved"
    assert len(port.saved_scenarios) == 1
    assert len(deps.scenario_events) == 1
    saved = port.saved_scenarios[0]
    assert saved["categories"][0]["is_control"] is True
    assert saved["categories"][0]["name"] == "標準對照 (CK)"
    assert saved["categories"][1]["treatment"] == "台農71號"
    assert saved["categories"][1]["dose"] == ""


def test_stream_agent_dialogue_scenario_mode_emits_scenario_updated_event() -> None:
    task = Task(id="proj-stream", name="測試專案", images=5, progress=100)
    port = _InMemoryTaskPort(task)
    usecase = _DummyUseCase(port)

    test_model = TestModel(
        call_tools=["upsert_trial_scenario_form"],
        custom_output_text="已幫你建好表單囉！",
    )

    async def _collect() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        with scenario_agent.override(model=test_model):
            async for chunk in _stream_agent_dialogue(
                prompt="我想做水稻品種比較",
                project_id="proj-stream",
                usecase=usecase,  # type: ignore[arg-type]
                task_port=port,
                mode="scenario",
            ):
                for line in chunk.decode("utf-8").splitlines():
                    if line.strip():
                        events.append(json.loads(line))
        return events

    events = asyncio.run(_collect())
    scenario_events = [e for e in events if e.get("type") == "scenario_updated"]
    assert len(scenario_events) == 1
    assert scenario_events[0]["scenario"]["version"] == 2
    assert scenario_events[0]["scenario"]["categories"][0]["is_control"] is True
    assert any(
        e.get("role") == "assistant" and "已幫你建好表單囉" in e["versions"][0]["content"]
        for e in events
    )


def test_ask_clarifying_question_tool_normalizes_and_records_event() -> None:
    task = Task(id="proj-q", name="玉米田區", images=8, progress=100)
    port = _InMemoryTaskPort(task)
    deps = ChatDeps(project_id="proj-q", task_port=port)

    class _FakeCtx:
        def __init__(self, d: ChatDeps) -> None:
            self.deps = d

    res = asyncio.run(
        ask_clarifying_question(
            _FakeCtx(deps),  # type: ignore[arg-type]
            question="這次試驗的目標作物是什麼？",
            options=[
                InterviewQuestionOption(label="玉米", description="雜糧作物", recommended=False),
                InterviewQuestionOption(label="水稻", description="常見水田試驗", recommended=True),
                InterviewQuestionOption(label="甘藍", description="葉菜類", recommended=True),
            ],
            is_multi_select=False,
            step_label="第 2 步 · 確認作物",
            can_generate_now=False,
        )
    )

    assert res["status"] == "question_rendered"
    assert len(deps.question_events) == 1
    q = deps.question_events[0]
    assert q["question"] == "這次試驗的目標作物是什麼？"
    assert q["step_label"] == "第 2 步 · 確認作物"
    # Recommended option moved to index 0, and single-select enforces at most 1 recommended
    assert q["options"][0]["label"] == "水稻"
    assert q["options"][0]["recommended"] is True
    assert sum(1 for o in q["options"] if o["recommended"]) == 1


def test_stream_agent_dialogue_emits_interview_question_event() -> None:
    task = Task(id="proj-q-stream", name="測試專案", images=5, progress=100)
    port = _InMemoryTaskPort(task)
    usecase = _DummyUseCase(port)

    test_model = TestModel(
        call_tools=["ask_clarifying_question"],
        custom_output_text="好喔，我們先確認一下作物種類～",
    )

    async def _collect() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        with scenario_agent.override(model=test_model):
            async for chunk in _stream_agent_dialogue(
                prompt="我想做農藥藥效試驗",
                project_id="proj-q-stream",
                usecase=usecase,  # type: ignore[arg-type]
                task_port=port,
                mode="scenario",
            ):
                for line in chunk.decode("utf-8").splitlines():
                    if line.strip():
                        events.append(json.loads(line))
        return events

    events = asyncio.run(_collect())
    q_events = [e for e in events if e.get("type") == "interview_question"]
    assert len(q_events) == 1
    assert "question" in q_events[0]
    assert isinstance(q_events[0]["question"]["options"], list)


def test_extract_pending_interview_question_from_history() -> None:
    q_call = ModelResponse(
        parts=[
            ToolCallPart(
                tool_name="ask_clarifying_question",
                args={
                    "question": "請選擇作物",
                    "options": [{"label": "水稻", "recommended": True}, {"label": "玉米"}],
                    "is_multi_select": False,
                },
            )
        ]
    )
    pending = _extract_pending_interview_question([q_call])
    assert pending is not None
    assert pending["question"] == "請選擇作物"
    assert pending["options"][0]["label"] == "水稻"

    # Once user answers, pending question is cleared
    answered = _extract_pending_interview_question(
        [q_call, ModelRequest(parts=[UserPromptPart(content="水稻")])]
    )
    assert answered is None

    # Once form is upserted, pending question is cleared
    form_saved = _extract_pending_interview_question(
        [
            q_call,
            ModelResponse(parts=[ToolCallPart(tool_name="upsert_trial_scenario_form", args={})]),
        ]
    )
    assert form_saved is None


def test_normalize_scenario_disambiguates_same_treatment_and_dose_by_other_fields() -> None:
    raw = {
        "version": 2,
        "type": "custom",
        "title": "生物刺激素比較",
        "group_fields": [
            {"key": "item", "label": "品項名稱", "type": "text"},
            {"key": "method", "label": "施用方式", "type": "select", "options": ["葉面噴施", "土壤灌根"]},
            {"key": "dose", "label": "稀釋倍數", "type": "number", "unit": "倍"},
            {"key": "date", "label": "處理日期", "type": "date"},
        ],
        "categories": [
            {"id": "ck", "name": "空白對照 (CK)", "is_control": True, "values": {}},
            {
                "id": "g1",
                "name": "生物刺激素(試) 800倍",
                "color": "#10b981",
                "is_control": False,
                "values": {"item": "生物刺激素(試)", "method": "葉面噴施", "dose": 800, "date": ""},
            },
            {
                "id": "g2",
                "name": "生物刺激素(試) 800倍",
                "color": "#8b5cf6",
                "is_control": False,
                "values": {"item": "生物刺激素(試)", "method": "土壤灌根", "dose": 800, "date": ""},
            },
            {
                "id": "g3",
                "name": "常規對照藥劑 1000倍",
                "color": "#f59e0b",
                "is_control": False,
                "values": {"item": "常規對照藥劑", "method": "葉面噴施", "dose": 1000, "date": ""},
            },
        ],
    }

    normalized = _normalize_scenario_data(raw)
    cats = normalized["categories"]
    assert len(cats) == 4
    assert "葉面噴施" in cats[1]["treatment"]
    assert "土壤灌根" in cats[2]["treatment"]
    assert cats[1]["treatment"] != cats[2]["treatment"]
    assert cats[3]["treatment"] == "常規對照藥劑"

    # Idempotent
    normalized_twice = _normalize_scenario_data(normalized)
    assert normalized_twice["categories"][1]["treatment"] == cats[1]["treatment"]
    assert normalized_twice["categories"][2]["treatment"] == cats[2]["treatment"]


def test_update_plots_and_scenario_verify_persistence() -> None:
    import pytest
    from src.usecases.task import TaskUseCase

    class _DroppingTaskPort(_InMemoryTaskPort):
        def __init__(self, task: Task, drop_plots: bool = False, drop_categories: bool = False) -> None:
            super().__init__(task)
            self.drop_plots = drop_plots
            self.drop_categories = drop_categories

        async def update_plots(self, task_id: str, plots: list[Plot]) -> None:
            self.task.plots = plots[:-1] if (self.drop_plots and plots) else plots

        async def update_scenario(self, task_id: str, scenario: dict[str, Any]) -> None:
            if self.drop_categories and isinstance(scenario.get("categories"), list):
                broken = dict(scenario)
                broken["categories"] = scenario["categories"][:-1]
                self.task.scenario = broken
            else:
                self.task.scenario = scenario

    task = Task(id="verify-1", name="驗證測試", images=5, progress=100)
    ok_usecase = TaskUseCase(task_port=_DroppingTaskPort(task), odm_port=None)  # type: ignore[arg-type]

    plots_payload = [
        {"plot_number": 1, "coords": "[[0.1,0.1],[0.2,0.1],[0.2,0.2]]", "is_control": True},
        {"plot_number": 2, "coords": "[[0.3,0.1],[0.4,0.1],[0.4,0.2]]", "is_control": False, "treatment": "A", "dose": "800倍"},
    ]
    persisted = asyncio.run(ok_usecase.update_plots("verify-1", plots_payload))
    assert len(persisted) == 2

    drop_plots_uc = TaskUseCase(
        task_port=_DroppingTaskPort(Task(id="verify-2", name="漏寫測試", images=5, progress=100), drop_plots=True),
        odm_port=None,  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimeError, match="小區儲存驗證失敗"):
        asyncio.run(drop_plots_uc.update_plots("verify-2", plots_payload))

    scenario_payload = {
        "version": 2,
        "type": "custom",
        "title": "四組測試",
        "group_fields": [{"key": "item", "label": "品項名稱", "type": "text"}],
        "categories": [
            {"id": "ck", "name": "CK", "is_control": True, "values": {}},
            {"id": "g1", "name": "A", "is_control": False, "values": {"item": "A"}},
            {"id": "g2", "name": "B", "is_control": False, "values": {"item": "B"}},
            {"id": "g3", "name": "C", "is_control": False, "values": {"item": "C"}},
        ],
    }
    saved_sc = asyncio.run(ok_usecase.update_scenario("verify-1", scenario_payload))
    assert len(saved_sc["categories"]) == 4

    drop_sc_uc = TaskUseCase(
        task_port=_DroppingTaskPort(Task(id="verify-3", name="情境漏寫", images=5, progress=100), drop_categories=True),
        odm_port=None,  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimeError, match="情境表單儲存驗證失敗"):
        asyncio.run(drop_sc_uc.update_scenario("verify-3", scenario_payload))


def test_normalize_scenario_second_order_collision_and_stale_treatment() -> None:
    # Second-order collision: row 1 disambiguates to "A · 葉面噴施", colliding with row 3's base name
    collision_raw = {
        "version": 2,
        "type": "custom",
        "title": "二階碰撞測試",
        "group_fields": [
            {"key": "item", "label": "品項名稱", "type": "text"},
            {"key": "method", "label": "施用方式", "type": "select", "options": ["葉面噴施", "土壤灌根", "滴灌"]},
            {"key": "dose", "label": "稀釋倍數", "type": "number", "unit": "倍"},
        ],
        "categories": [
            {"id": "ck", "name": "CK", "is_control": True, "values": {}},
            {"id": "g1", "name": "", "color": "#10b981", "is_control": False, "values": {"item": "A", "method": "葉面噴施", "dose": 800}},
            {"id": "g2", "name": "", "color": "#8b5cf6", "is_control": False, "values": {"item": "A", "method": "土壤灌根", "dose": 800}},
            {"id": "g3", "name": "", "color": "#f59e0b", "is_control": False, "values": {"item": "A · 葉面噴施", "method": "滴灌", "dose": 800}},
        ],
    }

    normalized = _normalize_scenario_data(collision_raw)
    keys = [(c["treatment"], c["dose"]) for c in normalized["categories"][1:]]
    assert len(set(keys)) == 3
    assert "滴灌" in normalized["categories"][3]["treatment"]

    normalized_twice = _normalize_scenario_data(normalized)
    keys_twice = [(c["treatment"], c["dose"]) for c in normalized_twice["categories"][1:]]
    assert keys_twice == keys

    # Stale treatment must not persist when primary field is empty and method changes
    stale_raw = {
        "version": 2,
        "type": "custom",
        "title": "空品項名稱測試",
        "group_fields": [
            {"key": "item", "label": "品項名稱", "type": "text"},
            {"key": "method", "label": "施用方式", "type": "text"},
            {"key": "dose", "label": "稀釋倍數", "type": "number", "unit": "倍"},
        ],
        "categories": [
            {"id": "ck", "name": "CK", "is_control": True, "values": {}},
            {
                "id": "g1",
                "name": "800倍 · 葉面噴施 800倍",
                "treatment": "800倍 · 葉面噴施",
                "dose": "800倍",
                "is_control": False,
                "values": {"item": "", "method": "滴灌", "dose": 800},
            },
            {
                "id": "g2",
                "name": "800倍 · 土壤灌根 800倍",
                "treatment": "800倍 · 土壤灌根",
                "dose": "800倍",
                "is_control": False,
                "values": {"item": "", "method": "土壤灌根", "dose": 800},
            },
        ],
    }
    stale_norm = _normalize_scenario_data(stale_raw)
    assert "滴灌" in stale_norm["categories"][1]["treatment"]
    assert "葉面噴施" not in stale_norm["categories"][1]["treatment"]
    assert "土壤灌根" in stale_norm["categories"][2]["treatment"]
