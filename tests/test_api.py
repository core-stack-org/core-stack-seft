"""The whole API loop, with a fake SEFT so no data or network is needed."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.seft_service import NotDownloaded

HEADERS = {"X-API-Key": "test-key", "X-User-Id": "user-1"}
ENTITY = {"state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813"}
PATTERN = "groundwater.over_extraction"


def seft_result(confidence: float) -> dict[str, Any]:
    return {
        "library_version": "0.1.2",
        "knowledge_version": "0.1.8",
        "pathways": [
            {
                "id": PATTERN,
                "label": "Over-extraction",
                "status": "triggered",
                "intensity": 52.4,
                "severity": "moderate",
                "posterior": confidence,
                "band": "likely",
                "public_note": "Groundwater is under stress.",
            }
        ],
        "questions": [
            {
                "id": "gw_well_depth",
                "kind": "stress",
                "text": "Have wells got deeper?",
                "options": [{"id": "stable", "label": "No"}],
                "affects_stresses": [PATTERN],
                "applies": True,
                "must_ask": {"band": "must"},
            }
        ],
        "interventions": [],
        "schemes": [],
        "context": {"labels": {"terrain": "Plain", "cropping": None}},
    }


class FakeSeft:
    async def analyse(self, entity: Any, answers: dict[str, str]) -> dict[str, Any]:
        if entity.block == "Elsewhere":
            raise NotDownloaded("not cached")
        return seft_result(0.5 if answers else 0.74)


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(_env_file=None, ask_platform_keys=["test-key"])
    with TestClient(create_app(settings, seft=FakeSeft())) as test_client:  # type: ignore[arg-type]
        yield test_client


def new_session(client: TestClient, **entity: str) -> str:
    body = {"entity": ENTITY | entity}
    response = client.post("/v1/sessions", json=body, headers=HEADERS)
    assert response.status_code == 201
    return str(response.json()["session_id"])


def test_health_needs_no_headers(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_headers_are_required(client: TestClient) -> None:
    no_key = client.post("/v1/sessions", json={"entity": ENTITY})
    no_user = client.post(
        "/v1/sessions", json={"entity": ENTITY}, headers={"X-API-Key": "test-key"}
    )

    assert (no_key.status_code, no_key.json()["error"]["code"]) == (401, "invalid_api_key")
    assert (no_user.status_code, no_user.json()["error"]["code"]) == (400, "missing_user_id")


def test_bad_body_uses_the_error_envelope(client: TestClient) -> None:
    response = client.post("/v1/sessions", json={}, headers=HEADERS)

    assert response.json()["error"]["code"] == "validation_error"


def test_another_user_cannot_see_the_session(client: TestClient) -> None:
    url = f"/v1/sessions/{new_session(client)}"

    response = client.get(url, headers=HEADERS | {"X-User-Id": "user-2"})

    assert response.status_code == 404


def test_diagnose_then_follow_up(client: TestClient) -> None:
    url = f"/v1/sessions/{new_session(client)}"
    answer = {"question_id": "gw_well_depth", "option_id": "stable"}

    early = client.post(f"{url}/follow-ups", json=answer, headers=HEADERS)
    diagnosis = client.post(f"{url}/diagnose", headers=HEADERS).json()
    result = client.post(f"{url}/follow-ups", json=answer, headers=HEADERS).json()
    session = client.get(url, headers=HEADERS).json()

    assert early.json()["error"]["code"] == "diagnosis_required"
    assert diagnosis["patterns"][0]["question_ids"] == ["gw_well_depth"]
    assert diagnosis["context"] == {"terrain": "Plain"}
    assert result["changed"][0]["confidence_before"] == 0.74
    assert result["changed"][0]["confidence_after"] == 0.5
    assert session["diagnosis"]["questions"][0]["answered_option_id"] == "stable"


def test_unknown_option_is_rejected(client: TestClient) -> None:
    url = f"/v1/sessions/{new_session(client)}"
    client.post(f"{url}/diagnose", headers=HEADERS)
    answer = {"question_id": "gw_well_depth", "option_id": "typo"}

    response = client.post(f"{url}/follow-ups", json=answer, headers=HEADERS)

    assert response.json()["error"]["code"] == "invalid_answer"


def test_missing_data_means_preparing(client: TestClient) -> None:
    url = f"/v1/sessions/{new_session(client, block='Elsewhere')}"

    response = client.post(f"{url}/diagnose", headers=HEADERS)

    assert response.json()["error"]["code"] == "district_preparing"