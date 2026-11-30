import pytest
from pydantic import ValidationError

from app.schemas.api import CreateSessionRequest, DiagnoseResponse, Question, Versions

ENTITY = {"state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813"}


def test_language_defaults_to_english() -> None:
    request = CreateSessionRequest.model_validate({"entity": ENTITY})

    assert request.language == "en"


def test_unsupported_language_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CreateSessionRequest.model_validate({"entity": ENTITY, "language": "fr"})


def test_question_kind_must_be_system_or_stress() -> None:
    question = {
        "id": "q",
        "kind": "type",
        "text": "?",
        "options": [],
        "priority": "must",
        "pattern_ids": [],
    }

    with pytest.raises(ValidationError):
        Question.model_validate(question)


def test_diagnose_response_works_without_the_llm() -> None:
    response = DiagnoseResponse(
        stress_groups=[],
        patterns=[],
        questions=[],
        interventions=[],
        schemes=[],
        context={},
        versions=Versions(library="0.1.2", knowledge="0.1.8"),
    )

    assert response.diagnosis is None
    assert response.versions.model is None