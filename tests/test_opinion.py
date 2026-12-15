"""The LLM opinion on a session, with fake SEFT and fake LLMs; no network calls."""

import asyncio
import gzip
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_api import ENTITY, HEADERS, FakeSeft

from app.config import Settings
from app.main import create_app
from app.schemas.api import ChatAnswer, OpinionOutput
from app.services.llm_providers import LlmProviders
from app.services.llm_service import Message
from app.services.opinion_service import OPINION_FAILED
from app.services.seft_service import NOT_DOWNLOADED, entity_data


def opinion_output(n: int) -> OpinionOutput:
    return OpinionOutput(independent_assessment=f"Own view {n}", seft_review=f"Review {n}")


class FakeLlm:
    """Returns opinions for OpinionOutput and a fixed answer for ChatAnswer.

    `gate`, when set, holds every opinion call until the test releases it.
    """

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.model = f"{provider}-test-model"
        self.opinion_calls: list[tuple[str, list[Message]]] = []
        self.answer_calls: list[tuple[str, list[Message]]] = []
        self.fail_opinions = False
        self.gate: threading.Event | None = None

    async def structured(
        self, system: str, messages: list[Message], output: Any, max_tokens: int
    ) -> Any:
        if output is ChatAnswer:
            self.answer_calls.append((system, messages))
            return ChatAnswer(answer="An answer.", pattern_ids=[], in_scope=True)
        if self.gate is not None:
            await asyncio.to_thread(self.gate.wait, 5)
        self.opinion_calls.append((system, messages))
        if self.fail_opinions:
            raise ValueError("reply was not valid JSON")
        return opinion_output(len(self.opinion_calls))

    async def close(self) -> None:
        pass


def providers(**llms: FakeLlm) -> LlmProviders:
    registry = LlmProviders(Settings(_env_file=None))
    registry._all = dict(llms)
    return registry


@pytest.fixture
def gemini() -> FakeLlm:
    return FakeLlm("gemini")


@pytest.fixture
def claude() -> FakeLlm:
    return FakeLlm("claude")


def make_client(**llms: FakeLlm) -> TestClient:
    settings = Settings(_env_file=None, ask_platform_keys=["test-key"])
    app = create_app(settings, seft=FakeSeft(), llm=providers(**llms))  # type: ignore[arg-type]
    return TestClient(app)


@pytest.fixture
def client(gemini: FakeLlm, claude: FakeLlm) -> Iterator[TestClient]:
    with make_client(gemini=gemini, claude=claude) as test_client:
        yield test_client


def create(client: TestClient, language: str = "en", **options: Any) -> Any:
    body = {"entity": ENTITY, "language": language, "options": options}
    response = client.post("/v1/sessions", json=body, headers=HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


def wait_ready(client: TestClient, session_id: str) -> Any:
    """GET until the session leaves "preparing" (the opinion is written in the background)."""
    body: Any = None
    for _ in range(200):
        body = client.get(f"/v1/sessions/{session_id}", headers=HEADERS).json()
        if body["status"] != "preparing":
            return body
        time.sleep(0.01)
    raise AssertionError(f"still preparing: {body}")


# --- Creating a session ---


def test_opinion_is_ready_together_with_the_analysis(client: TestClient, gemini: FakeLlm) -> None:
    created = create(client, include_llm_opinion=True)
    session = wait_ready(client, created["session_id"])
    analysis = session["analysis"]

    assert (created["status"], created["analysis"]) == ("preparing", None)
    assert session["status"] == "ready"
    assert analysis["llm_opinion_available"] is True
    assert analysis["llm_opinion_error"] is None
    assert analysis["llm_opinion"] == {
        "independent_assessment": "Own view 1",
        "seft_review": "Review 1",
        "provider": "gemini",
        "model": "gemini-test-model",
        "prompt": "opinion-1",
    }
    assert len(gemini.opinion_calls) == 1


def test_without_the_flag_there_is_no_opinion(client: TestClient, gemini: FakeLlm) -> None:
    created = create(client)
    analysis = created["analysis"]

    assert created["status"] == "ready"
    assert (analysis["llm_opinion"], analysis["llm_opinion_available"]) == (None, False)
    assert analysis["llm_opinion_error"] is None
    assert gemini.opinion_calls == []


def test_failed_opinion_still_gives_a_ready_session(client: TestClient, gemini: FakeLlm) -> None:
    gemini.fail_opinions = True
    session = wait_ready(client, create(client, include_llm_opinion=True)["session_id"])
    analysis = session["analysis"]

    assert session["status"] == "ready"
    assert analysis["patterns"]  # SEFT's result is still there
    assert (analysis["llm_opinion"], analysis["llm_opinion_available"]) == (None, False)
    assert analysis["llm_opinion_error"] == OPINION_FAILED
    assert len(gemini.opinion_calls) == 2  # one retry


def test_provider_comes_from_the_options(
    client: TestClient, gemini: FakeLlm, claude: FakeLlm
) -> None:
    created = create(client, include_llm_opinion=True, provider="claude")
    session = wait_ready(client, created["session_id"])

    assert session["analysis"]["llm_opinion"]["provider"] == "claude"
    assert (len(gemini.opinion_calls), len(claude.opinion_calls)) == (0, 1)


def test_unconfigured_provider_is_refused_at_create() -> None:
    with make_client(gemini=FakeLlm("gemini")) as client:
        body = {"entity": ENTITY, "options": {"include_llm_opinion": True, "provider": "claude"}}
        response = client.post("/v1/sessions", json=body, headers=HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "provider_unavailable"


def test_session_is_blocked_while_the_opinion_is_written(
    client: TestClient, gemini: FakeLlm
) -> None:
    gemini.gate = threading.Event()
    session_id = create(client, include_llm_opinion=True)["session_id"]
    url = f"/v1/sessions/{session_id}"
    answer = {"answers": [{"question_id": "gw_well_depth", "option_id": "yes"}]}

    polled = client.get(url, headers=HEADERS).json()
    follow_up = client.post(f"{url}/follow-ups", json=answer, headers=HEADERS)
    question = client.post(f"{url}/diagnose", json={"question": "Why?"}, headers=HEADERS)
    gemini.gate.set()

    assert (polled["status"], polled["analysis"]) == ("preparing", None)
    assert follow_up.json()["error"]["code"] == "district_preparing"
    assert question.json()["error"]["code"] == "district_preparing"
    assert wait_ready(client, session_id)["status"] == "ready"


# --- Follow-ups ---


def test_follow_up_writes_a_new_opinion(client: TestClient, gemini: FakeLlm) -> None:
    session_id = create(client, include_llm_opinion=True)["session_id"]
    wait_ready(client, session_id)
    answer = {"answers": [{"question_id": "gw_well_depth", "option_id": "yes"}]}

    result = client.post(
        f"/v1/sessions/{session_id}/follow-ups", json=answer, headers=HEADERS
    ).json()
    _, messages = gemini.opinion_calls[1]

    assert result["analysis"]["llm_opinion"]["independent_assessment"] == "Own view 2"
    assert result["analysis"]["llm_opinion_available"] is True
    assert '"field_answers":[{"answer":"Yes"' in messages[0][1]  # the new answer is sent


def test_follow_up_without_the_flag_calls_no_llm(client: TestClient, gemini: FakeLlm) -> None:
    session_id = create(client)["session_id"]
    answer = {"answers": [{"question_id": "gw_well_depth", "option_id": "yes"}]}

    result = client.post(
        f"/v1/sessions/{session_id}/follow-ups", json=answer, headers=HEADERS
    ).json()

    assert result["analysis"]["llm_opinion"] is None
    assert gemini.opinion_calls == []


# --- What the LLM is sent ---


def test_opinion_input_has_four_parts_and_the_language(client: TestClient, gemini: FakeLlm) -> None:
    wait_ready(client, create(client, language="hi", include_llm_opinion=True)["session_id"])
    system, messages = gemini.opinion_calls[0]
    sent = json.loads(messages[0][1])

    assert list(sent) == ["data", "location", "patterns_checked", "seft_verdict"]  # sorted keys
    assert sent["patterns_checked"] == ["Over-extraction", "Soil erosion"]
    assert sent["location"]["kind"] == "mws"
    pattern = sent["seft_verdict"]["patterns"][0]
    assert (pattern["label"], pattern["status"], pattern["confidence"]) == (
        "Over-extraction",
        "triggered",
        0.74,
    )
    assert sent["data"]["mws"]["hydrological_annual"]
    assert "Hindi" in system and "{language}" not in system
    assert "## Field guide for the micro-watershed data" in system
    assert "## hydrological_annual" in system and "data.home_mws.data" in system


def test_independent_assessment_comes_first_in_the_schema() -> None:
    fields = list(OpinionOutput.model_json_schema()["properties"])

    assert fields == ["independent_assessment", "seft_review"]


def test_diagnose_sees_the_opinion(client: TestClient, gemini: FakeLlm) -> None:
    session_id = create(client, include_llm_opinion=True)["session_id"]
    wait_ready(client, session_id)
    client.post(f"/v1/sessions/{session_id}/diagnose", json={"question": "Why?"}, headers=HEADERS)
    system, _ = gemini.answer_calls[0]

    assert "LLM opinion (a second view" in system
    assert "Own view 1" in system and "Review 1" in system


# --- Reading the cached CoRE Stack data ---


@pytest.fixture
def raw_root(tmp_path: Path) -> Path:
    """A tiny SEFT cache: two micro-watersheds in one block, two villages, one waterbody.
    Laid out as SEFT 0.5 keeps it: the block's whole API response in _response.json.gz."""
    block = tmp_path / "jharkhand" / "godda" / "basantrai"
    block.mkdir(parents=True)
    tehsil_data = {
        "hydrological_annual": [
            {"metadata": {"uid": "12_1"}, "annual": {"delta_g": [-192.1]}},
            {"metadata": {"uid": "12_2"}, "annual": {"delta_g": [10.0]}},
        ],
        "terrain": [{"uid": "12_1", "terrain_description": "Plain", "x": -9999}],
        "nrega_annual": [{"metadata": {"mws_id": "12_1"}, "annual": {"x": [1]}}],
        "mws_intersect_villages": [
            {"mws_uid": "12_1", "village_details": {"keys": ["101", "102"], "values": []}}
        ],
        "livestock": [
            {"village_id": 101, "village_name": "A", "tehsil_name": "Basantrai", "cattle": 4},
            {"village_id": 999, "village_name": "Far away", "cattle": 9},
        ],
    }
    with gzip.open(block / "_response.json.gz", "wt") as f:
        json.dump({"tehsil": "Basantrai", "tehsil_data": tehsil_data}, f)
    layers = {
        "waterbodies": [{"UID": "555", "total_area": 1.0}],
        "zoi": [{"UID": "555", "k_mean": 49.0}],
    }
    with gzip.open(block / "swb_layers.json.gz", "wt") as f:
        json.dump(layers, f)
    return tmp_path


def place(kind: str, uid: str) -> dict[str, str]:
    return {
        "kind": kind,
        "state": "Jharkhand",
        "district": "Godda",
        "block": "Basantrai",
        "uid": uid,
    }


def test_mws_data_has_its_rows_and_its_villages(raw_root: Path) -> None:
    data = entity_data(raw_root, place("mws", "12_1"), {})

    assert set(data["mws"]) == {
        "hydrological_annual",
        "terrain",
        "nrega_annual",
        "mws_intersect_villages",
    }
    assert data["mws"]["hydrological_annual"]["annual"]["delta_g"] == [-192.1]
    assert data["mws"]["terrain"]["x"] is None  # -9999 means no data
    assert data["villages"] == {
        "101": {"livestock": {"village_id": 101, "village_name": "A", "cattle": 4}}
    }


def test_waterbody_data_has_its_layers_and_its_home_mws(raw_root: Path) -> None:
    result = {"identity": {"home_mws": "12_2"}}
    data = entity_data(raw_root, place("waterbody", "555"), result)

    assert data["waterbody"]["waterbody"]["total_area"] == 1.0
    assert data["waterbody"]["zone_of_influence"]["k_mean"] == 49.0
    assert data["home_mws"]["uid"] == "12_2"
    assert data["home_mws"]["data"]["hydrological_annual"]["annual"]["delta_g"] == [10.0]


def test_village_data_marks_mws_in_blocks_not_downloaded(raw_root: Path) -> None:
    result = {
        "mws": [{"uid": "12_1", "tehsil": "Basantrai"}, {"uid": "7_9", "tehsil": "Elsewhere"}]
    }
    data = entity_data(raw_root, place("village", "101"), result)

    assert data["village"]["livestock"]["cattle"] == 4
    assert data["mws"][0]["data"]["terrain"]["terrain_description"] == "Plain"
    assert data["mws"][1] == {"uid": "7_9", "data": NOT_DOWNLOADED}
