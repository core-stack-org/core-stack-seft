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
from app.schemas.api import ChatAnswer, Entity, OpinionOutput
from app.services.llm_providers import LlmProviders
from app.services.llm_service import Message
from app.services.opinion import NO_DATA_LOADED, NOT_ASSESSED_WATERBODY
from app.services.opinion_service import OPINION_FAILED
from app.services.opinion_service import write as write_opinion
from app.services.place_data import internal_terms
from app.services.seft_service import NOT_DOWNLOADED, entity_data
from app.sessions.store import SessionData


def opinion_output(n: int) -> OpinionOutput:
    return OpinionOutput(independent_assessment=f"Own view {n}", core_stack_review=f"Review {n}")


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
        "prompt": "opinion-5",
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

    assert list(sent) == [
        "core_stack_verdict",
        "data",
        "location",
        "patterns_checked",
    ]  # sorted keys
    assert sent["patterns_checked"] == ["Over-extraction", "Soil erosion"]
    assert sent["location"]["kind"] == "mws"
    pattern = sent["core_stack_verdict"]["patterns"][0]
    assert (pattern["label"], pattern["status"], pattern["confidence"]) == (
        "Over-extraction",
        "triggered",
        0.74,
    )
    assert sent["data"]["mws"]["hydrological_annual"]
    assert "Hindi" in system and "{language}" not in system
    assert "## Field guide for the micro-watershed data" in system
    assert "## hydrological_annual" in system and "the data in `data.mws`" in system


def test_independent_assessment_comes_first_in_the_schema() -> None:
    fields = list(OpinionOutput.model_json_schema()["properties"])

    assert fields == ["independent_assessment", "core_stack_review"]


def test_diagnose_sees_the_opinion(client: TestClient, gemini: FakeLlm) -> None:
    session_id = create(client, include_llm_opinion=True)["session_id"]
    wait_ready(client, session_id)
    client.post(f"/v1/sessions/{session_id}/diagnose", json={"question": "Why?"}, headers=HEADERS)
    system, _ = gemini.answer_calls[0]

    assert "AI opinion (a second view" in system
    assert "Own view 1" in system and "Review 1" in system


# --- Reading the cached CoRE Stack data ---


def write_response(folder: Path, datasets: dict[str, list[dict[str, Any]]]) -> None:
    """SEFT 0.5's cache: one gzipped CoRE Stack answer per block, no per-dataset files."""
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / "_response.json.gz", "wt") as f:
        json.dump({"state": "x", "tehsil_data": datasets}, f)


@pytest.fixture
def raw_root(tmp_path: Path) -> Path:
    """A tiny SEFT cache: two micro-watersheds in one block, two villages."""
    write_response(
        tmp_path / "jharkhand" / "godda" / "basantrai",
        {
            "hydrological_annual": [
                {"metadata": {"uid": "12_1"}, "annual": {"delta_g": [-192.1]}},
                {"metadata": {"uid": "12_2"}, "annual": {"delta_g": [10.0]}},
            ],
            "terrain": [{"uid": "12_1", "terrain_description": "Plain", "x": -9999}],
            "nrega_annual": [{"metadata": {"mws_id": "12_1"}, "annual": {"x": [1]}}],
            "mws_intersect_villages": [{"mws_uid": "12_1", "village_ids": "[101, 102]"}],
            "canopy_height": [{"uid": "12_1", "height": 9}],  # not in the field guide
            "livestock": [
                {"village_id": 101, "village_name": "A", "tehsil_name": "Basantrai", "cattle": 4},
                {"village_id": 999, "village_name": "Far away", "cattle": 9},
            ],
        },
    )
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

    # Only datasets the field guide covers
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


def test_waterbody_data_has_its_record_and_its_home_mws(raw_root: Path) -> None:
    result = {"identity": {"home_mws": "12_2"}}
    record = {"UID": "555", "k_17-18": 88.6, "area_ored": -9999}

    data = entity_data(raw_root, place("waterbody", "555"), result, record)

    assert data["waterbody"] == {"UID": "555", "k_17-18": 88.6, "area_ored": None}
    assert data["home_mws"]["uid"] == "12_2"
    assert data["home_mws"]["data"]["hydrological_annual"]["annual"]["delta_g"] == [10.0]


def test_waterbody_without_its_record_is_marked(raw_root: Path) -> None:
    data = entity_data(raw_root, place("waterbody", "555"), {"identity": {}})

    assert data == {"waterbody": NOT_DOWNLOADED, "home_mws": None}


def test_village_data_marks_mws_in_blocks_not_downloaded(raw_root: Path) -> None:
    result = {
        "mws": [{"uid": "12_1", "tehsil": "Basantrai"}, {"uid": "7_9", "tehsil": "Elsewhere"}]
    }
    data = entity_data(raw_root, place("village", "101"), result)

    assert data["village"]["livestock"]["cattle"] == 4
    assert data["mws"][0]["data"]["terrain"]["terrain_description"] == "Plain"
    assert data["mws"][1] == {"uid": "7_9", "data": NOT_DOWNLOADED}


# --- When no opinion is written, and checking the text ---


class DataSeft:
    """Gives fixed data for the opinion."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.calls = 0

    async def entity_data(self, entity: Any, result: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        return self.data


class ScriptedLlm(FakeLlm):
    """Returns the given opinions in turn."""

    def __init__(self, *texts: str) -> None:
        super().__init__("gemini")
        self.texts = list(texts)

    async def structured(
        self, system: str, messages: list[Message], output: Any, max_tokens: int
    ) -> Any:
        self.opinion_calls.append((system, messages))
        text = self.texts.pop(0)
        return OpinionOutput(
            independent_assessment=text, core_stack_review="CoRE Stack fits the data."
        )


def session_for(kind: str, result: dict[str, Any]) -> SessionData:
    ids = {"mws": {"mws_id": "12_1"}, "waterbody": {"waterbody_id": "376632"}}[kind]
    entity = Entity(kind=kind, state="Odisha", district="Anugul", block="Anugul", **ids)
    return SessionData(user_id="u", entity=entity, language="en", seft_result=result)


SETTINGS = Settings(_env_file=None)
MWS_DATA = {"mws": {"hydrological_annual": {"annual": {"delta_g": [-1.0]}}}, "villages": {}}


def write_now(session: SessionData, seft: DataSeft, llm: FakeLlm) -> tuple[Any, str | None]:
    return asyncio.run(write_opinion(session, seft, llm, SETTINGS))  # type: ignore[arg-type]


def test_unassessed_waterbody_gets_no_llm_call() -> None:
    session = session_for("waterbody", {"pathways": [], "identity": {"type": "reservoir"}})
    seft, llm = DataSeft(MWS_DATA), ScriptedLlm()

    opinion, error = write_now(session, seft, llm)

    assert opinion is None and error == NOT_ASSESSED_WATERBODY
    assert seft.calls == 0 and llm.opinion_calls == []


def test_place_without_data_gets_no_llm_call() -> None:
    session = session_for("mws", {"pathways": [{"label": "Over-extraction"}]})
    llm = ScriptedLlm()

    opinion, error = write_now(session, DataSeft({"mws": NOT_DOWNLOADED, "villages": {}}), llm)

    assert opinion is None and error == NO_DATA_LOADED
    assert llm.opinion_calls == []


def test_internal_terms_are_sent_back_once() -> None:
    session = session_for("mws", {"pathways": [{"label": "Over-extraction"}]})
    llm = ScriptedLlm("data.home_mws is empty, so I cannot judge.", "The water table fell.")

    opinion, error = write_now(session, DataSeft(MWS_DATA), llm)

    assert error is None and opinion.independent_assessment == "The water table fell."
    retry = llm.opinion_calls[1][1][0][1]
    assert "must not see" in retry and "data.home_mws" in retry


def test_internal_terms_twice_means_no_opinion() -> None:
    session = session_for("mws", {"pathways": [{"label": "Over-extraction"}]})
    llm = ScriptedLlm("The JSON is empty.", "s_soge_stage is high.")

    opinion, error = write_now(session, DataSeft(MWS_DATA), llm)

    assert opinion is None and error == OPINION_FAILED


@pytest.mark.parametrize(
    "text",
    [
        "data.mws has no rows",
        "The s_soge_stage signal",
        "groundwater.over_extraction is triggered",
        "The JSON has no values",
        "The pond records were not downloaded",
        "SEFT triggers this pattern",
        "The micro-watershed 12_313813 is stressed",
    ],
)
def test_internal_terms_are_found(text: str) -> None:
    assert internal_terms(text)


@pytest.mark.parametrize(
    "text",
    [
        "Groundwater fell in all 8 years, i.e. 2017 to 2024 (-192 to -387 mm).",
        "Fertiliser input is low; see the micro-watershed downstream (12% of the village).",
        "CoRE Stack's finding fits the data. There is no groundwater data for this area.",
        "*Kharif* drought hit in 2019, e.g. 6 weeks of moderate drought.",
        "I disagree on the bank distance: the branch is about 4 km away.",
        "We agree with CoRE Stack; our reading of my figures is the same.",
    ],
)
def test_plain_text_passes(text: str) -> None:
    assert internal_terms(text) == []
