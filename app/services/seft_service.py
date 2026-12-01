"""The only module that talks to SEFT.

SEFT is slow, CPU-bound and synchronous, so it runs in separate processes.
"""

import asyncio
import json
import logging
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from core_seft import CacheMiss, Session, UnknownEntity
from seft.assess import band

from app.api.errors import AppError
from app.config import Settings
from app.schemas.api import (
    DiagnoseResponse,
    Entity,
    Intervention,
    Option,
    Pattern,
    PatternChange,
    Question,
    Scheme,
    StressGroup,
    Versions,
)

logger = logging.getLogger(__name__)

_session: Session | None = None  # one per pool process


class NotDownloaded(Exception):
    """The tehsil is not in the local SEFT cache."""


# --- Runs inside a pool process ---


def _init_process(data_dir: str, api_key: str | None) -> None:
    global _session
    _session = Session(data_dir=data_dir, api_key=api_key, log=None)


def _run_analyse(entity: dict[str, str], answers: dict[str, str]) -> dict[str, Any]:
    assert _session is not None
    result: dict[str, Any] = _session.analyse(
        "mws",
        state=entity["state"],
        district=entity["district"],
        tehsil=entity["block"],
        uid=entity["mws_id"],
        answers=answers or None,
        fetch=False,
        detail="summary",
    ).to_dict()
    # SEFT gives stress groups no band, so derive it with SEFT's own thresholds
    questions = Path(_session.knowledge_dir) / "questions.json"
    rules = json.loads(questions.read_text(encoding="utf-8"))["assessment"]
    for group in result.get("observed_stresses", []):
        group["band"] = band(group["posterior"], rules)
    return result


# --- Runs in the API process ---


class SeftService:
    def __init__(self, settings: Settings) -> None:
        key = settings.core_stack_api_key
        self._pool = ProcessPoolExecutor(
            max_workers=settings.seft_pool_workers,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_init_process,
            initargs=(str(settings.core_seft_data), key.get_secret_value() if key else None),
        )

    async def analyse(self, entity: Entity, answers: dict[str, str]) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                self._pool, _run_analyse, entity.model_dump(), answers
            )
        except CacheMiss as exc:
            raise NotDownloaded(str(exc)) from exc
        except UnknownEntity as exc:
            raise AppError("entity_not_found", 404, str(exc)) from exc
        except Exception as exc:
            logger.exception("SEFT failed")
            raise AppError("seft_error", 500, "SEFT could not analyse this MWS") from exc

    def close(self) -> None:
        self._pool.shutdown(cancel_futures=True)


# --- Mapping SEFT output to API models ---


def _triggered(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in result.get("pathways", []) if p["status"] == "triggered"]


def _linked(rows: list[dict[str, Any]], pattern_id: str) -> list[str]:
    return [row["id"] for row in rows if pattern_id in row["because"]]


def _questions(
    result: dict[str, Any],
    pattern_ids: set[str],
    answers: dict[str, str],
    answered: dict[str, Question],
) -> list[Question]:
    questions: list[Question] = []
    for q in result["questions"]:  # SEFT's order: most useful first
        linked = [p for p in q["affects_stresses"] if p in pattern_ids]
        if q["id"] not in answers and not (q["applies"] and linked):
            continue
        questions.append(
            Question(
                id=q["id"],
                kind=q["kind"],
                text=q["text"],
                options=[Option(**option) for option in q["options"]],
                priority=q["must_ask"]["band"],
                pattern_ids=linked,
                answered_option_id=answers.get(q["id"]),
            )
        )
    # SEFT may stop returning an answered question; keep it so the answer can be changed
    shown = {q.id for q in questions}
    for question_id, saved in answered.items():
        if question_id not in shown:
            update: dict[str, Any] = {
                "pattern_ids": [],
                "answered_option_id": answers.get(question_id),
            }
            questions.append(saved.model_copy(update=update))
    return questions


def to_response(
    result: dict[str, Any],
    answers: dict[str, str],
    answered: dict[str, Question],
) -> DiagnoseResponse:
    triggered = _triggered(result)
    pattern_ids = {p["id"] for p in triggered}
    questions = _questions(result, pattern_ids, answers, answered)
    interventions = result["interventions"]
    schemes = result["schemes"]

    return DiagnoseResponse(
        stress_groups=[
            StressGroup(
                id=g["id"],
                label=g["label"],
                confidence=g["posterior"],
                band=g["band"],
                pattern_ids=g["positive"],
            )
            for g in result.get("observed_stresses", [])
        ],
        patterns=[
            Pattern(
                id=p["id"],
                label=p["label"],
                intensity=p["intensity"],
                severity=p["severity"],
                confidence=p["posterior"],
                band=p["band"],
                public_note=p["public_note"],
                question_ids=[q.id for q in questions if p["id"] in q.pattern_ids],
                intervention_ids=_linked(interventions, p["id"]),
                scheme_ids=_linked(schemes, p["id"]),
            )
            for p in triggered
        ],
        questions=questions,
        interventions=[
            Intervention(
                id=i["id"],
                name=i["name"],
                category=i["category"],
                fit=i["fit"],
                what=i["what"],
                where=i["where"],
                caution=i["caution"],
                pattern_ids=i["because"],
                scheme_ids=i["schemes"],
            )
            for i in interventions
        ],
        schemes=[
            Scheme(
                id=s["id"],
                name=s["name"],
                level=s["level"],
                status=s["status"],
                caution=s["caution"],
                pattern_ids=s["because"],
            )
            for s in schemes
        ],
        context={k: v for k, v in result["context"]["labels"].items() if v},
        versions=Versions(library=result["library_version"], knowledge=result["knowledge_version"]),
    )


def pattern_changes(before: list[Pattern], after: list[Pattern]) -> list[PatternChange]:
    """Patterns whose confidence or band moved. A missing side is reported as 0.0 / "none"."""
    old = {p.id: p for p in before}
    new = {p.id: p for p in after}
    changes: list[PatternChange] = []
    for pattern_id in sorted(old.keys() | new.keys()):
        a, b = old.get(pattern_id), new.get(pattern_id)
        confidence = (a.confidence if a else 0.0, b.confidence if b else 0.0)
        bands = (a.band if a else "none", b.band if b else "none")
        if confidence[0] != confidence[1] or bands[0] != bands[1]:
            changes.append(
                PatternChange(
                    pattern_id=pattern_id,
                    confidence_before=confidence[0],
                    confidence_after=confidence[1],
                    band_before=bands[0],
                    band_after=bands[1],
                )
            )
    return changes