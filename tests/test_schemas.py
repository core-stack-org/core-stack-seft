import pytest
from pydantic import ValidationError

from app.schemas.api import Analysis, CreateSessionRequest, Entity, Question, Versions

ENTITY = {"state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813"}


def test_defaults() -> None:
    request = CreateSessionRequest.model_validate({"entity": ENTITY})

    assert request.entity.kind == "mws"
    assert request.entity.uid == "12_313813"
    assert request.language == "en"
    assert request.options.must_ask_only is False
    assert request.options.include_commons_connect is False


def test_unsupported_language_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CreateSessionRequest.model_validate({"entity": ENTITY, "language": "fr"})


def test_waterbody_entity_needs_a_waterbody_id() -> None:
    waterbody = {
        "kind": "waterbody",
        "state": "Jharkhand",
        "district": "Godda",
        "block": "Basantrai",
    }

    assert Entity.model_validate(waterbody | {"waterbody_id": "4328051"}).uid == "4328051"
    with pytest.raises(ValidationError):
        Entity.model_validate(waterbody | {"mws_id": "12_313813"})


def test_village_entity_needs_a_village_id() -> None:
    village = {"kind": "village", "state": "Odisha", "district": "Anugul", "block": "Anugul"}

    assert Entity.model_validate(village | {"village_id": "404344"}).uid == "404344"
    with pytest.raises(ValidationError):
        Entity.model_validate(village)


def test_question_kind_must_be_known() -> None:
    question = {
        "id": "q",
        "kind": "other",
        "text": "?",
        "options": [],
        "priority": "must",
        "pattern_ids": [],
    }

    with pytest.raises(ValidationError):
        Question.model_validate(question)


def test_analysis_works_without_the_llm() -> None:
    analysis = Analysis(
        stress_groups=[],
        patterns=[],
        questions=[],
        interventions=[],
        schemes=[],
        context={},
        versions=Versions(library="0.4.4", knowledge="0.4.0"),
    )

    assert analysis.commons_connect is None
    assert (analysis.mws, analysis.waterbody, analysis.village) == (None, None, None)
