"""A whole block (kind "tehsil"): SEFT's summary, or each stress's MWSs and intensities."""

import inspect
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from core_seft import Session
from fastapi.testclient import TestClient
from test_api import HEADERS, FakeAuth, FakeSeft, create, poll

from app.config import Settings
from app.main import create_app
from app.services import seft_service
from app.services.seft_service import block_patterns, block_stresses, link_to_patterns

BLOCK = {"kind": "tehsil", "state": "Jharkhand", "district": "Godda", "block": "Basantrai"}


@pytest.fixture
def fake() -> FakeSeft:
    return FakeSeft()


@pytest.fixture
def client(fake: FakeSeft) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, ask_platform_keys=["test-key"])
    with TestClient(create_app(settings, seft=fake, auth=FakeAuth())) as test_client:  # type: ignore[arg-type]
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
    (system,) = block["observed_stresses"]
    (water,) = system["stresses"]
    (groundwater,) = water["pathways"]
    assert (system["id"], water["id"], groundwater["group"], groundwater["patterns"][0]["id"]) == (
        "agriculture",
        "agriculture.water_security",
        "groundwater",
        "groundwater.over_extraction",
    )
    assert water["n_mws"] == 8 and groundwater["patterns"][0]["n_mws"] == 3
    assert groundwater["patterns"][0]["public_note"] == "Pumped faster than recharged."
    (pond,), (pmfby,) = block["interventions"], block["schemes"]
    assert pond["patterns"][0]["id"] == pmfby["patterns"][0]["id"] == "drought.kharif_drought"
    assert pond["scheme_ids"] == [pmfby["id"]]
    assert block["waterbodies"]["rules"]["wb.siltation"]["triggered"] == 13
    assert block["versions"] == {"library": "0.5.5", "knowledge": "0.5.5"}
    assert "questions" not in block and "notes" not in block


def test_patterns_list_the_mws_of_each_pattern(client: TestClient) -> None:
    created = create(client, entity=BLOCK | {"type": "patterns"})

    assert created["block_analysis"] is None
    patterns = created["block_patterns"]
    assert patterns["n_mws"] == 16 and patterns["tehsil"] == "Basantrai"
    water = patterns["observed_stresses"][0]["stresses"][0]
    assert water["n_mws"] == 8 and "mws" not in water
    (over,) = water["pathways"][0]["patterns"]
    assert over["mws"] == [{"id": "12_313813", "intensity": 68.3}]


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


# --- Nesting of the block's stresses, with the installed SEFT's knowledge files ---


@pytest.fixture(scope="module")
def knowledge(tmp_path_factory: pytest.TempPathFactory) -> Path:
    data_dir = tmp_path_factory.mktemp("seft")
    return Path(Session(data_dir=str(data_dir), log=None).knowledge_dir)


def row(intensity: float | None = 50.0, status: str = "triggered") -> dict[str, Any]:
    return {"status": status, "intensity": intensity}


def record(stresses: dict[str, Any], patterns: dict[str, Any], **rest: Any) -> dict[str, Any]:
    """A micro-watershed as SEFT scores it."""
    return {"uid": "12_1", "pathways": stresses, "stress": patterns} | rest


def total(stress_id: str, n_mws: int, share: float) -> dict[str, Any]:
    return {"id": stress_id, "n_mws": n_mws, "share": share, "mean_intensity": 60.0}


WATER_ID = "agriculture.water_security"
OVER = "groundwater.over_extraction"
RECHARGE = "groundwater.recharge_opportunity"


def test_stresses_are_nested_and_patterns_counted(knowledge: Path) -> None:
    records = [
        record({WATER_ID: row()}, {OVER: row(40.0), "drought.kharif_drought": row(70.0)}),
        record({WATER_ID: row()}, {OVER: row(61.0), "soil.erosion": row(5.0, "not triggered")}),
        record({WATER_ID: row(9.0, "not triggered")}, {}),
    ]
    summary = {"observed_stresses": [total(WATER_ID, 2, 0.667) | {"public_note": "Dry (s_x)."}]}

    (system,) = block_stresses(summary, records, knowledge)

    assert (system["id"], system["label"]) == ("agriculture", "Agriculture")
    (water,) = system["stresses"]
    assert (water["n_mws"], water["share"], water["public_note"]) == (2, 0.667, "Dry.")
    assert [way["group"] for way in water["pathways"]] == ["groundwater", "drought"]
    (over,) = water["pathways"][0]["patterns"]
    note = over.pop("public_note")
    assert note.startswith("Groundwater is being pumped faster") and "(s_" not in note
    assert over == {
        "id": OVER,
        "label": "Groundwater over-extraction",
        "type": "stress",
        "n_mws": 2,
        "share": 0.667,
        "mean_intensity": 50.5,
        "mws": [{"id": "12_1", "intensity": 40.0}, {"id": "12_1", "intensity": 61.0}],
    }


def test_pattern_without_a_group_and_under_several_systems(knowledge: Path) -> None:
    flood = "agriculture.flood"
    records = [record({flood: row()}, {"flood_exposure": row()})]

    (system,) = block_stresses({"observed_stresses": [total(flood, 1, 1.0)]}, records, knowledge)

    assert system["id"] == "agriculture"  # not under the systems where it is not a stress here
    (way,) = system["stresses"][0]["pathways"]
    assert way["group"] is None and way["patterns"][0]["id"] == "flood_exposure"


def test_pattern_whose_system_is_absent_is_left_out(knowledge: Path) -> None:
    records = [record({}, {"forest.tree_cover_loss": row()})]

    assert block_stresses({"observed_stresses": []}, records, knowledge) == []


def test_opportunities_do_not_add_to_the_stress(knowledge: Path) -> None:
    opportunity = f"{WATER_ID}:opportunity"
    records = [record({opportunity: row()}, {RECHARGE: row()}), record({}, {})]
    summary = {
        "observed_stresses": [total(opportunity, 1, 0.5) | {"public_note": "Under pressure."}]
    }

    (system,) = block_stresses(summary, records, knowledge)

    (water,) = system["stresses"]
    assert (water["id"], water["n_mws"], water["mean_intensity"]) == (WATER_ID, 0, None)
    assert water["public_note"] is None  # it describes the stress, which is not found here
    (recharge,) = water["pathways"][0]["patterns"]
    assert (recharge["id"], recharge["type"], recharge["n_mws"]) == (RECHARGE, "opportunity", 1)


def test_mws_are_listed_under_each_pattern_with_its_own_intensity(knowledge: Path) -> None:
    def listed(uid: str, in_tehsil: str, stress: Any, **patterns: Any) -> dict[str, Any]:
        rows = [{"id": i.replace("__", ".")} | p for i, p in patterns.items()]
        stresses = [{"id": WATER_ID} | stress]
        return {
            "uid": uid,
            "in_tehsil": in_tehsil,
            "observed_stresses": stresses,
            "pathways": rows,
        }

    listing = {
        "state": "S",
        "district": "D",
        "tehsil": "T",
        "entities": [
            listed(
                "12_1",
                "home",
                row(100.0),
                groundwater__over_extraction=row(40.0),
                irrigation__waterlogging=row(100.0),
            ),
            listed("12_2", "home", row(61.0), groundwater__over_extraction=row(61.0)),
            listed("12_3", "home", row(5.0, "not triggered")),
            listed("12_9", "shared", row(99.0), groundwater__over_extraction=row(99.0)),
        ],
    }

    result = block_patterns(listing, knowledge)

    assert result["n_mws"] == 3  # 12_9 belongs to another block
    (water,) = result["observed_stresses"][0]["stresses"]
    assert water["n_mws"] == 2
    places = {p["id"]: p["mws"] for way in water["pathways"] for p in way["patterns"]}
    assert places == {
        OVER: [{"id": "12_1", "intensity": 40.0}, {"id": "12_2", "intensity": 61.0}],
        "irrigation.waterlogging": [{"id": "12_1", "intensity": 100.0}],
    }


def test_block_without_stresses_or_mws(knowledge: Path) -> None:
    result = block_patterns({"entities": []}, knowledge)

    assert result["n_mws"] == 0 and result["observed_stresses"] == []


# --- Interventions and schemes linked to patterns ---


def test_interventions_and_schemes_name_their_patterns(knowledge: Path) -> None:
    drought, rabi = "drought.kharif_drought", "irrigation.rabi_water_shortfall"

    def pond(fit: str, *because: str) -> dict[str, Any]:
        return {"id": "farm_pond", "fit": fit, "because": list(because)}

    scheme = {"id": "mgnrega_nrm", "because": [drought]}
    records = [
        record({}, {}, interventions=[pond("suited", drought, rabi)], schemes=[scheme]),
        record({}, {}, interventions=[pond("suited", rabi)], schemes=[]),
        record({}, {}, interventions=[pond("possible", drought)], schemes=[]),  # not counted
    ]
    result = {
        "interventions": [{"id": "farm_pond", "n_mws": 2}],
        "schemes": [{"id": "mgnrega_nrm", "n_mws": 1}],
    }

    link_to_patterns(result, records, knowledge)

    (farm_pond,), (mgnrega,) = result["interventions"], result["schemes"]
    assert [(p["id"], p["n_mws"]) for p in farm_pond["patterns"]] == [(rabi, 2), (drought, 1)]
    assert farm_pond["patterns"][1]["label"] and farm_pond["n_mws"] == 2
    assert farm_pond["scheme_ids"] == ["mgnrega_nrm"]  # its other schemes are not in the block
    assert [(p["id"], p["n_mws"]) for p in mgnrega["patterns"]] == [(drought, 1)]


def test_seft_still_has_the_internal_function_we_use() -> None:
    """If this fails after a SEFT upgrade, check _home_records and the fields it feeds."""
    parameters = inspect.signature(seft_service._mws_touching).parameters

    assert list(parameters) == ["session", "state", "district", "tehsil", "fetch"]


SEFT_DATA = Path(__file__).parent.parent / ".seft-data"


@pytest.mark.skipif(
    not (SEFT_DATA / "computed/jharkhand/godda").exists(), reason="Basantrai is not downloaded"
)
def test_links_agree_with_sefts_own_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """On real data: the records must be the ones SEFT's summary counts."""
    monkeypatch.setattr(seft_service, "_session", Session(data_dir=str(SEFT_DATA), log=None))
    entity = {k: v for k, v in BLOCK.items() if k != "kind"}

    records = seft_service._home_records(entity)
    result = seft_service._run_block(entity | {"type": "analysis"})

    assert len(records) == result["identity"]["n_mws"]
    for kind in ("interventions", "schemes"):
        counts = Counter(
            x["id"] for r in records for x in r[kind] if x.get("fit", "suited") == "suited"
        )
        assert counts == {x["id"]: x["n_mws"] for x in result[kind]}
        assert all(x["patterns"] for x in result[kind])
