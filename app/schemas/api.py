"""Request and response models for the API."""

from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

Language = Literal["en", "hi"]
Status = Literal["preparing", "ready", "failed"]
EntityKind = Literal["mws", "waterbody", "village", "tehsil"]  # "tehsil" is a whole block
BlockView = Literal["analysis", "patterns"]

# --- Session ---


class Entity(BaseModel):
    kind: EntityKind = "mws"
    state: str
    district: str
    block: str  # passed to SEFT as tehsil
    mws_id: str | None = None  # for kind "mws", e.g. "12_313813"
    waterbody_id: str | None = None  # for kind "waterbody", e.g. "4328051"
    village_id: str | None = None  # for kind "village": the census village code, e.g. "404344"
    # For kind "tehsil" only: "analysis" = the block summary, "patterns" = MWS ids per stress
    type: BlockView | None = None

    @model_validator(mode="after")
    def check_id(self) -> Self:
        if self.kind == "tehsil":
            if self.type is None:
                raise ValueError(
                    "type ('analysis' or 'patterns') is required when kind is 'tehsil'"
                )
            return self
        if self.type is not None:
            raise ValueError("type is only for kind 'tehsil'")
        if not self.uid:
            raise ValueError(f"{self.kind}_id is required when kind is {self.kind!r}")
        return self

    @property
    def uid(self) -> str | None:
        """The entity's id; None for a block, which is named by state, district and block."""
        ids = {"mws": self.mws_id, "waterbody": self.waterbody_id, "village": self.village_id}
        return ids.get(self.kind)


class AnalysisOptions(BaseModel):
    must_ask_only: bool = False  # True: only questions in the "must" band
    include_commons_connect: bool = False  # True: add the Commons Connect field questions
    include_village_raw_data: bool = False  # True: add raw facilities and antyodaya to a village
    include_llm_opinion: bool = False  # True: an LLM reviews SEFT's result; takes 20-60 s longer
    provider: Literal["gemini", "claude"] | None = None  # for the opinion; None = server default


class CreateSessionRequest(BaseModel):
    entity: Entity
    language: Language = "en"
    options: AnalysisOptions = AnalysisOptions()

    @model_validator(mode="after")
    def check_block_options(self) -> Self:
        if self.entity.kind == "tehsil" and self.options.include_llm_opinion:
            raise ValueError("include_llm_opinion is not available for kind 'tehsil'")
        return self


# --- SEFT results ---


class Option(BaseModel):
    id: str
    label: str


class Question(BaseModel):
    id: str
    kind: Literal["system", "stress", "type"]  # "type" questions are for waterbodies only
    text: str
    options: list[Option]
    priority: Literal["must", "useful", "skip"]
    pattern_ids: list[str]  # may be empty for a question that was already answered
    answered_option_id: str | None = None


class CommonsConnectQuestion(BaseModel):
    form: str
    form_title: str
    section: str | None = None
    id: str
    label: str
    type: str | None = None
    options: list[Option]
    priority: Literal["must", "useful", "skip"] | None = None


class Pattern(BaseModel):
    id: str  # e.g. "groundwater.over_extraction"
    label: str
    status: str  # "triggered", "not triggered", "insufficient data", ...
    intensity: float | None = Field(default=None, ge=0, le=100)
    severity: str | None = None  # only for triggered patterns
    confidence: float | None = Field(default=None, ge=0, le=1)
    band: str | None = None  # "confirmed", "likely", "uncertain" or "unlikely"
    public_note: str | None = None  # only for triggered patterns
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


class MwsDetails(BaseModel):
    area_ha: float | None = None
    area_km2: float | None = None
    n_villages: int | None = None


class WaterbodyDetails(BaseModel):
    type: str | None = None  # e.g. "village_pond"; type questions can change it
    type_label: str | None = None
    type_description: str | None = None
    status: str | None = None  # e.g. "regular"
    area_ha: float | None = None
    home_mws: str | None = None  # the MWS this waterbody sits in
    villages: list[str] = []
    lat: float | None = None
    lon: float | None = None
    roles: dict[str, float] = {}  # e.g. {"role_irrigation": 0.13, ...}, 0 to 1


class DevelopmentTheme(BaseModel):
    id: str
    label: str
    rating: str | None = None  # "low", "medium" or "high"


class DevelopmentGroup(BaseModel):
    label: str
    themes: list[DevelopmentTheme]


class HouseholdFact(BaseModel):
    label: str
    value: float | None = None
    share: float | None = None  # 0 to 1 of households, when it applies


class ServiceAccess(BaseModel):
    label: str
    km: float | None = None
    far: bool | None = None  # True when km is over limit_km
    limit_km: float | None = None


class VillageDevelopment(BaseModel):
    groups: list[DevelopmentGroup] = []
    gaps: list[str] = []  # themes rated low
    n_themes: int | None = None
    households: list[HouseholdFact] = []
    access: list[ServiceAccess] = []
    far: list[str] = []  # services that are far, as text


class VillageStress(BaseModel):
    id: str
    label: str | None = None
    intensity: float | None = None


class VillageMws(BaseModel):
    uid: str
    tehsil: str | None = None
    share: float | None = None  # share of the village in this MWS, 0 to 1
    area_ha: float | None = None  # village area in this MWS
    largest: bool = False
    intro_note: str | None = None
    dominant_system: str | None = None
    triggered_stresses: list[VillageStress] = []
    error: str | None = None  # set when this MWS's block is not downloaded


class VillageDetails(BaseModel):
    name: str | None = None
    area_ha: float | None = None
    population: int | None = None
    st_population: int | None = None
    sc_population: int | None = None
    literacy_rate: float | None = None
    livestock: dict[str, float] | None = None
    development: VillageDevelopment | None = None
    mws: list[VillageMws]
    facilities: dict[str, Any] | None = None  # raw, only with include_village_raw_data
    antyodaya: dict[str, Any] | None = None  # raw, only with include_village_raw_data


class Versions(BaseModel):
    library: str  # SEFT library_version
    knowledge: str  # SEFT knowledge_version


class OpinionOutput(BaseModel):
    """What the LLM must return for an opinion. Field order matters: models write JSON fields
    in schema order, so the independent assessment is written before the review. The LLM
    knows SEFT's result as CoRE Stack's analysis; make() maps core_stack_review to seft_review."""

    independent_assessment: str = Field(max_length=8000)  # markdown
    core_stack_review: str = Field(max_length=8000)  # markdown


class LlmOpinion(BaseModel):
    independent_assessment: str  # markdown: the LLM's own reading of the data
    seft_review: str  # markdown: whether the LLM agrees with SEFT, pattern by pattern
    provider: str
    model: str
    prompt: str  # OPINION_PROMPT_VERSION


class Analysis(BaseModel):
    intro_note: str | None = None  # SEFT's ready-made summary paragraph
    mws: MwsDetails | None = None  # only for kind "mws"
    waterbody: WaterbodyDetails | None = None  # only for kind "waterbody"
    village: VillageDetails | None = None  # only for kind "village"
    stress_groups: list[StressGroup]
    patterns: list[Pattern]
    questions: list[Question]
    interventions: list[Intervention]
    schemes: list[Scheme]
    commons_connect: list[CommonsConnectQuestion] | None = None  # only when asked for
    context: dict[str, str]  # SEFT context labels: rainfall, aquifer, terrain, ...
    versions: Versions
    # Only with options.include_llm_opinion
    llm_opinion: LlmOpinion | None = None
    llm_opinion_available: bool = False  # false when not asked for, or when the LLM failed
    llm_opinion_error: str | None = None  # why the opinion is missing, when it was asked for


# --- Block (kind "tehsil") ---


class BlockIdentity(BaseModel):
    state: str
    district: str
    tehsil: str
    n_mws: int
    n_villages: int | None = None
    area_ha: float | None = None


class BlockStress(BaseModel):
    id: str  # stress group, e.g. "agriculture.water_security"
    label: str
    n_mws: int  # micro-watersheds of the block where it is triggered
    share: float  # n_mws / all micro-watersheds of the block, 0 to 1
    mean_intensity: float | None = None
    public_note: str | None = None


class BlockNote(BaseModel):
    id: str
    label: str
    public_note: str | None = None
    type: str | None = None  # e.g. "stress"


class BlockScheme(BaseModel):
    id: str
    name: str
    n_mws: int
    share: float


class BlockIntervention(BaseModel):
    id: str
    name: str
    side: str | None = None  # "supply" or "demand"
    category: str | None = None
    n_mws: int
    share: float


class BlockWaterbodyRule(BaseModel):
    label: str
    applicable: int  # waterbodies the rule can be checked on
    triggered: int
    insufficient: int  # waterbodies without enough data


class BlockWaterbodies(BaseModel):
    n_waterbodies: int
    by_type: dict[str, int]
    by_status: dict[str, int]
    recent_ponds: int | None = None
    rules: dict[str, BlockWaterbodyRule]
    note: str | None = None


class BlockAnalysis(BaseModel):
    """SEFT's summary of a whole block. Counts and shares are over its micro-watersheds."""

    intro_note: str | None = None
    identity: BlockIdentity
    mix: dict[str, Any]  # shares of each production system, dominant, present
    context: dict[str, dict[str, float]]  # e.g. {"aquifer": {"alluvium": 1.0}}, shares 0 to 1
    observed_stresses: list[BlockStress]
    notes: list[BlockNote]
    schemes: list[BlockScheme]
    interventions: list[BlockIntervention]
    waterbodies: BlockWaterbodies | None = None  # null when the waterbodies are not downloaded
    evidence: dict[str, Any]
    versions: Versions


class BlockPatternMws(BaseModel):
    id: str  # micro-watershed id, usable as Entity.mws_id
    intensity: float | None = Field(default=None, ge=0, le=100)  # of the stress in this MWS


class BlockPatternStress(BaseModel):
    id: str  # stress group, as in BlockAnalysis.observed_stresses
    label: str
    n_mws: int
    mws: list[BlockPatternMws]  # the block's micro-watersheds where this stress is triggered


class BlockPatterns(BaseModel):
    state: str
    district: str
    tehsil: str
    n_mws: int  # micro-watersheds of the block
    stresses: list[BlockPatternStress]  # most micro-watersheds first
    versions: Versions


class SessionCreated(BaseModel):
    session_id: str  # uuid4 hex
    status: Status
    analysis: Analysis | None  # null while the block's data is being prepared, and for a block
    # For kind "tehsil" only, once ready: one of the two, as entity.type asked
    block_analysis: BlockAnalysis | None = None
    block_patterns: BlockPatterns | None = None
    error: str | None = None  # why the download failed; set only when status is "failed"


# --- Follow-up answers ---


class FollowUpAnswer(BaseModel):
    question_id: str
    option_id: str


class FollowUpRequest(BaseModel):
    """One or more answers, applied together with one SEFT run."""

    answers: list[FollowUpAnswer] = Field(min_length=1, max_length=50)


class PatternChange(BaseModel):
    pattern_id: str
    status_before: str
    status_after: str
    confidence_before: float
    confidence_after: float
    band_before: str
    band_after: str


class FollowUpResponse(BaseModel):
    changed: list[PatternChange]  # what this answer moved, so KYL can highlight it
    analysis: Analysis  # the full rescored analysis, same shape as on create
    answers: dict[str, str]  # question_id -> option_id


# --- Questions to the LLM (/diagnose) ---


class DiagnoseRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    include_commons_connect: bool = False  # also give the LLM SEFT's Commons Connect questions
    provider: Literal["gemini", "claude"] | None = None  # None = the server's default provider


class ChatAnswer(BaseModel):
    """What the LLM must return for each question."""

    answer: str = Field(max_length=2000)  # markdown
    pattern_ids: list[str]  # ids of the SEFT patterns the answer is about
    in_scope: bool  # false when SEFT's output can't answer the question


class Reply(BaseModel):
    # 1 for the session's first question, 2 for the next, ...; null for an out-of-scope
    # question, which is not saved, so the next question does not count it
    turn_index: int | None
    question: str
    answer: str  # markdown
    pattern_ids: list[str]  # only ids that exist in this session's SEFT result
    in_scope: bool  # false: off-topic or not in SEFT's data; KYL can show a hint


class DiagnoseResponse(BaseModel):
    session_id: str
    reply: Reply


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    at: str  # ISO 8601 UTC
    # Set on assistant turns only
    pattern_ids: list[str] = []
    in_scope: bool | None = None
    provider: str | None = None
    model: str | None = None
    prompt: str | None = None  # PROMPT_VERSION the answer was written with


class SessionView(BaseModel):
    session_id: str
    status: Status
    entity: Entity
    language: Language
    options: AnalysisOptions
    analysis: Analysis | None
    block_analysis: BlockAnalysis | None = None
    block_patterns: BlockPatterns | None = None
    answers: dict[str, str]
    turns: list[Turn]
    error: str | None = None  # why the download failed; set only when status is "failed"
