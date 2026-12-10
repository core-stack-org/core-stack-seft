"""What the LLM is told about a place's CoRE Stack data (shared by the opinion and /diagnose):
whether there is any, the field guides that explain it, and a check that its replies keep
the data's internals (field names, paths, file talk) away from the reader."""

import re
from typing import Any

from app.prompts import load

# Field guide file -> where its data sits in `data`, per entity kind. A guide whose file is
# still empty is left out until it is written.
_GUIDES: dict[str, tuple[str, dict[str, str]]] = {
    "data_mws": (
        "micro-watershed data",
        {
            "mws": "`data.mws`",
            "waterbody": "`data.home_mws.data`, for the micro-watershed the waterbody is in",
            "village": "each `data.mws[].data`, for the micro-watersheds the village overlaps",
        },
    ),
    "data_waterbody": ("waterbody data", {"waterbody": "`data.waterbody`"}),
    "data_village": (
        "village data",
        {
            "mws": "`data.villages`, keyed by village id, for the villages in the micro-watershed",
            "village": "`data.village`",
        },
    ),
}


def field_guides(kind: str) -> str:
    """The field guides for one kind of place, each saying where its data sits."""
    parts = []
    for name, (title, places) in _GUIDES.items():
        guide = load(name).strip()
        if kind not in places or not guide:
            continue
        where = (
            f"This guide describes the data in {places[kind]}. Missing values (-9999 in the "
            "source) have already been replaced with null."
        )
        parts.append(f"## Field guide for the {title}\n\n{where}\n\n{guide}")
    return "\n\n".join(parts)


def has_data(data: dict[str, Any], kind: str) -> bool:
    """Whether any CoRE Stack data was found for the place (missing parts are fine)."""

    def present(part: Any) -> bool:
        return isinstance(part, dict) and bool(part)  # NOT_DOWNLOADED is a string

    if kind == "mws":
        return present(data.get("mws"))
    if kind == "waterbody":
        home = data.get("home_mws") or {}
        return present(data.get("waterbody")) or present(home.get("data"))
    return present(data.get("village")) or any(
        present(m.get("data")) for m in data.get("mws") or []
    )


# Text that tells a reader how the input was built, which they should never see: field
# paths and ids (data.home_mws, s_soge_stage, groundwater.over_extraction, 12_313813), file and
# download talk, and the library's name. First person is fine.
_INTERNAL = [
    (re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b"), "an internal id or field name"),
    (re.compile(r"\b[a-z]{3,}\.[a-z_]{3,}\b"), "an internal id or field path"),
    (re.compile(r"\b\d{1,3}_\d{3,}\b"), "a micro-watershed id (say which part of the place)"),
    (
        re.compile(r"\b(?:json|null|(?:the|this) input|downloaded)\b", re.I),
        "talk about the input",
    ),
    (re.compile(r"\bSEFT\b", re.I), "the library's name (say CoRE Stack)"),
]


def internal_terms(text: str) -> list[str]:
    """What in `text` must not reach the reader, as "kind: 'match'" items; empty if clean."""
    found = []
    for pattern, what in _INTERNAL:
        match = pattern.search(text)
        if match:
            found.append(f"{what}: '{match.group(0)}'")
    return found
