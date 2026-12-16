"""GET /v1/patterns, from the knowledge files of the installed SEFT; no network calls."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from core_seft import Session
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

KEY = {"X-API-Key": "test-key"}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        ask_platform_keys=["test-key"],
        core_seft_data=tmp_path_factory.mktemp("seft"),
        seft_pool_workers=1,
    )
    with TestClient(create_app(settings)) as test_client:  # the real SeftService
        yield test_client


@pytest.fixture(scope="module")
def catalogue(client: TestClient) -> Any:
    response = client.get("/v1/patterns", headers=KEY)  # no X-User-Id: it is not about a user
    assert response.status_code == 200, response.text
    return response.json()


def stresses(catalogue: Any) -> list[Any]:
    return [s for system in catalogue["production_systems"] for s in system["observed_stresses"]]


def test_every_pattern_is_placed_under_a_stress(catalogue: Any) -> None:
    placed = {
        p["id"] for s in stresses(catalogue) for way in s["pathways"] for p in way["patterns"]
    }

    assert len(placed) == catalogue["n_patterns"] > 0
    assert set(catalogue) == {"seft", "n_patterns", "production_systems"}


def test_ids_match_the_ones_in_other_responses(catalogue: Any) -> None:
    by_id = {s["id"]: s for s in stresses(catalogue)}
    water = by_id["agriculture.water_security"]
    groups = {way["group"]: way for way in water["pathways"]}
    over = next(
        p for p in groups["groundwater"]["patterns"] if p["id"] == "groundwater.over_extraction"
    )

    assert water["label"] == "Water security issues"
    assert over["type"] == "stress" and over["severe_at"] == 70
    assert {"id": "s_soge_stage", "label": "Block stage of groundwater extraction"} in over[
        "signals"
    ]["stress"]


def test_notes_do_not_cite_signal_ids(catalogue: Any) -> None:
    notes = [
        text
        for s in stresses(catalogue)
        for item in [s, *(p for way in s["pathways"] for p in way["patterns"])]
        for text in (item.get("public_note"), item.get("interpretation"))
        if text
    ]

    assert notes
    assert not [n for n in notes if "(s_" in n or "(ctx_" in n or "(sys_" in n]


def test_versions_are_sefts(catalogue: Any, tmp_path: Path) -> None:
    seft = Session(data_dir=str(tmp_path), log=None)

    assert catalogue["seft"] == {
        "library": seft.library_version,
        "knowledge": seft.knowledge_version,
    }


def test_api_key_is_required(client: TestClient) -> None:
    assert client.get("/v1/patterns").status_code == 401
