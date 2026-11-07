"""Response models of the API. The contract is pinned by tests/test_api_contract.py."""
from pydantic import BaseModel



class PaperOut(BaseModel):
    id: int
    filename: str
    pages: int | None
    language: str | None
    is_scanned: bool
    readable: bool
    confidentiality: str
    extracted: bool = False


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


class FieldOut(BaseModel):
    name: str
    label: str
    group: str
    question: str
    value: str | None
    evidence: list[EvidenceOut]


class ClaimOut(BaseModel):
    value: str
    quote: str
    page: int
    verified: bool
    kind: str
    evidence: list[EvidenceOut]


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
