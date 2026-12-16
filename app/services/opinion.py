"""The LLM's opinion on a SEFT result: its own reading of the data, then a review of SEFT."""

import logging
from typing import Any

from app.config import Settings
from app.prompts import OPINION_PROMPT_VERSION, fill, load
from app.schemas.api import LlmOpinion, OpinionOutput
from app.services.diagnosis import answers_as_text, package_json
from app.services.llm_service import LlmService
from app.services.seft_service import NOT_DOWNLOADED, SeftService
from app.sessions.store import SessionData

logger = logging.getLogger(__name__)

# Where each entity's micro-watershed data sits in `data`, for the field guide
_MWS_DATA_PLACES = (
    "The guide below describes every micro-watershed dataset. In `data`, the micro-watershed "
    "datasets are in `data.mws` for a micro-watershed, in `data.home_mws.data` for a waterbody, "
    "and in each `data.mws[].data` for a village. Missing values (-9999 in the source) have "
    "already been replaced with null."
)


def _location(session: SessionData, result: dict[str, Any]) -> dict[str, Any]:
    entity = session.entity
    identity = result.get("identity") or {}
    context = result.get("context") or {}
    location: dict[str, Any] = {
        "kind": entity.kind,
        "state": entity.state,
        "district": entity.district,
        "block": entity.block,
        "id": entity.uid,
        "area_ha": identity.get("area_ha"),
        "setting": context.get("labels") or {},
        "mean_annual_rainfall_mm": context.get("rain_norm"),
    }
    if entity.kind == "mws":
        location["villages"] = [v.get("name") for v in result.get("villages") or []]
        location["production_system_shares"] = (result.get("mix") or {}).get("shares")
    elif entity.kind == "waterbody":
        location |= {
            "villages": identity.get("villages") or [],
            "home_mws": identity.get("home_mws"),
            "waterbody_type": identity.get("type_label"),
            "waterbody_type_description": identity.get("type_description"),
            "waterbody_status": identity.get("status"),
            "roles": result.get("roles") or {},
        }
    else:
        village = (result.get("villages") or [{}])[0]
        location |= {
            "name": identity.get("name"),
            "population": village.get("population"),
            "sc_population": village.get("sc_population"),
            "st_population": village.get("st_population"),
            "literacy_rate": village.get("literacy_rate"),
        }
    answers = answers_as_text(session)
    if answers:
        location["field_answers"] = answers
    return location


def _patterns_checked(result: dict[str, Any], kind: str) -> list[str]:
    if kind != "village":
        return [p["label"] for p in result.get("pathways") or []]
    village = (result.get("villages") or [{}])[0]
    stresses = {
        s.get("label") or s["id"]
        for m in result.get("mws") or []
        for s in m.get("observed_stresses") or []
    }
    themes = {
        f"Development: {t['label']}"
        for g in (village.get("development") or {}).get("groups") or []
        for t in g.get("themes") or []
    }
    return sorted(stresses) + sorted(themes)


def _verdict(result: dict[str, Any], kind: str) -> dict[str, Any]:
    if kind == "village":
        village = (result.get("villages") or [{}])[0]
        return {
            "mws": [
                {
                    "uid": m.get("uid"),
                    "share_of_village": m.get("share"),
                    "largest": m.get("largest"),
                    "summary": m.get("intro_note"),
                    "dominant_system": m.get("dominant_system"),
                    "triggered_stresses": m.get("observed_stresses") or [],
                    "error": m.get("error"),
                }
                for m in result.get("mws") or []
            ],
            "development": village.get("development"),
        }
    signals = {s["id"]: s for s in result.get("signals") or []}

    def signal(signal_id: str, known: bool) -> dict[str, Any]:
        found: dict[str, Any] = signals.get(signal_id, {"id": signal_id})
        return found | {"value_known": known}

    return {
        "summary": result.get("intro_note"),
        "patterns": [
            {
                "label": p["label"],
                "status": p.get("status"),
                "band": p.get("band"),
                "confidence": p.get("posterior"),
                "intensity": p.get("intensity"),
                "severity": p.get("severity"),
                "public_note": p.get("public_note"),
                "signals": [signal(s, True) for s in p.get("signals_on") or []]
                + [signal(s, False) for s in p.get("signals_unknown") or []],
            }
            for p in result.get("pathways") or []
        ],
        "stress_groups": [
            {
                "label": g.get("label"),
                "status": g.get("status"),
                "band": g.get("band"),
                "confidence": g.get("posterior"),
            }
            for g in result.get("observed_stresses") or []
        ],
        "indicators": result.get("indicators") or {},
    }


def system_prompt(language: str) -> str:
    """The opinion task, then the field guide for the micro-watershed data."""
    guide = (
        f"## Field guide for the micro-watershed data\n\n{_MWS_DATA_PLACES}\n\n{load('data_mws')}"
    )
    return fill(f"{load('opinion')}\n\n{guide}", language)


def build_input(session: SessionData, data: dict[str, Any]) -> dict[str, Any]:
    """The user message: location, patterns checked, CoRE Stack data, SEFT's verdict."""
    result = session.seft_result
    assert result is not None
    kind = session.entity.kind
    return {
        "location": _location(session, result),
        "patterns_checked": _patterns_checked(result, kind),
        "data": data,
        "seft_verdict": _verdict(result, kind),
    }


async def make(
    session: SessionData, seft: SeftService, llm: LlmService, settings: Settings
) -> LlmOpinion:
    """One LLM call, retried once. Raises ValueError (bad reply) or AppError (API down)."""
    assert session.seft_result is not None
    data = await seft.entity_data(session.entity, session.seft_result)
    own = data.get(session.entity.kind)  # "mws", "waterbody" or "village": the place's own data
    if not own or own == NOT_DOWNLOADED:
        logger.warning("Opinion for session %s has no data for the place", session.session_id)
    system = system_prompt(session.language)
    user = package_json(build_input(session, data))

    error: ValueError | None = None
    for _ in range(2):  # one retry, told what was wrong
        message = (
            user if error is None else f"{user}\n\n(Your previous reply was rejected: {error})"
        )
        try:
            output = await llm.structured(
                system, [("user", message)], OpinionOutput, settings.llm_max_tokens_opinion
            )
        except ValueError as exc:
            error = exc
            continue
        return LlmOpinion(
            independent_assessment=output.independent_assessment,
            seft_review=output.seft_review,
            provider=llm.provider,
            model=llm.model,
            prompt=OPINION_PROMPT_VERSION,
        )
    raise ValueError(f"no valid opinion after one retry: {error}")
