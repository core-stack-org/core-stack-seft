"""The cached CoRE Stack data given to the LLM, and the check on what its replies say."""

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from app.services.place_data import internal_terms
from app.services.seft_service import NOT_DOWNLOADED, entity_data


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
            "canopy_height": [{"uid": "12_1", "height": 9}],
            "added_later": [{"uid": "12_1", "value": 5}],  # no code or guide knows it
            "factory_csr": [{"uid": "12_1", "company_name": None}],  # says nothing
            "canal": [{"uid": "12_1", "canal_name": "L"}, {"uid": "12_1", "canal_name": "R"}],
            "village_gp": [{"village_id": 101.0, "gp_name": "Haroraidih"}],
            "nrega_assets_village": [
                {"metadata": {"vill_id": 101}, "annual": {"plantations": [3]}},
                {"metadata": {"vill_id": 0}, "annual": {"plantations": [7]}},  # not matched
            ],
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

    # Every dataset with something to say about it, whether or not the code knows the name
    assert set(data["mws"]) == {
        "hydrological_annual",
        "terrain",
        "nrega_annual",
        "mws_intersect_villages",
        "canopy_height",
        "added_later",
        "canal",
    }
    assert [c["canal_name"] for c in data["mws"]["canal"]] == ["L", "R"]
    assert data["mws"]["hydrological_annual"]["annual"]["delta_g"] == [-192.1]
    assert data["mws"]["terrain"]["x"] is None  # -9999 means no data
    assert data["villages"] == {
        "101": {
            "livestock": {"village_id": 101, "village_name": "A", "cattle": 4},
            "village_gp": {"village_id": 101.0, "gp_name": "Haroraidih"},
            "nrega_assets_village": {
                "metadata": {"vill_id": 101},
                "annual": {"plantations": [3]},
            },
        }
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
