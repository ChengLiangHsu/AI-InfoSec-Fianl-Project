from __future__ import annotations

import json
from typing import Any, BinaryIO
from urllib.parse import urlparse

import httpx

from src.usecases.ports.odm import OdmPort
from src.entities.upload import UploadImage


def _validate_task_id(task_id: str) -> None:
    """校驗任務 UUID 格式是否非空且合法。"""
    if not task_id or not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("任務 ID 不得為空")


def _validate_files_payload(files: list[UploadImage]) -> None:
    """校驗上傳相片資料包是否符合非空規範。"""
    if not files or not isinstance(files, list):
        raise ValueError("上傳相片檔案清單不得為空")
    for item in files:
        if not item.filename.strip():
            raise ValueError("相片檔名不得為空")
        if item.size <= 0:
            raise ValueError(f"相片檔案內容不得為空: {item.filename}")


def _build_multipart_payload(
    files: list[UploadImage],
) -> list[tuple[str, tuple[str, BinaryIO, str]]]:
    """將原始檔案 tuple 列表轉換為 httpx multipart 檔案上傳格式。"""
    return [
        ("images", (file.filename, file.stream, file.content_type))
        for file in files
    ]


def _build_data_payload(
    name: str | None,
    options: list[dict[str, Any]] | None,
) -> dict[str, str]:
    """建立建立任務時的額外表單設定參數。"""
    data: dict[str, str] = {}
    if name is not None and name.strip():
        data["name"] = name.strip()
    if options is not None:
        data["options"] = json.dumps(options, ensure_ascii=False)
    return data


def _parse_task_uuid(data: dict[str, Any]) -> str:
    """自 NodeODM 回應 JSON 中提煉任務 UUID 字串。"""
    uuid_val = data.get("uuid")
    if not uuid_val or not isinstance(uuid_val, str):
        raise RuntimeError(f"NodeODM 回應缺少有效之任務 UUID: {data}")
    return uuid_val


def _is_loopback_url(url: str) -> bool:
    hostname = (urlparse(url).hostname or "").lower()
    return hostname in {"localhost", "127.0.0.1", "::1"}


class OdmRequester(OdmPort):
    """NodeODM HTTP 請求適配器：實作 OdmPort 介面契約，負責與 NodeODM 進行非同步 HTTP 通訊。"""

    def __init__(self, base_url: str = "http://localhost:3002") -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            trust_env=not _is_loopback_url(self.base_url),
        )

    async def aclose(self) -> None:
        """釋放 HTTP 連線池。"""
        await self._client.aclose()

    async def check_alive(self, timeout: float = 2.0) -> bool:
        """非同步檢查 NodeODM 節點是否存活且正常運作。"""
        try:
            resp = await self._client.get(f"{self.base_url}/info", timeout=timeout)
            return resp.status_code == 200
        except Exception:
            return False

    async def get_node_info(self, timeout: float = 10.0) -> dict[str, Any]:
        """非同步向 NodeODM /info 查詢節點系統資訊與狀態。"""
        resp = await self._client.get(f"{self.base_url}/info", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    async def create_task(
        self,
        files: list[UploadImage],
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 600.0,
    ) -> str:
        """非同步上傳航拍影像資料包至 NodeODM /task/new，派送拼圖任務並取得回傳之任務 UUID。"""
        _validate_files_payload(files)
        multipart_files = _build_multipart_payload(files)
        data_payload = _build_data_payload(name, options)

        resp = await self._client.post(
            f"{self.base_url}/task/new",
            files=multipart_files,
            data=data_payload,
            timeout=timeout,
        )
        resp.raise_for_status()
        return _parse_task_uuid(resp.json())

    async def init_task_upload(
        self,
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 30.0,
    ) -> str:
        """向 NodeODM /task/new/init 初始化分批上傳任務（multipart/form-data）。"""
        data_payload = _build_data_payload(name, options)
        # NodeODM 使用 multer().none()，僅解析 multipart/form-data 欄位。
        multipart_fields = [
            (key, (None, value)) for key, value in data_payload.items()
        ] or [("_init", (None, "1"))]
        resp = await self._client.post(
            f"{self.base_url}/task/new/init",
            files=multipart_fields,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"NodeODM 初始化上傳任務失敗: {data['error']}")
        return _parse_task_uuid(data)

    async def upload_task_files(
        self,
        task_id: str,
        files: list[UploadImage],
        timeout: float = 300.0,
    ) -> None:
        """向 NodeODM /task/new/upload/{uuid} 上傳單批航拍影像。"""
        _validate_task_id(task_id)
        _validate_files_payload(files)
        multipart_files = _build_multipart_payload(files)
        resp = await self._client.post(
            f"{self.base_url}/task/new/upload/{task_id}",
            files=multipart_files,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error") or not data.get("success"):
            raise RuntimeError(f"NodeODM 上傳照片批次失敗: {data}")

    async def commit_task_upload(
        self,
        task_id: str,
        timeout: float = 60.0,
    ) -> str:
        """向 NodeODM /task/new/commit/{uuid} 提交已上傳完成的任務。"""
        _validate_task_id(task_id)
        resp = await self._client.post(
            f"{self.base_url}/task/new/commit/{task_id}",
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"NodeODM 提交任務失敗: {data['error']}")
        return _parse_task_uuid(data)

    async def count_active_tasks(self) -> int:
        """由 NodeODM 狀態統計全站待處理任務，避免瀏覽器關閉後佔額不釋放。"""
        response = await self._client.get("/task/list", timeout=10.0)
        response.raise_for_status()
        count = 0
        for item in response.json():
            try:
                info = await self.get_task_info(item["uuid"])
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    continue
                raise
            if info.get("status", {}).get("code") in (10, 20):
                count += 1
        return count

    async def get_task_info(
        self, task_id: str, timeout: float = 10.0
    ) -> dict[str, Any]:
        """非同步向 NodeODM /task/{uuid}/info 查詢指定任務之執行進度與狀態。"""
        _validate_task_id(task_id)
        resp = await self._client.get(
            f"{self.base_url}/task/{task_id}/info", timeout=timeout
        )
        resp.raise_for_status()
        return resp.json()

    async def download_task_assets(
        self, task_id: str, asset: str = "all.zip", timeout: float = 120.0
    ) -> bytes:
        """非同步自 NodeODM /task/{uuid}/download/{asset} 下載產出之壓縮包或成果資產位元組。"""
        _validate_task_id(task_id)
        resp = await self._client.get(
            f"{self.base_url}/task/{task_id}/download/{asset}", timeout=timeout
        )
        resp.raise_for_status()
        return resp.content

    async def remove_task(self, task_id: str, timeout: float = 10.0) -> bool:
        """非同步向 NodeODM /task/remove 發送請求移除指定任務與暫存。"""
        _validate_task_id(task_id)
        resp = await self._client.post(
            f"{self.base_url}/task/remove", json={"uuid": task_id}, timeout=timeout
        )
        resp.raise_for_status()
        return True
