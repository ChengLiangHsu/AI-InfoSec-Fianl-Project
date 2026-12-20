from __future__ import annotations

import asyncio
from io import BytesIO
import json
from typing import Any

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest

from src.config import MAX_IMAGES, MAX_UPLOAD_BYTES
from src.controllers.dependencies import get_task_usecase
from src.controllers.system import router as system_router
from src.controllers.task import _UPLOAD_SESSIONS, router as task_router
from src.controllers.uploads import prepare_upload_batch, prepare_uploads
from src.entities.task import Plot, Task
from src.entities.upload import UploadImage
from src.presenter.body_limit import BodyLimitMiddleware
from src.presenter.error_handlers import register_error_handlers
from src.requesters.odm import OdmRequester
from src.usecases.ports.odm import OdmPort
from src.usecases.ports.task import TaskPort
from src.usecases.task import TaskUseCase


def _make_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (4, 4), (40, 160, 60)).save(buf, format="PNG")
    return buf.getvalue()


PNG_BYTES = _make_png_bytes()


def _make_upload_file(filename: str, data: bytes = PNG_BYTES) -> UploadFile:
    return UploadFile(filename=filename, file=BytesIO(data), size=len(data))


class _InMemoryTaskPort(TaskPort):
    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}

    async def add_task(self, task: Task) -> None:
        self.tasks[task.id] = task

    async def get_task(self, task_id: str) -> Task:
        if task_id not in self.tasks:
            raise KeyError(task_id)
        return self.tasks[task_id]

    async def get_tasks(self) -> list[Task]:
        return list(self.tasks.values())

    async def update_task(self, task_id: str, data: dict[str, Any]) -> None:
        raise NotImplementedError

    async def delete_task(self, task_id: str) -> None:
        self.tasks.pop(task_id, None)

    async def get_plots(self, task_id: str) -> list[Plot]:
        return []

    async def update_plots(self, task_id: str, plots: list[Plot]) -> None:
        raise NotImplementedError

    async def update_scenario(self, task_id: str, scenario: dict[str, Any]) -> None:
        raise NotImplementedError

    async def get_messages(self, task_id: str, channel: str = "default") -> list[Any]:
        return []

    async def add_messages(
        self, task_id: str, new_messages: str | bytes, channel: str = "default"
    ) -> None:
        raise NotImplementedError

    async def clear_messages(self, task_id: str, channel: str = "default") -> None:
        raise NotImplementedError


class _FakeOdmPort(OdmPort):
    def __init__(self) -> None:
        self.inits: list[tuple[str | None, list[dict[str, Any]] | None]] = []
        self.batches: dict[str, list[str]] = {}
        self.committed: list[str] = []
        self.removed: list[str] = []

    async def check_alive(self, timeout: float = 2.0) -> bool:
        return True

    async def get_node_info(self, timeout: float = 10.0) -> dict[str, Any]:
        return {}

    async def create_task(
        self,
        files: list[UploadImage],
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 600.0,
    ) -> str:
        return "task-single-1"

    async def init_task_upload(
        self,
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 30.0,
    ) -> str:
        task_id = f"upload-task-{len(self.inits) + 1}"
        self.inits.append((name, options))
        self.batches[task_id] = []
        return task_id

    async def upload_task_files(
        self,
        task_id: str,
        files: list[UploadImage],
        timeout: float = 300.0,
    ) -> None:
        self.batches.setdefault(task_id, []).extend(item.filename for item in files)

    async def commit_task_upload(self, task_id: str, timeout: float = 60.0) -> str:
        self.committed.append(task_id)
        return task_id

    async def get_task_info(self, task_id: str, timeout: float = 10.0) -> dict[str, Any]:
        return {}

    async def count_active_tasks(self) -> int:
        return 0

    async def download_task_assets(
        self, task_id: str, asset: str = "all.zip", timeout: float = 120.0
    ) -> bytes:
        return b""

    async def remove_task(self, task_id: str, timeout: float = 10.0) -> bool:
        self.removed.append(task_id)
        return True


def _build_test_client() -> tuple[TestClient, _InMemoryTaskPort, _FakeOdmPort]:
    task_port = _InMemoryTaskPort()
    odm_port = _FakeOdmPort()
    usecase = TaskUseCase(task_port=task_port, odm_port=odm_port)

    app = FastAPI()
    register_error_handlers(app)
    app.add_middleware(BodyLimitMiddleware)
    app.include_router(system_router)
    app.include_router(task_router, prefix="/api/task")
    app.dependency_overrides[get_task_usecase] = lambda: usecase
    return TestClient(app), task_port, odm_port


def test_default_limits_and_session_endpoint() -> None:
    assert MAX_IMAGES == 700
    assert MAX_UPLOAD_BYTES == 9 * 1024 * 1024 * 1024

    client, _, _ = _build_test_client()
    res = client.get("/api/session")
    assert res.status_code == 200
    limits = res.json()["data"]["limits"]
    assert limits["images"] == 700
    assert limits["upload_bytes"] == 9 * 1024 * 1024 * 1024


def test_prepare_uploads_accepts_700_and_rejects_701() -> None:
    files_700 = [_make_upload_file(f"img_{i:03d}.png") for i in range(700)]
    prepared = asyncio.run(prepare_uploads(files_700))
    assert len(prepared) == 700

    files_701 = [_make_upload_file(f"img_{i:03d}.png") for i in range(701)]
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(prepare_uploads(files_701))
    assert exc_info.value.status_code == 400


def test_prepare_upload_batch_enforces_remaining_limits_and_security() -> None:
    with pytest.raises(HTTPException) as count_exc:
        asyncio.run(
            prepare_upload_batch(
                [_make_upload_file("a.png"), _make_upload_file("b.png")],
                remaining_images=1,
                remaining_bytes=1024 * 1024,
            )
        )
    assert count_exc.value.status_code == 400

    with pytest.raises(HTTPException) as size_exc:
        asyncio.run(
            prepare_upload_batch(
                [_make_upload_file("a.png")],
                remaining_images=10,
                remaining_bytes=10,
            )
        )
    assert size_exc.value.status_code == 413

    with pytest.raises(HTTPException) as bad_exc:
        asyncio.run(
            prepare_upload_batch(
                [_make_upload_file("evil.jpg", b"<html><script>alert(1)</script></html>")],
                remaining_images=10,
                remaining_bytes=1024 * 1024,
            )
        )
    assert bad_exc.value.status_code == 400


def test_chunked_upload_routes_700_images_and_enforce_limits() -> None:
    _UPLOAD_SESSIONS.clear()
    client, task_port, odm_port = _build_test_client()

    # 701 rejected at /init
    res_too_many = client.post(
        "/api/task/odm-task/init",
        json={"name": "TooMany", "total_images": 701, "total_bytes": 701 * len(PNG_BYTES)},
    )
    assert res_too_many.status_code == 400

    # Valid init for 700 images
    res_init = client.post(
        "/api/task/odm-task/init",
        json={"name": "Field700", "total_images": 700, "total_bytes": 700 * len(PNG_BYTES)},
    )
    assert res_init.status_code == 200
    upload_id = res_init.json()["data"]["upload_id"]

    # Upload 35 batches of 20 images = 700 images total
    for batch_idx in range(35):
        files = [
            ("files", (f"img_{batch_idx:02d}_{i:02d}.png", PNG_BYTES, "image/png"))
            for i in range(20)
        ]
        res_up = client.post(f"/api/task/odm-task/upload/{upload_id}", files=files)
        assert res_up.status_code == 200
        assert res_up.json()["data"]["uploaded_images"] == (batch_idx + 1) * 20

    # 701st image rejected cumulatively
    res_extra = client.post(
        f"/api/task/odm-task/upload/{upload_id}",
        files=[("files", ("extra.png", PNG_BYTES, "image/png"))],
    )
    assert res_extra.status_code == 400

    # Commit succeeds and records 700 images
    res_commit = client.post(f"/api/task/odm-task/commit/{upload_id}")
    assert res_commit.status_code == 200
    data = res_commit.json()["data"]
    assert data["id"] == upload_id
    assert data["images"] == 700
    assert task_port.tasks[upload_id].images == 700
    assert len(odm_port.batches[upload_id]) == 700
    assert upload_id in odm_port.committed
    assert upload_id not in _UPLOAD_SESSIONS

    # Delete cancels session and subsequent upload returns 404
    res_init2 = client.post(
        "/api/task/odm-task/init",
        json={"name": "ToCancel", "total_images": 2, "total_bytes": 2 * len(PNG_BYTES)},
    )
    assert res_init2.status_code == 200
    cancel_id = res_init2.json()["data"]["upload_id"]
    assert client.delete(f"/api/task/odm-task/upload/{cancel_id}").status_code == 200
    res_after_del = client.post(
        f"/api/task/odm-task/upload/{cancel_id}",
        files=[("files", ("a.png", PNG_BYTES, "image/png"))],
    )
    assert res_after_del.status_code == 404


def test_body_limit_middleware_allows_upload_paths_and_blocks_large_chat() -> None:
    app = FastAPI()

    @app.post("/api/task/odm-task")
    async def _single() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/api/task/odm-task/upload/{upload_id}")
    async def _chunk(upload_id: str) -> dict[str, bool]:
        return {"ok": True}

    @app.post("/api/task/chat")
    async def _chat() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(BodyLimitMiddleware)
    client = TestClient(app)

    big_size = 5 * 1024 * 1024  # 5 MiB (> 4 MiB non-upload limit)
    big_body = b"x" * big_size

    assert (
        client.post(
            "/api/task/odm-task",
            content=big_body,
            headers={"content-type": "application/octet-stream"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/task/odm-task/upload/abc",
            content=big_body,
            headers={"content-type": "application/octet-stream"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/task/chat",
            content=big_body,
            headers={"content-type": "application/octet-stream"},
        ).status_code
        == 413
    )


def test_odm_requester_init_sends_multipart_form_data() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["content_type"] = request.headers.get("content-type", "")
        captured["body"] = request.content.decode("utf-8", errors="ignore")
        return httpx.Response(200, json={"uuid": "nodeodm-uuid-123"})

    async def _run() -> str:
        requester = OdmRequester(base_url="http://nodeodm.test:3000")
        await requester._client.aclose()
        requester._client = httpx.AsyncClient(
            base_url="http://nodeodm.test:3000",
            transport=httpx.MockTransport(handler),
        )
        try:
            return await requester.init_task_upload(
                name="RiceField",
                options=[{"name": "skip-3dmodel", "value": True}],
            )
        finally:
            await requester.aclose()

    uuid_val = asyncio.run(_run())
    assert uuid_val == "nodeodm-uuid-123"
    assert captured["method"] == "POST"
    assert captured["path"] == "/task/new/init"
    assert "multipart/form-data" in captured["content_type"]
    assert "RiceField" in captured["body"]
    assert json.dumps([{"name": "skip-3dmodel", "value": True}]) in captured["body"]
