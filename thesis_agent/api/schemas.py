"""Response models of the API. The contract is pinned by tests/test_api_contract.py."""
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints



class PaperOut(BaseModel):
    id: int
    filename: str
    pages: int | None
    language: str | None
    is_scanned: bool
    readable: bool
    confidentiality: str
    extracted: bool = False
    out_of_date: bool = False  # the paper's current done run used an older prompt version


class ScanOut(BaseModel):
    total: int
    new: int
    duplicates: int
    scanned: int
    unreadable: int
    by_language: dict[str, int]


class EvidenceOut(BaseModel):
    quote: str
    page: int


ReviewState = Literal["none", "approved", "edited"]


class FieldOut(BaseModel):
    name: str
    label: str
    group: str
    question: str
    value: str | None  # the effective value: the author's edit if there is one, else the model's
    evidence: list[EvidenceOut]
    claim_id: int | None
    model_value: str | None
    review: ReviewState
    note: str | None
    own_note: str | None  # the author's own note for a field the model left empty (its effective text)
    own_note_id: int | None


class ClaimOut(BaseModel):
    value: str
    quote: str
    page: int
    verified: bool
    kind: str
    evidence: list[EvidenceOut]
    claim_id: int
    review: ReviewState
    model_value: str
    note: str | None


class ReviewOut(BaseModel):
    claim_id: int
    review: ReviewState
    value: str
    model_value: str
    note: str | None


class OwnNoteOut(BaseModel):
    claim_id: int
    field: str
    text: str


class PaperRef(BaseModel):
    id: int
    filename: str


class MetaOut(BaseModel):
    status: str
    model: str
    prompt_version: str
    created_at: str | None
    error: str | None


class ExtractionOut(BaseModel):
    paper: PaperRef
    meta: MetaOut
    run_id: int
    prompt_hash: str
    out_of_date: bool
    fields: list[FieldOut]
    sector: str | None
    limitations: list[ClaimOut]
    stats: dict[str, int]


class RunOut(BaseModel):
    id: int
    status: str
    provider: str
    model: str
    prompt_hash: str
    error: str | None
    started_at: str
    finished_at: str | None
    out_of_date: bool
    is_current: bool


class JobOut(BaseModel):
    id: int
    type: str
    status: str
    progress: dict
    error: str | None
    created_at: str
    finished_at: str | None
    params: dict


class JobCreatedOut(BaseModel):
    id: int


class UpdatedOut(BaseModel):
    updated: int


class FolderOut(BaseModel):
    folder: str | None


class ModelInfoOut(BaseModel):
    name: str
    size_bytes: int | None


class ModelsOut(BaseModel):
    models: list[ModelInfoOut]
    error: str | None


class FieldRowOut(BaseModel):
    name: str
    label: str
    group: str
    question: str
    hint: str
    enabled: bool


class FieldsOut(BaseModel):
    fields: list[FieldRowOut]
    prompt_hash: str
    out_of_date_papers: int
    path: str
    warning: str | None = None  # set when the file on disk has no enabled field; the page shows it and lets you repair it


class FieldsIn(BaseModel):
    fields: list  # raw entries: they are checked by the same rules as the file, so errors read in plain English


class AskIn(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    conversation_id: str | None = None
    # The model chosen in the page, used if this turn offers an extraction; None or "": settings.llm_model.
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None


class ConfirmIn(BaseModel):
    conversation_id: str
    confirm: bool


class SourceOut(BaseModel):
    paper_id: int
    paper: str
    field: str
    label: str
    backs: Literal["value", "model_value"]  # "model_value": the owner edited the value; the quotes back the model's answer only
    evidence: list[EvidenceOut]


class PendingActionOut(BaseModel):
    description: str


class ThinkingRefOut(BaseModel):
    id: str  # poll GET /api/v1/ask/thinking/{id}


class AskOut(BaseModel):
    conversation_id: str
    language: str
    text: str
    spoken: str
    sources: list[SourceOut]
    question: str | None
    options: list[str]
    pending_action: PendingActionOut | None
    thinking: ThinkingRefOut | None = None  # set when the question went to the thinking layer


class ThinkingOut(BaseModel):
    state: Literal["running", "done", "failed", "cancelled"]
    text: str  # the model's reply ("" while running); on failure the plain message
    spoken: str
    # the stored quotes of the cited papers: "Material the brainstorm used", not verified support for the reply
    sources: list[SourceOut]
    label: str  # "Brainstorm, not verified" (in the question's language)
    error: str | None
    # A spoken question's finished reply: true read aloud, false NOT read aloud because the microphone/speaker was
    # busy (the page says so); null when not attempted (typed, running, cancelled, or reading aloud switched off).
    read_aloud: bool | None = None


class VoicesOut(BaseModel):
    en: str
    de: str


class VoiceStatusOut(BaseModel):
    available: bool
    reason: str | None  # plain English: why voice cannot be used (typing still works)
    state: Literal["idle", "listening", "thinking", "speaking"]
    model_loaded: bool
    voices: VoicesOut
    last_error: str | None  # e.g. the answer could not be spoken; cleared by the next start


class VoiceStartIn(BaseModel):
    conversation_id: str | None = None


class VoiceStartOut(BaseModel):
    conversation_id: str
    state: Literal["listening"]


class VoiceResultOut(BaseModel):
    conversation_id: str
    heard: str  # "" when nothing was heard; the assistant was not asked
    language: str
    answer: AskOut


class PanelSettingsOut(BaseModel):
    language: Literal["en", "de", "auto"]
    read_aloud: bool
    read_quotes: bool
    mode: Literal["rules", "think"]
    show_sources: bool
    model: str | None  # the default model for ask/voice/confirm turns (None: settings.llm_model)
    locked: dict[str, bool]  # switches shown on that cannot be changed
    coming_soon: list[str]  # switches shown dimmed


class PlanSettingsOut(BaseModel):
    start: str  # the plan's first Monday, YYYY-MM-DD
    weeks: int
    non_working_weeks: list[int]
    stand: str | None
    title_de: str
    title_en: str
    subtitle_de: str
    subtitle_en: str


class PlanPhaseOut(BaseModel):
    code: str
    name_de: str
    name_en: str
    position: int


class PlanTaskOut(BaseModel):
    code: str
    kind: Literal["plan", "read_paper", "search_topic", "note"]
    phase: str | None
    name_de: str
    name_en: str
    result_de: str
    result_en: str
    start: str | None
    end: str | None
    status: Literal["todo", "doing", "done"]  # follows progress: 0 todo, 1-99 doing, 100 done
    progress: int
    notes: str
    paper_id: int | None
    position: int
    updated_at: str


class PlanMilestoneOut(BaseModel):
    code: str
    date: str
    name_de: str
    name_en: str
    result_de: str
    result_en: str
    done: bool


class PlanOut(BaseModel):
    settings: PlanSettingsOut
    phases: list[PlanPhaseOut]
    tasks: list[PlanTaskOut]
    milestones: list[PlanMilestoneOut]
    undo_count: int  # changes that POST /plan/undo can still take back (at most 20)


class PlanStatsOut(BaseModel):
    today: str
    start: str
    end: str  # the last milestone's date (else the Friday of the last plan week)
    planned_progress: float | None  # PV %
    progress: float | None  # EV %
    schedule_performance: float | None  # EV / PV x 100; None before the plan start
    milestones_met: int
    milestones_total: int
    tasks_done: float | None
    time_used: float
    days_left: int


class BilingualOut(BaseModel):
    en: str
    de: str


# The unit rule (api/kpis.unit_out): a unit that is a word (papers, answers, quotes, days, tasks, meetings) is
# {en, de}; a symbol ("%", "/wk") or the owner's own typed unit is the plain string; no unit is null.
UnitOut = BilingualOut | str | None


class KpiValueOut(BaseModel):
    value: int | float | None  # the number shown; None: see text (a date, a name, "–") or missing
    n: int | float | None  # the fraction in small print: n of `of`
    of: int | float | None
    text: str | None  # language-neutral: a date, a name or "–"
    missing: Literal["no_plan", "no_value", "no_dates", "no_target", "unknown"] | None  # a code, never a sentence
    avg4: int | float | None  # reading pace only: the 4-week average per week


class WidgetDefaultsOut(BaseModel):
    """What "reset widget" restores: the catalog defaults of a built-in widget; all null for a manual one."""
    label: str | None  # always null: the catalog title (title_en / title_de) shows when there is no label
    display: Literal["gauge", "digital"] | None
    target: int | float | None
    scale_min: int | float | None
    scale_max: int | float | None
    unit: UnitOut


class WidgetOut(BaseModel):
    id: int
    key: str  # a catalog KPI key, or "manual:<id>"
    source: Literal["builtin", "manual"]
    position: int
    visible: bool
    display: Literal["gauge", "digital"]
    label: str | None  # the owner's label; None: the catalog title (title_en / title_de)
    title_en: str
    title_de: str
    target: int | float | None
    scale_min: int | float | None
    scale_max: int | float | None
    unit: UnitOut
    config: dict
    manual_value: int | float | None
    manual_note: str | None
    updated_at: str
    value: KpiValueOut
    hint: BilingualOut | None  # the catalog's one-line hint; None for a manual widget
    defaults: WidgetDefaultsOut


class CatalogItemOut(BaseModel):
    key: str
    title_en: str
    title_de: str
    dashboard_kind: Literal["research", "thesis"]
    display: Literal["gauge", "digital"]
    unit: UnitOut
    hint: BilingualOut


class DashboardOut(BaseModel):
    kind: Literal["research", "thesis"]
    name: str
    today: str  # the day the values were computed for (YYYY-MM-DD)
    widgets: list[WidgetOut]  # every widget in order, hidden ones too (visible false)
    catalog: list[CatalogItemOut]  # built-in KPIs not shown on this dashboard (can be added)
    plan_exists: bool  # the plan has at least one task or milestone (read-only check)


class DashboardsOut(BaseModel):
    dashboards: list[DashboardOut]  # research, then thesis


class ProjectFieldOut(BaseModel):
    key: str
    label: str
    type: Literal["date", "number", "text"]
    value: str | int | float | None  # a date as YYYY-MM-DD, a number, or text; None while empty
    builtin: bool  # built-in fields cannot be deleted
    position: int


class ProjectDataOut(BaseModel):
    fields: list[ProjectFieldOut]
