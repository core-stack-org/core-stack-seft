"""The whole API loop, with a fake SEFT so no data or network is needed."""

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.errors import AppError
from app.config import Settings
from app.main import create_app
from app.services.seft_service import NotDownloaded

HEADERS = {"X-API-Key": "test-key", "X-User-Id": "user-1", "Authorization": "Bearer 165"}
ENTITY = {"state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813"}
WATERBODY = ENTITY | {"kind": "waterbody", "mws_id": None, "waterbody_id": "4328051"}
VILLAGE = {
    "kind": "village",
    "state": "Odisha",
    "district": "Anugul",
    "block": "Anugul",
    "village_id": "404344",
}
PATTERN = "groundwater.over_extraction"


def question(question_id: str, band: str, applies: bool = True) -> dict[str, Any]:
    return {
        "id": question_id,
        "kind": "stress",
        "text": f"{question_id}?",
        "options": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
        "affects_stresses": [PATTERN],
        "applies": applies,
        "must_ask": {"band": band},
    }


def seft_result(confidence: float) -> dict[str, Any]:
    return {
        "kind": "mws",
        "library_version": "0.4.4",
        "knowledge_version": "0.4.0",
        "intro_note": "A micro-watershed of 1,324 ha.",
        "identity": {"area_ha": 1324.47, "area_km2": 13.2, "n_villages": 4},
        "observed_stresses": [
            {
                "id": "agriculture.water_security",
                "label": "Water security issues",
                "posterior": confidence,
                "band": "likely",
                "positive": [PATTERN],
            }
        ],
        "pathways": [
            {
                "id": PATTERN,
                "label": "Over-extraction",
                "status": "triggered",
                "intensity": 52.4,
                "severity": "moderate",
                "posterior": confidence,
                "band": "likely",
                "public_note": "Pumped faster than recharged (s_soge_stage, s_wl_fall) here.",
            },
            {
                "id": "soil.erosion",
                "label": "Soil erosion",
                "status": "not triggered",
                "intensity": 0.0,
                "severity": None,
                "posterior": 0.22,
                "band": "unlikely",
                "public_note": None,
            },
        ],
        "questions": [
            question("gw_well_depth", "must"),
            question("gw_salinity", "useful"),
            question("gw_hidden", "skip", applies=False),
        ],
        "commons_connect": [
            {
                "form": "landscape",
                "form_title": "Landscape description",
                "section": "landscape",
                "id": "ls_q",
                "label": "Landscape question?",
                "type": "select_one",
                "options": [],
                "must_ask": {"band": "must"},
            }
        ],
        "interventions": [],
        "schemes": [],
        "context": {"labels": {"terrain": "Plain", "cropping": None}},
    }


def waterbody_result(answers: dict[str, str]) -> dict[str, Any]:
    result = seft_result(0.74)
    pond = answers.get("wbt_inflow") != "yes"  # "yes": a stream feeds it
    result |= {
        "kind": "waterbody",
        "identity": {
            "type": "village_pond" if pond else "headwater_tank",
            "type_label": "Village pond" if pond else "Headwater tank",
            "status": "regular",
            "area_ha": 1.03,
            "home_mws": "12_317253",
            "villages": ["Khasdighi"],
            "lat": 24.9,
            "lon": 87.17,
        },
        "roles": {"role_irrigation": 0.13},
        "questions": [question("wbt_inflow", "must") | {"kind": "type", "affects_stresses": []}],
    }
    del result["observed_stresses"]
    return result


def village_result() -> dict[str, Any]:
    return {
        "kind": "village",
        "library_version": "0.4.6",
        "knowledge_version": "0.4.6",
        "intro_note": "Madhiamunda spans 3 micro-watersheds.",
        "identity": {"name": "Madhiamunda", "village_id": 404344, "area_ha": 228.1},
        "villages": [
            {
                "population": 13,
                "st_population": 0,
                "sc_population": 13,
                "literacy_rate": 76.92,
                "livestock": {"cattle_total": 4},
                "facilities": {"pds_distance_in_km": 36.2},
                "antyodaya": {"water_sanitation_cat_cluster": "LOW"},
                "development": {
                    "groups": [
                        {
                            "label": "Health, water and sanitation",
                            "themes": [
                                {"id": "water_sanitation", "label": "Water", "rating": "low"}
                            ],
                        }
                    ],
                    "gaps": ["Water and sanitation"],
                    "n_themes": 21,
                    "households": [{"label": "Households", "value": 5.0, "share": None}],
                    "access": [{"label": "Ration shop", "km": 36.2, "far": True, "limit_km": 3}],
                    "far": ["ration shop (36 km)"],
                },
            }
        ],
        "mws": [
            {
                "uid": "7_12268",
                "tehsil": "Anugul",
                "share": 0.73,
                "area_ha": 166.6,
                "largest": True,
                "intro_note": "A micro-watershed of 1,662 ha.",
                "dominant_system": "tree_crops",
                "observed_stresses": [
                    {
                        "id": "agriculture.water_security",
                        "label": "Water security",
                        "intensity": 100.0,
                    }
                ],
            },
            {
                "uid": "7_99999",
                "share": 0.1,
                "area_ha": 20.0,
                "largest": False,
                "error": "not cached",
            },
        ],
        "questions": [],
        "interventions": [],
        "schemes": [],
    }


def block_result() -> dict[str, Any]:
    return {
        "kind": "tehsil",
        "library_version": "0.5.5",
        "knowledge_version": "0.5.5",
        "state": "Jharkhand",
        "district": "Godda",
        "tehsil": "Basantrai",
        "intro_note": "Basantrai tehsil has 16 micro-watersheds (s_soge_stage).",
        "identity": {
            "state": "Jharkhand",
            "district": "Godda",
            "tehsil": "Basantrai",
            "n_mws": 16,
            "n_villages": 85,
            "area_ha": 18427.4,
        },
        "mix": {"shares": {"rainfed_rice_subhumid": 0.62}, "dominant": "rainfed_rice_subhumid"},
        "context": {"aquifer": {"alluvium": 1.0}},
        "observed_stresses": [
            {
                "id": "agriculture",
                "label": "Agriculture",
                "stresses": [
                    {
                        "id": "agriculture.water_security",
                        "label": "Water security issues",
                        "type": "stress",
                        "n_mws": 8,
                        "share": 0.5,
                        "mean_intensity": 61.7,
                        "public_note": "Water for crops is under pressure.",
                        "pathways": [
                            {
                                "group": "groundwater",
                                "group_label": "Groundwater",
                                "patterns": [
                                    {
                                        "id": "groundwater.over_extraction",
                                        "label": "Groundwater over-extraction",
                                        "type": "stress",
                                        "n_mws": 3,
                                        "share": 0.188,
                                        "mean_intensity": 58.0,
                                        "public_note": "Pumped faster than recharged.",
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "notes": [{"id": "agriculture.water_security", "label": "Water", "type": "stress"}],
        "schemes": [
            {"id": "pmfby", "name": "PMFBY", "n_mws": 8, "share": 0.5, "patterns": [DROUGHT]}
        ],
        "interventions": [
            {
                "id": "farm_pond",
                "name": "Farm ponds",
                "side": "supply",
                "n_mws": 9,
                "share": 0.56,
                "patterns": [DROUGHT],
                "scheme_ids": ["pmfby"],
            }
        ],
        "waterbodies": {
            "n_waterbodies": 332,
            "by_type": {"farm_pond": 141},
            "by_status": {"regular": 268},
            "recent_ponds": 13,
            "rules": {
                "wb.siltation": {
                    "label": "Shrinking or silting",
                    "applicable": 67,
                    "triggered": 13,
                    "insufficient": 0,
                }
            },
            "note": "Basantrai tehsil has 332 waterbodies.",
        },
        "evidence": {"n_scored": 16, "pools": "pack"},
        "questions": [],
        "answers_applied": {},
    }


def block_patterns_result() -> dict[str, Any]:
    result = block_result()
    return {
        "type": "patterns",
        "state": result["state"],
        "district": result["district"],
        "tehsil": result["tehsil"],
        "n_mws": 16,
        "observed_stresses": [
            {
                "id": "agriculture",
                "label": "Agriculture",
                "stresses": [
                    {
                        "id": "agriculture.water_security",
                        "label": "Water security issues",
                        "type": "stress",
                        "n_mws": 8,
                        "pathways": [
                            {
                                "group": "groundwater",
                                "group_label": "Groundwater",
                                "patterns": [
                                    {
                                        "id": "groundwater.over_extraction",
                                        "label": "Groundwater over-extraction",
                                        "type": "stress",
                                        "n_mws": 1,
                                        "mws": [{"id": "12_313813", "intensity": 68.3}],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "library_version": "0.5.5",
        "knowledge_version": "0.5.5",
    }


DROUGHT = {"id": "drought.kharif_drought", "label": "Kharif drought", "n_mws": 1}


class FakeAuth:
    """A token is the user's own id; "expired" is refused."""

    async def user_id(self, token: str) -> str:
        if token == "expired":
            raise AppError("invalid_token", 401, "expired")
        return token

    async def close(self) -> None:
        pass


class FakeSeft:
    """ "Elsewhere" is downloaded once fetched; "Broken" fails to download while in `broken`."""

    def __init__(self) -> None:
        self.fetched: list[str] = []
        self.broken = {"Broken"}
        self.analyse_calls = 0

    async def fetch(self, entity: Any) -> None:
        if entity.block in self.broken:
            raise RuntimeError("network down")
        self.fetched.append(entity.block)

    async def analyse(self, entity: Any, answers: dict[str, str]) -> dict[str, Any]:
        self.analyse_calls += 1
        if entity.block in {"Elsewhere", "Broken"} and entity.block not in self.fetched:
            raise NotDownloaded("not cached")
        if entity.kind == "tehsil":
            return block_patterns_result() if entity.type == "patterns" else block_result()
        if entity.kind == "village":
            return village_result()
        if entity.kind == "waterbody":
            return waterbody_result(answers)
        return seft_result(0.5 if answers else 0.74)

    async def entity_data(self, entity: Any, result: dict[str, Any]) -> dict[str, Any]:
        """Cached CoRE Stack data in the shape SeftService gives for each kind; none for "Bare"."""
        mws = {"hydrological_annual": {"annual": {"delta_g": [-192.1, -312.6]}}}
        if entity.block == "Bare":
            return {"mws": "not_downloaded", "villages": {}}
        if entity.kind == "waterbody":
            return {"waterbody": {"area_ored": 1.03}, "home_mws": {"uid": "12_317253", "data": mws}}
        if entity.kind == "village":
            return {"village": {"total_population": 13}, "mws": [{"uid": "7_12268", "data": mws}]}
        return {"mws": mws, "villages": {}}


@pytest.fixture
def fake() -> FakeSeft:
    return FakeSeft()


@pytest.fixture
def client(fake: FakeSeft) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, ask_platform_keys=["test-key"])
    with TestClient(create_app(settings, seft=fake, auth=FakeAuth())) as test_client:  # type: ignore[arg-type]
        yield test_client


def poll(client: TestClient, session_id: str) -> Any:
    """GET the session until it leaves "preparing" (downloads finish in the background)."""
    body: Any = None
    for _ in range(50):
        body = client.get(f"/v1/sessions/{session_id}", headers=HEADERS).json()
        if body["status"] != "preparing":
            break
        time.sleep(0.01)
    return body


def create(
    client: TestClient, options: dict[str, bool] | None = None, entity: dict[str, Any] = ENTITY
) -> Any:
    body = {"entity": entity, "options": options or {}}
    response = client.post("/v1/sessions", json=body, headers=HEADERS)
    assert response.status_code == 201
    return response.json()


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
    url = f"/v1/sessions/{create(client)['session_id']}"

    response = client.get(url, headers=HEADERS | {"X-User-Id": "user-2"})

    assert response.status_code == 404


def test_create_returns_the_analysis(client: TestClient) -> None:
    analysis = create(client)["analysis"]

    assert [p["status"] for p in analysis["patterns"]] == ["triggered", "not triggered"]
    assert analysis["patterns"][0]["public_note"] == "Pumped faster than recharged here."
    assert [q["id"] for q in analysis["questions"]] == ["gw_well_depth", "gw_salinity"]
    assert analysis["mws"] == {"area_ha": 1324.47, "area_km2": 13.2, "n_villages": 4}
    assert analysis["intro_note"] == "A micro-watershed of 1,324 ha."
    assert analysis["context"] == {"terrain": "Plain"}
    assert analysis["commons_connect"] is None
    assert analysis["waterbody"] is None


def test_options_filter_the_analysis(client: TestClient) -> None:
    options = {"must_ask_only": True, "include_commons_connect": True}
    analysis = create(client, options)["analysis"]

    assert [q["id"] for q in analysis["questions"]] == ["gw_well_depth"]
    assert [q["id"] for q in analysis["commons_connect"]] == ["ls_q"]


def test_follow_up_reports_changes(client: TestClient) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    answer = {"question_id": "gw_well_depth", "option_id": "yes"}

    result = client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS).json()
    session = client.get(url, headers=HEADERS).json()

    assert result["changed"][0]["confidence_before"] == 0.74
    assert result["changed"][0]["confidence_after"] == 0.5
    assert session["analysis"]["questions"][0]["answered_option_id"] == "yes"


def test_unknown_option_is_rejected(client: TestClient) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    answer = {"question_id": "gw_well_depth", "option_id": "typo"}

    response = client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS)

    assert response.json()["error"]["code"] == "invalid_answer"


def test_missing_data_means_preparing(client: TestClient) -> None:
    created = create(client, entity=ENTITY | {"block": "Elsewhere"})
    url = f"/v1/sessions/{created['session_id']}"

    response = client.post(f"{url}/diagnose", json={"question": "Why?"}, headers=HEADERS)

    assert (created["status"], created["analysis"]) == ("preparing", None)
    assert response.json()["error"]["code"] == "district_preparing"


def test_missing_block_downloads_then_becomes_ready(client: TestClient) -> None:
    created = create(client, entity=ENTITY | {"block": "Elsewhere"})

    session = poll(client, created["session_id"])

    assert (session["status"], session["error"]) == ("ready", None)
    assert session["analysis"] is not None


def test_sessions_in_one_block_share_one_download(client: TestClient, fake: FakeSeft) -> None:
    first = create(client, entity=ENTITY | {"block": "Elsewhere"})
    second = create(client, entity=ENTITY | {"block": "Elsewhere"})

    statuses = [poll(client, s["session_id"])["status"] for s in (first, second)]

    assert statuses == ["ready", "ready"]
    assert fake.fetched == ["Elsewhere"]


def test_failed_download_reports_error(client: TestClient) -> None:
    created = create(client, entity=ENTITY | {"block": "Broken"})

    session = poll(client, created["session_id"])

    assert (session["status"], session["error"]) == ("failed", "The download failed")
    assert session["analysis"] is None


def test_failed_download_retries_on_get(client: TestClient, fake: FakeSeft) -> None:
    created = create(client, entity=ENTITY | {"block": "Broken"})
    assert poll(client, created["session_id"])["status"] == "failed"

    fake.broken.clear()  # the network is back
    client.app.state.downloads._retry_after_s = 0  # type: ignore[attr-defined]  # skip the cool-down
    session = poll(client, created["session_id"])

    assert (session["status"], session["error"]) == ("ready", None)


def test_waterbody_session(client: TestClient) -> None:
    created = create(client, entity=WATERBODY)
    url = f"/v1/sessions/{created['session_id']}"
    answer = {"question_id": "wbt_inflow", "option_id": "yes"}

    follow_up = client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS)
    session = client.get(url, headers=HEADERS).json()

    assert follow_up.status_code == 200
    assert created["analysis"]["mws"] is None
    assert created["analysis"]["waterbody"]["type"] == "village_pond"
    assert created["analysis"]["questions"][0]["kind"] == "type"
    assert session["analysis"]["waterbody"]["type"] == "headwater_tank"


def test_waterbody_without_its_id_is_rejected(client: TestClient) -> None:
    body = {"entity": WATERBODY | {"waterbody_id": None}}

    response = client.post("/v1/sessions", json=body, headers=HEADERS)

    assert (response.status_code, response.json()["error"]["code"]) == (422, "validation_error")


def test_village_session(client: TestClient) -> None:
    analysis = create(client, entity=VILLAGE)["analysis"]
    village = analysis["village"]

    assert (analysis["mws"], analysis["waterbody"], analysis["patterns"]) == (None, None, [])
    assert (village["name"], village["population"]) == ("Madhiamunda", 13)
    assert village["development"]["gaps"] == ["Water and sanitation"]
    assert [m["uid"] for m in village["mws"]] == ["7_12268", "7_99999"]
    assert village["mws"][0]["triggered_stresses"][0]["intensity"] == 100.0
    assert village["mws"][1]["error"] == "not cached"
    assert (village["facilities"], village["antyodaya"]) == (None, None)


def test_village_raw_data_on_request(client: TestClient) -> None:
    analysis = create(client, {"include_village_raw_data": True}, entity=VILLAGE)["analysis"]

    assert analysis["village"]["facilities"] == {"pds_distance_in_km": 36.2}
    assert analysis["village"]["antyodaya"] == {"water_sanitation_cat_cluster": "LOW"}


def test_village_takes_no_follow_ups(client: TestClient) -> None:
    url = f"/v1/sessions/{create(client, entity=VILLAGE)['session_id']}"
    answer = {"question_id": "gw_well_depth", "option_id": "yes"}

    response = client.post(f"{url}/follow-ups", json={"answers": [answer]}, headers=HEADERS)

    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_answer")


def test_several_answers_in_one_call(client: TestClient, fake: FakeSeft) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    calls = fake.analyse_calls
    body = {
        "answers": [
            {"question_id": "gw_well_depth", "option_id": "yes"},
            {"question_id": "gw_salinity", "option_id": "no"},
        ]
    }

    result = client.post(f"{url}/follow-ups", json=body, headers=HEADERS).json()

    assert result["answers"] == {"gw_well_depth": "yes", "gw_salinity": "no"}
    assert fake.analyse_calls == calls + 1  # one SEFT run for the batch


def test_one_bad_answer_applies_none(client: TestClient) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    body = {
        "answers": [
            {"question_id": "gw_well_depth", "option_id": "yes"},
            {"question_id": "gw_salinity", "option_id": "maybe"},
        ]
    }

    response = client.post(f"{url}/follow-ups", json=body, headers=HEADERS)
    session = client.get(url, headers=HEADERS).json()

    assert response.json()["error"]["code"] == "invalid_answer"
    assert "gw_salinity" in response.json()["error"]["message"]
    assert session["answers"] == {}


def test_same_question_twice_is_rejected(client: TestClient) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    answer = {"question_id": "gw_well_depth", "option_id": "yes"}

    response = client.post(f"{url}/follow-ups", json={"answers": [answer, answer]}, headers=HEADERS)

    assert response.json()["error"]["code"] == "invalid_answer"
    assert "answered twice" in response.json()["error"]["message"]


@pytest.mark.parametrize("count", [0, 51])
def test_answer_count_is_limited(client: TestClient, count: int) -> None:
    url = f"/v1/sessions/{create(client)['session_id']}"
    answers = [{"question_id": "gw_well_depth", "option_id": "yes"}] * count

    response = client.post(f"{url}/follow-ups", json={"answers": answers}, headers=HEADERS)

    assert response.json()["error"]["code"] == "validation_error"


def test_removed_opinion_options_are_ignored(client: TestClient) -> None:
    body = {"entity": ENTITY, "options": {"include_llm_opinion": True, "provider": "claude"}}
    created = client.post("/v1/sessions", json=body, headers=HEADERS).json()

    assert created["status"] == "ready"  # nothing is written in the background any more
    assert "llm_opinion" not in created["analysis"]
