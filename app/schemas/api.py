"""Request and response models for the API."""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

Language = Literal["en", "hi"]
# The app a session belongs to. A new platform needs its code here and a line in SCREENS
# in app/prompts/__init__.py.
PatternType = Literal["stress", "opportunity"]
Platform = Literal["KYL", "CC"]  # Know Your Landscape, Commons Connect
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


class CreateSessionRequest(BaseModel):
    entity: Entity
    language: Language = "en"
    platform: Platform = "KYL"
    options: AnalysisOptions = AnalysisOptions()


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


# --- Block (kind "tehsil") ---


class BlockIdentity(BaseModel):
    state: str
    district: str
    tehsil: str
    n_mws: int
    n_villages: int | None = None
    area_ha: float | None = None


class BlockPattern(BaseModel):
    id: str  # as in Analysis.patterns, e.g. "groundwater.over_extraction"
    label: str
    type: PatternType  # an "opportunity" under a stress is not in the stress's own numbers
    n_mws: int  # micro-watersheds of the block where it is triggered
    share: float  # n_mws / all micro-watersheds of the block, 0 to 1
    mean_intensity: float | None = None
    public_note: str | None = None  # as in CataloguePattern


class BlockPathway(BaseModel):
    group: str | None = None  # e.g. "groundwater"; null for a pattern directly under the stress
    group_label: str | None = None
    patterns: list[BlockPattern]


class BlockStress(BaseModel):
    id: str  # stress group, e.g. "agriculture.water_security"
    label: str
    type: PatternType
    n_mws: int  # micro-watersheds where it is triggered; 0 if only its opportunities are
    share: float  # n_mws / all micro-watersheds of the block, 0 to 1
    mean_intensity: float | None = None
    public_note: str | None = None
    pathways: list[BlockPathway]


class BlockSystem(BaseModel):
    id: str  # production system, e.g. "agriculture"
    label: str
    stresses: list[BlockStress]


class BlockReason(BaseModel):
    """A pattern an intervention or scheme responds to."""

    id: str  # as BlockPattern.id; may be missing from observed_stresses, so it has its label
    label: str
    n_mws: int  # micro-watersheds where the pattern is a reason for the intervention or scheme


class BlockScheme(BaseModel):
    id: str
    name: str
    n_mws: int
    share: float
    patterns: list[BlockReason]  # most micro-watersheds first


class BlockIntervention(BaseModel):
    id: str
    name: str
    side: str | None = None  # "supply" or "demand"
    category: str | None = None
    n_mws: int
    share: float
    patterns: list[BlockReason]  # most micro-watersheds first
    scheme_ids: list[str]  # schemes in BlockAnalysis.schemes that fund it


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
    observed_stresses: list[BlockSystem]  # only what is triggered in the block
    schemes: list[BlockScheme]
    interventions: list[BlockIntervention]
    waterbodies: BlockWaterbodies | None = None  # null when the waterbodies are not downloaded
    evidence: dict[str, Any]
    versions: Versions


class BlockPatternMws(BaseModel):
    id: str  # micro-watershed id, usable as Entity.mws_id
    intensity: float | None = Field(default=None, ge=0, le=100)  # of the pattern in this MWS


class BlockPatternPlaces(BaseModel):
    id: str  # as BlockPattern.id
    label: str
    type: PatternType
    n_mws: int
    mws: list[BlockPatternMws]  # the block's micro-watersheds where this pattern is triggered


class BlockPatternPathway(BaseModel):
    group: str | None = None  # null for a pattern directly under the stress
    group_label: str | None = None
    patterns: list[BlockPatternPlaces]


class BlockPatternStress(BaseModel):
    id: str  # as BlockStress.id
    label: str
    type: PatternType
    n_mws: int  # micro-watersheds where it is triggered; 0 if only its opportunities are
    pathways: list[BlockPatternPathway]


class BlockPatternSystem(BaseModel):
    id: str  # as BlockSystem.id
    label: str
    stresses: list[BlockPatternStress]


class BlockPatterns(BaseModel):
    state: str
    district: str
    tehsil: str
    n_mws: int  # micro-watersheds of the block
    observed_stresses: list[BlockPatternSystem]  # nested as in BlockAnalysis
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
    # The app screen the question is asked from; one of the session platform's SCREENS
    screen: str | None = None


# What an answer drew on: CoRE Stack's data and analysis, web search results, the model's
# general knowledge
Basis = Literal["core_stack", "web", "general_knowledge"]
BASES: tuple[Basis, ...] = ("core_stack", "web", "general_knowledge")  # the order shown


class CitedPage(BaseModel):
    """A page the model cites as [id] in its answer."""

    id: int
    title: str
    url: str


class ChatAnswer(BaseModel):
    """What the LLM must return for each question."""

    answer: str  # markdown; no length limit, since it may be a whole proposal or report
    sources: list[CitedPage] = []  # pages from its web searches, cited as [id]
    based_on: list[Basis] = []
    pattern_ids: list[str]  # ids of the SEFT patterns the answer is about
    in_scope: bool  # false when SEFT's output can't answer the question


class Source(BaseModel):
    """A web page an answer cites as [id]. Only pages that came back from the question's own
    searches are kept."""

    id: int  # 1, 2, ... in the order first cited
    title: str
    url: str
    site: str  # e.g. "downtoearth.org.in"
    date: str | None = None  # as the search engine gives it; often unknown


class SearchInfo(BaseModel):
    used: bool  # the answer searched the web (counted against the daily limit)
    limit_reached: bool  # the user had no searches left today, so none was made
    remaining_today: int  # questions with a search the user can still ask today


class Reply(BaseModel):
    # 1 for the session's first question, 2 for the next, ...; null for an out-of-scope
    # question, which is not saved, so the next question does not count it
    turn_index: int | None
    question: str
    answer: str  # markdown; [n] cites sources[n - 1]
    sources: list[Source] = []
    based_on: list[Basis] = []
    search: SearchInfo
    pattern_ids: list[str]  # only ids that exist in this session's SEFT result
    in_scope: bool  # false: off-topic or not in SEFT's data; KYL can show a hint
    screen: str | None = None  # as sent in the request


class DiagnoseResponse(BaseModel):
    session_id: str
    reply: Reply


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    at: str  # ISO 8601 UTC
    # Set on assistant turns only
    sources: list[Source] = []
    based_on: list[Basis] = []
    pattern_ids: list[str] = []
    in_scope: bool | None = None
    provider: str | None = None
    model: str | None = None
    prompt: str | None = None  # version of the prompt, and of the screen's prompt if one was used
    screen: str | None = None  # the app screen the question was asked from


class SessionView(BaseModel):
    session_id: str
    status: Status
    entity: Entity
    language: Language
    platform: Platform
    options: AnalysisOptions
    analysis: Analysis | None
    block_analysis: BlockAnalysis | None = None
    block_patterns: BlockPatterns | None = None
    answers: dict[str, str]
    turns: list[Turn]
    error: str | None = None  # why the download failed; set only when status is "failed"


# --- Saved chats (GET /sessions) ---


class ChatSummary(BaseModel):
    session_id: str
    platform: Platform
    entity: Entity
    first_question: str
    n_questions: int
    created_at: datetime
    updated_at: datetime  # the last answer


class ChatList(BaseModel):
    chats: list[ChatSummary]  # last used first
    has_more: bool


# --- Pattern catalogue (/patterns) ---


class CatalogueSignal(BaseModel):
    id: str
    label: str | None = None


class CataloguePattern(BaseModel):
    id: str  # as in Analysis.patterns
    label: str
    type: PatternType
    severe_at: float | None = None  # intensity, 0 to 100, from which the pattern is "severe"
    confidence: str | None = None  # how well the rule is supported: "low", "medium" or "high"
    public_note: str | None = None
    interpretation: str | None = None
    signals: dict[str, list[CatalogueSignal]]  # by role: "system", "stress", "context"


class CataloguePathway(BaseModel):
    group: str | None = None  # null for a pattern directly under the stress
    group_label: str | None = None
    patterns: list[CataloguePattern]


class CatalogueStress(BaseModel):
    id: str  # as in Analysis.stress_groups and BlockStress.id
    label: str
    type: PatternType | None = None
    public_note: str | None = None
    pathways: list[CataloguePathway]


class CatalogueSystem(BaseModel):
    id: str
    label: str
    about: str | None = None
    observed_stresses: list[CatalogueStress]


class PatternCatalogue(BaseModel):
    """Every pattern SEFT checks on a micro-watershed; the same for every place."""

    seft: Versions
    n_patterns: int
    production_systems: list[CatalogueSystem]
