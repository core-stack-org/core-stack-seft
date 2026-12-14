"""A whole block (kind "tehsil"): SEFT's summary, or each stress's MWSs and intensities."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_api import HEADERS, SOIL, WATER, FakeSeft, create, poll

from app.config import Settings
from app.main import create_app
from app.services.seft_service import block_patterns

BLOCK = {"kind": "tehsil", "state": "Jharkhand", "district": "Godda", "block": "Basantrai"}
SOIL_12_1 = {"id": "12_1", "intensity": 36.0}  # SOIL in the fake block's MWS 12_1


@pytest.fixture
def fake() -> FakeSeft:
    return FakeSeft()


@pytest.fixture
def client(fake: FakeSeft) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, ask_platform_keys=["test-key"])
    with TestClient(create_app(settings, seft=fake)) as test_client:  # type: ignore[arg-type]
        yield test_client


def post(client: TestClient, body: dict[str, Any]) -> Any:
    return client.post("/v1/sessions", json=body, headers=HEADERS)


def test_analysis_returns_the_block_summary(client: TestClient) -> None:
    created = create(client, entity=BLOCK | {"type": "analysis"})

    assert created["status"] == "ready"
    assert created["analysis"] is None and created["block_patterns"] is None
    block = created["block_analysis"]
    assert block["identity"]["n_mws"] == 16
    assert block["intro_note"] == "Basantrai tehsil has 16 micro-watersheds."  # signal ids removed
    assert block["observed_stresses"][0]["n_mws"] == 8
    assert block["waterbodies"]["rules"]["wb.siltation"]["triggered"] == 13
    assert block["versions"] == {"library": "0.5.5", "knowledge": "0.5.5"}
    assert "questions" not in block


def test_patterns_list_each_stress_mws_with_intensity(client: TestClient) -> None:
    created = create(client, entity=BLOCK | {"type": "patterns"})

    assert created["block_analysis"] is None
    patterns = created["block_patterns"]
    assert patterns["n_mws"] == 3 and "mws" not in patterns
    water = [{"id": "12_1", "intensity": 55.8}, {"id": "12_2", "intensity": 55.8}]
    assert patterns["stresses"] == [
        {"id": WATER["id"], "label": WATER["label"], "n_mws": 2, "mws": water},
        {"id": SOIL["id"], "label": SOIL["label"], "n_mws": 1, "mws": [SOIL_12_1]},
    ]


def test_each_mws_keeps_its_own_intensity() -> None:
    listing = {
        "entities": [
            {"uid": "12_1", "in_tehsil": "home", "observed_stresses": [SOIL]},
            {"uid": "12_2", "in_tehsil": "home", "observed_stresses": [SOIL | {"intensity": 72}]},
        ],
    }

    (soil,) = block_patterns(listing)["stresses"]

    assert soil["mws"] == [SOIL_12_1, {"id": "12_2", "intensity": 72}]


def test_get_returns_the_same_block_result(client: TestClient) -> None:
    created = create(client, entity=BLOCK | {"type": "patterns"})

    view = poll(client, created["session_id"])

    assert view["block_patterns"] == created["block_patterns"]
    assert view["entity"]["type"] == "patterns"


def test_block_needs_a_type(client: TestClient) -> None:
    response = post(client, {"entity": BLOCK})

    assert response.status_code == 422
    assert "type" in response.json()["error"]["message"]


def test_type_is_only_for_blocks(client: TestClient) -> None:
    entity = {"state": "Jharkhand", "district": "Godda", "block": "Basantrai"}
    response = post(client, {"entity": entity | {"mws_id": "12_1", "type": "analysis"}})

    assert response.status_code == 422


def test_block_has_no_llm_opinion(client: TestClient) -> None:
    body = {"entity": BLOCK | {"type": "analysis"}, "options": {"include_llm_opinion": True}}

    assert post(client, body).status_code == 422


def test_block_has_no_follow_ups_or_questions(client: TestClient) -> None:
    session_id = create(client, entity=BLOCK | {"type": "analysis"})["session_id"]
    url = f"/v1/sessions/{session_id}"

    follow = client.post(
        f"{url}/follow-ups",
        json={"answers": [{"question_id": "q", "option_id": "yes"}]},
        headers=HEADERS,
    )
    ask = client.post(f"{url}/diagnose", json={"question": "Why?"}, headers=HEADERS)

    assert (follow.status_code, follow.json()["error"]["code"]) == (422, "not_supported")
    assert (ask.status_code, ask.json()["error"]["code"]) == (422, "not_supported")


def test_block_not_downloaded_prepares_then_is_ready(client: TestClient, fake: FakeSeft) -> None:
    created = create(client, entity=BLOCK | {"type": "analysis", "block": "Elsewhere"})

    assert created["status"] == "preparing" and created["block_analysis"] is None
    view = poll(client, created["session_id"])
    assert view["status"] == "ready" and view["block_analysis"] is not None
    assert fake.fetched == ["Elsewhere"]


def test_block_patterns_skips_untriggered_stresses() -> None:
    listing = {
        "state": "S",
        "district": "D",
        "tehsil": "T",
        "entities": [
            {"uid": 1, "in_tehsil": "home", "observed_stresses": [WATER | {"status": "x"}]},
        ],
    }

    result = block_patterns(listing)

    assert result["stresses"] == [] and result["n_mws"] == 1
