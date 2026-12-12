"""Run the sample inspection in a disposable local workspace."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "experiments"
TASK_ID = "patrol-sample"


def configure_demo(directory: Path, port: int) -> None:
    # Set paths before application imports bind configuration or create the engine.
    os.environ.update(
        DATABASE_PATH=str(directory / "demo.sqlite"),
        ODM_DIR=str(directory),
        PUBLIC_ORIGIN=f"http://127.0.0.1:{port}",
        NODEODM_URL="http://127.0.0.1:1",
        LOGFIRE_SEND_TO_LOGFIRE="false",
    )
    shutil.copyfile(SAMPLE / "patrol-field.png", directory / f"{TASK_ID}.png")


def scenario_for(plots: list[dict], vari_only: bool) -> dict:
    colors = ["#64748b", "#16a34a", "#f59e0b", "#3b82f6"]
    categories = [
        {
            "id": str(i), "name": p["treatment"] or "CK", "color": color,
            "is_control": p["is_control"], "treatment": p["treatment"], "dose": p["dose"],
            "values": {"treatment": p["treatment"], "dose": p["dose"]},
        }
        for i, (p, color) in enumerate(zip(plots[:4], colors, strict=True))
    ]
    return {
        "version": 2, "type": "custom", "title": "RGB 示範網格", "categories": categories,
        "group_fields": [
            {"key": "treatment", "label": "處理組", "type": "text"},
            {"key": "dose", "label": "示範劑量", "type": "text"},
        ],
        "recommended_formulas": ["VARI"] if vari_only else ["VARI", "EXG", "NDYI", "MPRI", "GLI"],
    }


async def load_sample(vari_only: bool) -> None:
    from sqlmodel import Session
    from src.database import engine, init_db
    from src.entities.task import Plot, Task
    from src.repositories.task_repo import TaskRepository

    init_db()
    plots = json.loads((SAMPLE / "patrol-plots.json").read_text(encoding="utf-8"))
    task = Task(
        id=TASK_ID, name="AgriVision 示範田", images=65, progress=100,
        plots=[Plot(**row) for row in plots], scenario=scenario_for(plots, vari_only),
    )
    with Session(engine) as session:
        await TaskRepository(session).add_task(task)


def serve(vari_only: bool, port: int) -> None:
    from src.database import engine

    try:
        asyncio.run(load_sample(vari_only))
        uvicorn.run("src.main:app", host="127.0.0.1", port=port)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vari-only", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not (ROOT / "frontend/dist/index.html").exists():
        parser.error("Build the UI first with npm --prefix frontend run build")
    with TemporaryDirectory(prefix="agrivision-") as directory:
        configure_demo(Path(directory), args.port)
        serve(args.vari_only, args.port)


if __name__ == "__main__":
    main()
