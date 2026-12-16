"""The only module that talks to SEFT.

SEFT is slow, CPU-bound and synchronous, so it runs in separate processes.
"""

import asyncio
import gzip
import json
import logging
import multiprocessing
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from core_seft import CacheMiss, Session, UnknownEntity
from core_seft.tehsil import _mws_touching
from seft.util import slug

from app.api.errors import AppError
from app.config import Settings
from app.schemas.api import (
    Analysis,
    AnalysisOptions,
    BlockAnalysis,
    BlockPatterns,
    CommonsConnectQuestion,
    Entity,
    Intervention,
    MwsDetails,
    Option,
    Pattern,
    PatternCatalogue,
    PatternChange,
    Question,
    Scheme,
    StressGroup,
    Versions,
    VillageDetails,
    VillageMws,
    VillageStress,
    WaterbodyDetails,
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
    if entity["kind"] == "tehsil":
        return _run_block(entity)
    try:
        result: dict[str, Any] = _session.analyse(
            entity["kind"],
            state=entity["state"],
            district=entity["district"],
            tehsil=entity["block"],
            uid=entity["uid"],
            answers=answers or None,
            fetch=False,
            detail="summary",
        ).to_dict()
    except UnknownEntity:
        # SEFT finds villages only in downloaded blocks: "unknown" may mean "not downloaded"
        if entity["kind"] == "village" and not _block_downloaded(entity):
            raise CacheMiss(f"block {entity['block']} is not downloaded") from None
        raise
    return result


def _run_block(entity: dict[str, str]) -> dict[str, Any]:
    """A whole block: SEFT's summary, or the MWSs where each pattern is triggered."""
    assert _session is not None
    where = {
        "state": entity["state"],
        "district": entity["district"],
        "tehsil": entity["block"],
        "fetch": False,
    }
    if entity["type"] == "patterns":
        listing = _session.tehsil_entities("mws", **where)
        return block_patterns(listing, Path(_session.knowledge_dir))
    result: dict[str, Any] = _session.analyse("tehsil", **where).to_dict()
    records = _home_records(entity)
    knowledge_dir = Path(_session.knowledge_dir)
    result["observed_stresses"] = block_stresses(result, records, knowledge_dir)
    link_to_patterns(result, records, knowledge_dir)
    return result


def _home_records(entity: dict[str, str]) -> list[dict[str, Any]]:
    """SEFT's scored records of the MWSs whose home is the block, the ones its summary counts.
    An internal SEFT function: its public calls leave out why an intervention was suggested."""
    records = _mws_touching(
        _session, entity["state"], entity["district"], entity["block"], fetch=False
    )
    return [r for r in records if r.get("tehsil") == entity["block"]]


def link_to_patterns(
    result: dict[str, Any], records: list[dict[str, Any]], knowledge_dir: Path
) -> None:
    """Add to each intervention and scheme of the block the patterns it responds to, with the
    number of MWSs where it does, and to each intervention the block's schemes that fund it."""
    graph = _read_knowledge(knowledge_dir, "causal_graph.json")["stresses"]
    labels = {r["id"]: r["label"] for r in graph}
    specs = _read_knowledge(knowledge_dir, "interventions.json")["interventions"]
    funded_by = {i["id"]: i.get("schemes") or [] for i in specs}

    def linked(kind: str) -> list[dict[str, Any]]:
        reasons: dict[str, Counter[str]] = {}
        for record in records:
            for item in record.get(kind) or []:
                # SEFT's summary counts only the interventions that suit the MWS
                if kind == "schemes" or item["fit"] == "suited":
                    reasons.setdefault(item["id"], Counter()).update(item["because"])
        return [
            row
            | {
                "patterns": [
                    {"id": pattern_id, "label": labels[pattern_id], "n_mws": n}
                    for pattern_id, n in sorted(
                        reasons.get(row["id"], Counter()).items(), key=lambda x: (-x[1], x[0])
                    )
                ]
            }
            for row in result.get(kind) or []
        ]

    result["schemes"] = linked("schemes")
    in_block = {s["id"] for s in result["schemes"]}
    result["interventions"] = [
        i | {"scheme_ids": [s for s in funded_by.get(i["id"], []) if s in in_block]}
        for i in linked("interventions")
    ]


def block_stresses(
    summary: dict[str, Any], records: list[dict[str, Any]], knowledge_dir: Path
) -> list[dict[str, Any]]:
    """The block's triggered stresses, nested as in mws_patterns: production system -> observed
    stress -> pathway group -> patterns. SEFT's summary stops at the stress; the patterns are
    counted here from the records of the block's home MWSs."""
    taxonomy = _read_knowledge(knowledge_dir, "taxonomy.json")
    rules = {r["id"]: r for r in _read_knowledge(knowledge_dir, "causal_graph.json")["stresses"]}
    groups = {g["id"]: g for g in taxonomy["groups"]}
    counted = {s["id"]: s for s in summary.get("observed_stresses") or []}

    # (stress, pattern) -> the MWSs where both are triggered. A pattern can be
    # triggered where the stress's production system is absent; SEFT doesn't count it there.
    found: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in records:
        # In a record "stress" holds the patterns, and "pathways" the observed stresses
        patterns = {i: p for i, p in record["stress"].items() if p["status"] == "triggered"}
        for stress_id, stress in record["pathways"].items():
            if stress["status"] != "triggered":
                continue
            for pattern_id, p in patterns.items():
                mws = {"id": str(record["uid"]), "intensity": p.get("intensity")}
                found.setdefault((stress_id, pattern_id), []).append(mws)

    def pattern(stress: dict[str, Any], stress_id: str, pattern_id: str) -> dict[str, Any] | None:
        rule = rules[pattern_id]
        # SEFT reports a stress's opportunities apart from it, as "<stress id>:opportunity"
        key = stress_id if rule["type"] == stress["type"] else f"{stress_id}:{rule['type']}"
        hits = found.get((key, pattern_id))
        if not hits:
            return None
        values = [m["intensity"] for m in hits if m["intensity"] is not None]
        return {
            "id": pattern_id,
            "label": rule["label"],
            "type": rule["type"],
            "n_mws": len(hits),
            "share": round(len(hits) / len(records), 3),
            "mean_intensity": round(sum(values) / len(values), 1) if values else None,
            "public_note": _clean(rule.get("public_note")),
            "mws": hits,  # only in the response for type "patterns"
        }

    systems = []
    for system in taxonomy["production_systems"]:
        stresses = []
        for stress in system["observed_stresses"]:
            stress_id = f"{system['id']}.{stress['id']}"
            pathways = []
            for pathway_id in stress["pathways"]:
                group = groups.get(pathway_id)  # None: a pattern directly under the stress
                ids = group["children"] if group else [pathway_id]
                rows = [row for i in ids if (row := pattern(stress, stress_id, i))]
                if rows:
                    pathways.append(
                        {
                            "group": group["id"] if group else None,
                            "group_label": group["label"] if group else None,
                            "patterns": rows,
                        }
                    )
            total = counted.get(stress_id)
            if not total and not pathways:
                continue
            # No total: only patterns of the other type (opportunities) were found
            total = total or {"n_mws": 0, "share": 0.0}
            stresses.append(
                {
                    "id": stress_id,
                    "label": stress["label"],
                    "type": stress["type"],
                    "n_mws": total["n_mws"],
                    "share": total["share"],
                    "mean_intensity": total.get("mean_intensity"),
                    "public_note": _clean(total.get("public_note")),
                    "pathways": pathways,
                }
            )
        if stresses:
            systems.append({"id": system["id"], "label": system["label"], "stresses": stresses})
    return systems


def _read_knowledge(knowledge_dir: Path, name: str) -> dict[str, Any]:
    content: dict[str, Any] = json.loads((knowledge_dir / name).read_text(encoding="utf-8"))
    return content


def block_patterns(listing: dict[str, Any], knowledge_dir: Path) -> dict[str, Any]:
    """The MWSs where each pattern is triggered, with its intensity there, nested as in
    block_stresses. Only MWSs whose home is the block count, as in SEFT's block summary; MWSs
    that only touch the block are left out."""
    records = [
        {
            "uid": m["uid"],
            "pathways": {s["id"]: s for s in m.get("observed_stresses") or []},
            "stress": {p["id"]: p for p in m.get("pathways") or []},
        }
        for m in listing.get("entities") or []
        if m.get("in_tehsil") == "home"
    ]
    n_mws = Counter(
        stress_id
        for record in records
        for stress_id, stress in record["pathways"].items()
        if stress["status"] == "triggered"
    )
    totals = [{"id": i, "n_mws": n, "share": round(n / len(records), 3)} for i, n in n_mws.items()]
    return {
        "kind": "tehsil",
        "type": "patterns",
        "state": listing.get("state"),
        "district": listing.get("district"),
        "tehsil": listing.get("tehsil"),
        "n_mws": len(records),
        "observed_stresses": block_stresses({"observed_stresses": totals}, records, knowledge_dir),
        "library_version": listing.get("library_version"),
        "knowledge_version": listing.get("knowledge_version"),
    }


def _run_mws_patterns() -> dict[str, Any]:
    assert _session is not None
    return mws_patterns(
        Path(_session.knowledge_dir), _session.library_version, _session.knowledge_version
    )


def mws_patterns(knowledge_dir: Path, library: str, knowledge: str) -> dict[str, Any]:
    """Every micro-watershed pattern in SEFT's knowledge files, grouped as SEFT groups them:
    production system -> observed stress -> pathway group -> patterns."""
    taxonomy = _read_knowledge(knowledge_dir, "taxonomy.json")
    rules = {r["id"]: r for r in _read_knowledge(knowledge_dir, "causal_graph.json")["stresses"]}
    signals = _read_knowledge(knowledge_dir, "signals.json")["signals"]
    signal_labels = {s["id"]: s.get("label") for s in signals}
    groups = {g["id"]: g for g in taxonomy["groups"]}

    def pattern(pattern_id: str) -> dict[str, Any]:
        rule = rules[pattern_id]
        return {
            "id": rule["id"],
            "label": rule["label"],
            "type": rule["type"],
            "severe_at": rule.get("severe_at"),
            "confidence": rule.get("confidence"),
            "public_note": _clean(rule.get("public_note")),
            "interpretation": _clean(rule.get("interpretation")),
            "signals": {
                role: [{"id": i, "label": signal_labels.get(i)} for i in ids or []]
                for role, ids in (rule.get("signals") or {}).items()
            },
        }

    def pathway(pathway_id: str) -> dict[str, Any]:
        """A group of patterns, or a pattern that stands directly under the stress."""
        group = groups.get(pathway_id)
        return {
            "group": group["id"] if group else None,
            "group_label": group["label"] if group else None,
            "patterns": [pattern(c) for c in (group["children"] if group else [pathway_id])],
        }

    return {
        "seft": {"library": library, "knowledge": knowledge},
        "n_patterns": len(rules),
        "production_systems": [
            {
                "id": system["id"],
                "label": system["label"],
                "about": system.get("about"),
                "observed_stresses": [
                    {
                        "id": f"{system['id']}.{stress['id']}",
                        "label": stress["label"],
                        "type": stress.get("type"),
                        "public_note": _clean(stress.get("public_note")),
                        "pathways": [pathway(p) for p in stress["pathways"]],
                    }
                    for stress in system["observed_stresses"]
                ],
            }
            for system in taxonomy["production_systems"]
        ],
    }


def _block_downloaded(entity: dict[str, str]) -> bool:
    assert _session is not None
    status = _session.status(entity["state"], entity["district"])
    return entity["block"] in status["mws"]["tehsils"]


def _run_fetch(state: str, district: str, block: str, include: str | None) -> None:
    assert _session is not None
    _session.fetch_tehsils(state, district, [block], include=include)


def _run_entity_data(entity: dict[str, str], result: dict[str, Any]) -> dict[str, Any]:
    assert _session is not None
    record = _waterbody_record(entity) if entity["kind"] == "waterbody" else None
    return entity_data(Path(_session.data_dir) / "raw", entity, result, record)


def _waterbody_record(entity: dict[str, str]) -> dict[str, Any] | None:
    """The waterbody's own CoRE Stack record (water spread by year, census details, zone of
    influence cropping), without SEFT's computed values."""
    assert _session is not None
    try:
        dump = _session.data(
            "wb",
            state=entity["state"],
            district=entity["district"],
            tehsil=entity["block"],
            id=entity["uid"],
            fetch=False,
            detail=True,
        )
    except (CacheMiss, UnknownEntity):
        return None
    record = dump.get("zoi")
    return record if isinstance(record, dict) and record else None


# --- Cached CoRE Stack data for /diagnose (file reads, no SEFT logic) ---

# SEFT keeps the whole CoRE Stack answer for a block in this file. Since core-seft 0.5 it
# deletes the per-dataset JSON files after a download, so this is the file to read.
RESPONSE_FILE = "_response.json.gz"
# The micro-watershed datasets the field guide (app/prompts/data_mws.md) describes. The
# response has more; they are left out until the guide covers them.
MWS_DATASETS = (
    "aquifer_vector",
    "change_detection_degradation",
    "change_detection_tree_cover_decrease",
    "change_detection_tree_cover_increase",
    "change_detection_urbanization",
    "croppingdrought_kharif",
    "croppingintensity_annual",
    "forest_fire",
    "forest_fringes",
    "hydrological_annual",
    "hydrological_seasonal",
    "lulc_vector",
    "mws_connectivity",
    "mws_intersect_villages",
    "ndvi",
    "nrega_annual",
    "restoration_vector",
    "river",
    "soge_vector",
    "soil_health",
    "surfacewaterbodies_annual",
    "terrain",
    "tree_in_grassland",
)
# Datasets with one row per village
VILLAGE_DATASETS = ("antyodaya", "facilities_proximity", "livestock", "social_economic_indicator")
# Repeated id and name fields, dropped from village rows to save tokens
_VILLAGE_NOISE = {
    "index",
    "state_id",
    "district_id",
    "tehsil_id",
    "state_name",
    "district_name",
    "tehsil_name",
    "state_census_id",
    "dist_census_id",
    "tehsil_census_id",
    "data_availability_status",
}
NOT_DOWNLOADED = "not_downloaded"
NO_DATA = -9999  # CoRE Stack's "no data" value; sent to the LLM as null

Datasets = dict[str, list[dict[str, Any]]]  # dataset name -> rows


def _no_data_to_null(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _no_data_to_null(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_no_data_to_null(v) for v in value]
    if isinstance(value, int | float) and not isinstance(value, bool) and value == NO_DATA:
        return None
    return value


def _no_data_dict(data: dict[str, Any]) -> dict[str, Any]:
    """A copy of `data` with every -9999 replaced by None."""
    return {k: _no_data_to_null(v) for k, v in data.items()}


def _block_dir(raw_root: Path, state: str, district: str, block: str) -> Path:
    # SEFT's own cache layout
    return raw_root / str(slug(state)) / str(slug(district)) / str(slug(block))


def block_datasets(folder: Path) -> Datasets | None:
    """Every dataset of one block from SEFT's saved CoRE Stack answer; None if not downloaded."""
    path = folder / RESPONSE_FILE
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        tehsil_data = json.load(f).get("tehsil_data") or {}
    return {
        name: [r for r in rows if isinstance(r, dict)]
        for name, rows in tehsil_data.items()
        if isinstance(rows, list)
    }


def _row_mws(row: dict[str, Any]) -> str | None:
    meta = row.get("metadata") or {}
    uid = meta.get("uid") or meta.get("mws_id") or row.get("uid") or row.get("mws_uid")
    return str(uid) if uid is not None else None


def mws_rows(datasets: Datasets | None, uid: str) -> dict[str, Any] | str:
    """Each guided micro-watershed dataset's rows for one MWS, by dataset name."""
    if datasets is None:
        return NOT_DOWNLOADED
    out: dict[str, Any] = {}
    for name in MWS_DATASETS:
        mine = [r for r in datasets.get(name) or [] if _row_mws(r) == uid]
        if mine:
            out[name] = mine[0] if len(mine) == 1 else mine
    return out


def mws_village_ids(datasets: Datasets | None, uid: str) -> list[str]:
    for row in (datasets or {}).get("mws_intersect_villages") or []:
        if _row_mws(row) == uid:
            ids = row.get("village_ids") or []
            if isinstance(ids, str):  # stored as a JSON list in a string
                ids = json.loads(ids)
            return [str(i) for i in ids]
    return []


def village_rows(datasets: Datasets | None, village_ids: list[str]) -> dict[str, dict[str, Any]]:
    """village_id -> {dataset name -> that village's row}."""
    wanted = set(village_ids)
    out: dict[str, dict[str, Any]] = {}
    for name in VILLAGE_DATASETS:
        for row in (datasets or {}).get(name) or []:
            village_id = str(row.get("village_id"))
            if village_id in wanted:
                clean = {k: v for k, v in row.items() if k not in _VILLAGE_NOISE}
                out.setdefault(village_id, {})[name] = clean
    return out


def entity_data(
    raw_root: Path,
    entity: dict[str, str],
    result: dict[str, Any],
    waterbody_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The cached CoRE Stack data given to the LLM with a question, for one entity.
    `waterbody_record` is the waterbody's own CoRE Stack record, read through SEFT
    (SEFT no longer keeps the waterbody layer file)."""
    loaded: dict[Path, Datasets | None] = {}

    def datasets(block: str) -> Datasets | None:
        folder = _block_dir(raw_root, entity["state"], entity["district"], block)
        if folder not in loaded:
            loaded[folder] = block_datasets(folder)
        return loaded[folder]

    uid = entity["uid"]
    own = datasets(entity["block"])
    if entity["kind"] == "mws":
        return _no_data_dict(
            {
                "mws": mws_rows(own, uid),
                "villages": village_rows(own, mws_village_ids(own, uid)),
            }
        )
    if entity["kind"] == "waterbody":
        home = (result.get("identity") or {}).get("home_mws")
        return _no_data_dict(
            {
                "waterbody": waterbody_record if waterbody_record else NOT_DOWNLOADED,
                "home_mws": {"uid": home, "data": mws_rows(own, str(home))} if home else None,
            }
        )
    # village: its own records, plus each micro-watershed it overlaps (maybe in another block)
    overlaps = [
        {
            "uid": m["uid"],
            "data": mws_rows(datasets(m.get("tehsil") or entity["block"]), str(m["uid"])),
        }
        for m in result.get("mws") or []
    ]
    return _no_data_dict({"village": village_rows(own, [uid]).get(uid, {}), "mws": overlaps})


# --- Runs in the API process ---


class SeftService:
    def __init__(self, settings: Settings) -> None:
        key = settings.core_stack_api_key
        pool_args: dict[str, Any] = {
            "mp_context": multiprocessing.get_context("spawn"),
            "initializer": _init_process,
            "initargs": (str(settings.core_seft_data), key.get_secret_value() if key else None),
        }
        self._pool = ProcessPoolExecutor(max_workers=settings.seft_pool_workers, **pool_args)
        # Separate pool so a long download never blocks analyses
        self._download_pool = ProcessPoolExecutor(
            max_workers=settings.seft_download_workers, **pool_args
        )
        self._download_timeout_s = settings.seft_download_timeout_s
        self._mws_patterns: PatternCatalogue | None = None

    async def analyse(self, entity: Entity, answers: dict[str, str]) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        args = entity.model_dump(include={"kind", "state", "district", "block", "type"})
        args["uid"] = entity.uid
        try:
            return await loop.run_in_executor(self._pool, _run_analyse, args, answers)
        except CacheMiss as exc:
            raise NotDownloaded(str(exc)) from exc
        except UnknownEntity as exc:
            raise AppError("entity_not_found", 404, str(exc)) from exc
        except Exception as exc:
            logger.exception("SEFT failed")
            raise AppError("seft_error", 500, "SEFT could not analyse this entity") from exc

    async def fetch(self, entity: Entity) -> None:
        """Download the entity's block. Waterbodies also need the waterbody layers."""
        loop = asyncio.get_running_loop()
        include = "waterbody" if entity.kind == "waterbody" else None
        job = loop.run_in_executor(
            self._download_pool, _run_fetch, entity.state, entity.district, entity.block, include
        )
        await asyncio.wait_for(job, self._download_timeout_s)

    async def mws_patterns(self) -> PatternCatalogue:
        """Every micro-watershed pattern. Read once: it only changes with the SEFT version."""
        if self._mws_patterns is None:
            loop = asyncio.get_running_loop()
            try:
                catalogue = await loop.run_in_executor(self._pool, _run_mws_patterns)
            except Exception as exc:
                logger.exception("could not read SEFT's patterns")
                raise AppError("seft_error", 500, "SEFT's patterns could not be read") from exc
            self._mws_patterns = PatternCatalogue(**catalogue)
        return self._mws_patterns

    async def entity_data(self, entity: Entity, result: dict[str, Any]) -> dict[str, Any]:
        """Cached CoRE Stack data for /diagnose: the entity's own and its MWSs'."""
        loop = asyncio.get_running_loop()
        args = entity.model_dump(include={"kind", "state", "district", "block"})
        args["uid"] = entity.uid
        return await loop.run_in_executor(self._pool, _run_entity_data, args, result)

    def close(self) -> None:
        self._pool.shutdown(cancel_futures=True)
        self._download_pool.shutdown(cancel_futures=True)


# --- Mapping SEFT output to API models ---

# SEFT's notes cite its internal signal ids, e.g. "(s_soge_stage)" or "(ctx_no_canal, ctx_no_river)"
_SIGNAL_IDS = re.compile(r"\s*\((?:(?:s|ctx|sys)_[a-z0-9_]+(?:,\s*)?)+\)")


def _clean(note: str | None) -> str | None:
    return _SIGNAL_IDS.sub("", note) if note else note


def _linked(rows: list[dict[str, Any]], pattern_id: str) -> list[str]:
    return [row["id"] for row in rows if pattern_id in row["because"]]


def _scheme_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Schemes with "because". Waterbody schemes lack it, so take it from the interventions."""
    rows = []
    for scheme in result.get("schemes", []):
        because = scheme.get("because")
        if because is None:
            because = sorted(
                {
                    p
                    for i in result["interventions"]
                    if scheme["id"] in i["schemes"]
                    for p in i["because"]
                }
            )
        rows.append(scheme | {"because": because})
    return rows


def _questions(
    result: dict[str, Any],
    pattern_ids: set[str],
    answers: dict[str, str],
    answered: dict[str, Question],
    must_ask_only: bool,
) -> list[Question]:
    questions: list[Question] = []
    for q in result.get("questions", []):
        priority = q["must_ask"]["band"]
        is_answered = q["id"] in answers
        if not is_answered and (not q["applies"] or (must_ask_only and priority != "must")):
            continue
        questions.append(
            Question(
                id=q["id"],
                kind=q["kind"],
                text=q["text"],
                options=[Option(**option) for option in q["options"]],
                priority=priority,
                pattern_ids=[p for p in q["affects_stresses"] if p in pattern_ids],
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


def _commons_connect(result: dict[str, Any]) -> list[CommonsConnectQuestion]:
    return [
        CommonsConnectQuestion(
            form=q["form"],
            form_title=q["form_title"],
            section=q.get("section"),
            id=q["id"],
            label=q["label"],
            type=q.get("type"),
            options=[Option(**option) for option in q["options"]],
            priority=(q.get("must_ask") or {}).get("band"),
        )
        for q in result.get("commons_connect", [])
    ]


def _mws(result: dict[str, Any]) -> MwsDetails | None:
    if result.get("kind") != "mws":
        return None
    identity = result.get("identity", {})
    return MwsDetails(
        area_ha=identity.get("area_ha"),
        area_km2=identity.get("area_km2"),
        n_villages=identity.get("n_villages"),
    )


def _waterbody(result: dict[str, Any]) -> WaterbodyDetails | None:
    if result.get("kind") != "waterbody":
        return None
    identity = result.get("identity", {})
    return WaterbodyDetails(
        type=identity.get("type"),
        type_label=identity.get("type_label"),
        type_description=identity.get("type_description"),
        status=identity.get("status"),
        area_ha=identity.get("area_ha"),
        home_mws=identity.get("home_mws"),
        villages=identity.get("villages") or [],
        lat=identity.get("lat"),
        lon=identity.get("lon"),
        roles=result.get("roles") or {},
    )


def _village(result: dict[str, Any], include_raw: bool) -> VillageDetails | None:
    if result.get("kind") != "village":
        return None
    identity = result.get("identity", {})
    village = (result.get("villages") or [{}])[0]
    return VillageDetails(
        name=identity.get("name"),
        area_ha=identity.get("area_ha"),
        population=village.get("population"),
        st_population=village.get("st_population"),
        sc_population=village.get("sc_population"),
        literacy_rate=village.get("literacy_rate"),
        livestock=village.get("livestock"),
        development=village.get("development"),
        mws=[
            VillageMws(
                uid=m["uid"],
                tehsil=m.get("tehsil"),
                share=m.get("share"),
                area_ha=m.get("area_ha"),
                largest=bool(m.get("largest")),
                intro_note=_clean(m.get("intro_note")),
                dominant_system=m.get("dominant_system"),
                triggered_stresses=[
                    VillageStress(id=o["id"], label=o.get("label"), intensity=o.get("intensity"))
                    for o in m.get("observed_stresses") or []
                ],
                error=m.get("error"),
            )
            for m in result.get("mws") or []
        ],
        facilities=village.get("facilities") if include_raw else None,
        antyodaya=village.get("antyodaya") if include_raw else None,
    )


def to_analysis(
    result: dict[str, Any],
    answers: dict[str, str],
    answered: dict[str, Question],
    options: AnalysisOptions,
) -> Analysis:
    pathways = result.get("pathways", [])  # every pattern SEFT returns
    pattern_ids = {p["id"] for p in pathways}
    questions = _questions(result, pattern_ids, answers, answered, options.must_ask_only)
    interventions = result.get("interventions", [])
    schemes = _scheme_rows(result)

    return Analysis(
        intro_note=_clean(result.get("intro_note")),
        mws=_mws(result),
        waterbody=_waterbody(result),
        village=_village(result, options.include_village_raw_data),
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
                status=p["status"],
                intensity=p.get("intensity"),
                severity=p.get("severity"),
                confidence=p.get("posterior"),
                band=p.get("band"),
                public_note=_clean(p.get("public_note")),
                question_ids=[q.id for q in questions if p["id"] in q.pattern_ids],
                intervention_ids=_linked(interventions, p["id"]),
                scheme_ids=_linked(schemes, p["id"]),
            )
            for p in pathways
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
        commons_connect=_commons_connect(result) if options.include_commons_connect else None,
        context={k: v for k, v in result.get("context", {}).get("labels", {}).items() if v},
        versions=Versions(library=result["library_version"], knowledge=result["knowledge_version"]),
    )


def pattern_changes(before: list[Pattern], after: list[Pattern]) -> list[PatternChange]:
    """Patterns whose status, confidence or band moved. A missing side is 'none' / 0.0."""
    old = {p.id: p for p in before}
    new = {p.id: p for p in after}
    changes: list[PatternChange] = []
    for pattern_id in sorted(old.keys() | new.keys()):
        a, b = old.get(pattern_id), new.get(pattern_id)
        change = PatternChange(
            pattern_id=pattern_id,
            status_before=a.status if a else "none",
            status_after=b.status if b else "none",
            confidence_before=(a.confidence or 0.0) if a else 0.0,
            confidence_after=(b.confidence or 0.0) if b else 0.0,
            band_before=(a.band or "none") if a else "none",
            band_after=(b.band or "none") if b else "none",
        )
        if (
            change.status_before != change.status_after
            or change.confidence_before != change.confidence_after
            or change.band_before != change.band_after
        ):
            changes.append(change)
    return changes


# --- Blocks (kind "tehsil") ---


def _versions(result: dict[str, Any]) -> Versions:
    return Versions(library=result["library_version"], knowledge=result["knowledge_version"])


def to_block_analysis(result: dict[str, Any]) -> BlockAnalysis:
    """SEFT's block summary, minus the parts that are always empty for a block (questions,
    answers), the names repeated in identity and the notes repeated in observed_stresses."""
    return BlockAnalysis(
        intro_note=_clean(result.get("intro_note")),
        identity=result["identity"],
        mix=result.get("mix") or {},
        context=result.get("context") or {},
        observed_stresses=result.get("observed_stresses") or [],
        schemes=result.get("schemes") or [],
        interventions=result.get("interventions") or [],
        waterbodies=result.get("waterbodies"),
        evidence=result.get("evidence") or {},
        versions=_versions(result),
    )


def to_block_patterns(result: dict[str, Any]) -> BlockPatterns:
    return BlockPatterns(
        state=result["state"],
        district=result["district"],
        tehsil=result["tehsil"],
        n_mws=result["n_mws"],
        observed_stresses=result["observed_stresses"],
        versions=_versions(result),
    )
