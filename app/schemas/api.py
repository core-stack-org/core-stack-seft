"""Request and response models for the API."""

from typing import Literal

from pydantic import BaseModel, Field

Language = Literal["en", "hi"]
Status = Literal["preparing", "ready"]


# --- Session ---


class Entity(BaseModel):
    state: str
    district: str
    block: str  # passed to SEFT as tehsil
    mws_id: str  # passed to SEFT as uid, e.g. "12_313813"


class CreateSessionRequest(BaseModel):
    entity: Entity
    language: Language = "en"


class SessionCreated(BaseModel):
    session_id: str  # uuid4 hex
    status: Status


# --- SEFT results ---


class Option(BaseModel):
    id: str
    label: str


class Question(BaseModel):
    id: str
    kind: Literal["system", "stress"]
    text: str
    options: list[Option]
    priority: Literal["must", "useful", "skip"]
    pattern_ids: list[str]  # may be empty for a question that was already answered
    answered_option_id: str | None = None


class Pattern(BaseModel):
    id: str  # e.g. "groundwater.over_extraction"
    label: str
    intensity: float = Field(ge=0, le=100)
    severity: str
    confidence: float = Field(ge=0, le=1)
    band: str  # "confirmed", "likely", "uncertain" or "unlikely"
    public_note: str
    question_ids: list[str]
    intervention_ids: list[str]
    scheme_ids: list[str]


class StressGroup(BaseModel):
    id: str
    label: str
    confidence: float = Field(ge=0, le=1)
    band: str  # SEFT leaves this empty; the SEFT service derives it from confidence
    pattern_ids: list[str]


class Intervention(BaseModel):
    id: str
    name: str
    category: str
    fit: str
    what: str
    where: str
    caution: str | None = None
    pattern_ids: list[str]
    scheme_ids: list[str]


class Scheme(BaseModel):
    id: str
    name: str
    level: str
    status: str
    caution: str | None = None
    pattern_ids: list[str]


# --- Diagnosis ---


class DiagnosisSection(BaseModel):
    pattern_id: str
    heading: str
    explanation: str = Field(max_length=1200)


class Diagnosis(BaseModel):
    summary: str = Field(max_length=800)
    sections: list[DiagnosisSection]


class Versions(BaseModel):
    library: str  # SEFT library_version
    knowledge: str  # SEFT knowledge_version
    prompt: str | None = None  # set once the LLM is added
    model: str | None = None  # set once the LLM is added


class DiagnoseResponse(BaseModel):
    diagnosis: Diagnosis | None = None  # null until the LLM is added
    stress_groups: list[StressGroup]
    patterns: list[Pattern]
    questions: list[Question]
    interventions: list[Intervention]
    schemes: list[Scheme]
    context: dict[str, str]  # SEFT context labels: rainfall, aquifer, terrain, ...
    versions: Versions


# --- Follow-up answers ---


class FollowUpAnswer(BaseModel):
    question_id: str
    option_id: str


class PatternChange(BaseModel):
    pattern_id: str
    confidence_before: float
    confidence_after: float
    band_before: str
    band_after: str


class FollowUpResponse(BaseModel):
    changed: list[PatternChange]  # every pattern whose confidence or band moved
    patterns: list[Pattern]  # full updated list
    answers: dict[str, str]  # question_id -> option_id


# --- Chat (used once the LLM is added) ---


class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    focus_pattern_id: str | None = None


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    at: str  # ISO 8601 UTC


class MessageResponse(BaseModel):
    answer: str  # markdown
    turn_index: int


class SessionView(BaseModel):
    session_id: str
    status: Status
    entity: Entity
    language: Language
    diagnosis: DiagnoseResponse | None
    answers: dict[str, str]
    turns: list[Turn]