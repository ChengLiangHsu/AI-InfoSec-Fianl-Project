from typing import Any, Protocol
from src.entities.upload import UploadImage


class OdmPort(Protocol):
    """NodeODM 外部服務通訊埠（介面契約）：宣告 UseCase 對 NodeODM API 發送請求並取得回應之全部契約。"""

    async def check_alive(self, timeout: float = 2.0) -> bool:
        """非同步檢查 NodeODM 節點是否存活且正常運作。"""
        ...

    async def get_node_info(self, timeout: float = 10.0) -> dict[str, Any]:
        """非同步向 NodeODM /info 查詢節點系統資訊與狀態。"""
        ...

    async def create_task(
        self,
        files: list[UploadImage],
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 600.0,
    ) -> str:
        """非同步上傳航拍影像資料包至 NodeODM /task/new，派送拼圖任務並取得回傳之任務 UUID。"""
        ...

    async def init_task_upload(
        self,
        name: str | None = None,
        options: list[dict[str, Any]] | None = None,
        timeout: float = 30.0,
    ) -> str:
        """向 NodeODM /task/new/init 初始化分批上傳任務並取得任務 UUID。"""
        ...

    async def upload_task_files(
        self,
        task_id: str,
        files: list[UploadImage],
        timeout: float = 300.0,
    ) -> None:
        """向 NodeODM /task/new/upload/{uuid} 上傳單批航拍影像。"""
        ...

    async def commit_task_upload(
        self,
        task_id: str,
        timeout: float = 60.0,
    ) -> str:
        """向 NodeODM /task/new/commit/{uuid} 提交已上傳完成的任務。"""
        ...

    async def get_task_info(
        self, task_id: str, timeout: float = 10.0
    ) -> dict[str, Any]:
        """非同步向 NodeODM /task/{uuid}/info 查詢指定任務之執行進度與狀態。"""
        ...

    async def count_active_tasks(self) -> int:
        """查詢節點上排隊與執行中的任務總數。"""
        ...

    async def download_task_assets(
        self, task_id: str, asset: str = "all.zip", timeout: float = 120.0
    ) -> bytes:
        """非同步自 NodeODM /task/{uuid}/download/{asset} 下載產出之壓縮包或成果資產位元組。"""
        ...

    async def remove_task(self, task_id: str, timeout: float = 10.0) -> bool:
        """非同步向 NodeODM /task/remove 發送請求移除指定任務與暫存。"""
        ...

