from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings


def test_a_missing_frontend_build_explains_how_to_build_it(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, web_dist_dir=tmp_path / "no-such-dist")
    client = TestClient(create_app(settings=settings))
    response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.text
    assert client.get("/api/health").status_code == 200
