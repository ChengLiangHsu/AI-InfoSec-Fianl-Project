from pathlib import Path
from unittest.mock import AsyncMock

import cv2 as cv
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from src.controllers.dependencies import get_task_usecase
from src.controllers.task import router
from src.entities.task import Task
from src.presenter.error_handlers import register_error_handlers
from src.usecases.task import TaskUseCase
from src.utility.plant_detection import detect_plants


def orchard(path, radius=12):
    image = Image.new("RGBA", (350, 260), (180, 145, 100, 255))
    draw = ImageDraw.Draw(image)
    for x in range(50, 340, 60):
        for y in range(50, 240, 60):
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(45, 168, 40, 255))
    draw.rectangle((0, 0, 21, 21), fill=(0, 255, 0, 0))
    draw.point((10, 180), fill=(0, 255, 0, 255))
    image.save(path)


@pytest.mark.parametrize("radius", [8, 16, 32])
def test_finds_separate_and_touching_crowns_without_duplicates(tmp_path, radius):
    path = tmp_path / "orchard.png"
    orchard(path, radius)
    result = detect_plants(path, [])
    assert len(result["candidates"]) == 20
    assert all(p["confidence"] == "high" for p in result["candidates"])
    assert result["template"][0] == pytest.approx(51, abs=5)
    boxes = [
        [(x + dx, y + dy) for dx, dy in [(-.03, -.03), (.03, -.03), (.03, .03), (-.03, .03)]]
        for x, y in (p["center"] for p in result["candidates"])
    ]
    assert detect_plants(path, boxes)["candidates"] == []


@pytest.mark.parametrize("color", [(155, 105, 65, 255), (25, 185, 60, 0), (35, 155, 55, 255)])
def test_does_not_invent_plants_on_uniform_field(tmp_path, color):
    path = tmp_path / "empty.png"
    Image.new("RGBA", (160, 100), color).save(path)
    assert detect_plants(path, [])["candidates"] == []


def test_api_respects_unsaved_rotated_geometry_and_never_persists(tmp_path, monkeypatch):
    monkeypatch.setattr("src.usecases.task.ODM_DIR", tmp_path)
    orchard(tmp_path / "field.png")
    repo = AsyncMock()
    repo.get_task.return_value = Task(id="field", name="field", images=1, progress=100)
    app = FastAPI()
    app.include_router(router)
    register_error_handlers(app)
    app.dependency_overrides[get_task_usecase] = lambda: TaskUseCase(repo, AsyncMock())
    box = cv.boxPoints(((50, 50), (42, 25), -13)) / [350, 260]
    url = "/detect-plots/field"
    with TestClient(app) as client:
        response = client.post(url, json={"existing": [box.tolist()]})
        assert response.status_code == 200
        result = response.json()["data"]
        assert result["template"] == pytest.approx([42, 25, -13], abs=.001)
        assert len(result["candidates"]) == 19
        for p in result["candidates"]:
            x, y = p["center"]
            assert x > .2 or y > .3
        assert client.post(url, json={"existing": [[]]}).status_code == 422
        assert client.post(url, json={"existing": [[[0, 0], [2, 0], [1, 1]]]}).status_code == 422
        repo.get_task.side_effect = KeyError("missing")
        assert client.post("/detect-plots/missing", json={}).status_code == 404
    repo.update_plots.assert_not_called()


def test_sample_central_rows():
    """Visual center estimates on the sample, not a field survey or whole-image benchmark."""
    path = Path(__file__).parents[1] / "docs/experiments/patrol-field.png"
    if not path.exists():
        pytest.skip("Local sample orthophoto not available")
    expected = [
        (500, 637), (496, 695), (490, 760), (490, 812), (488, 870), (490, 926),
        (491, 985), (480, 1038), (477, 1100),
        (554, 633), (553, 682), (555, 752), (557, 800), (560, 860), (559, 915),
        (554, 965), (556, 1027), (561, 1080),
        (610, 636), (614, 694), (609, 755), (606, 810), (618, 865), (618, 926),
        (615, 987), (614, 1040), (622, 1097),
        (681, 616), (685, 661), (693, 731), (698, 785), (704, 846), (697, 904),
        (694, 962), (695, 1017), (690, 1077),
        (740, 638), (749, 695), (754, 753), (751, 799), (760, 861), (761, 928),
        (766, 986), (763, 1041), (758, 1098),
        (805, 609), (819, 655), (828, 715), (833, 772), (839, 824), (841, 889),
        (847, 945), (841, 1008), (840, 1062),
    ]
    result = detect_plants(path, [])
    pixels = np.array([p["center"] for p in result["candidates"] if p["confidence"] == "high"])
    pixels *= result["image_size"]
    found = [(x, y) for x, y in pixels if 470 <= x <= 860 and 600 <= y <= 1110]
    costs = cdist(found, expected)
    # Maximize the number of one-to-one matches within the tolerance.
    matches = costs <= 18
    matched = matches[linear_sum_assignment(~matches)].sum()
    assert matched / len(found) >= .90
    assert matched / len(expected) >= .90
