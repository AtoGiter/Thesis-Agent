"""Shape of one paper's extraction record. Every claim carries a quote and a page."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SECTORS: tuple[str, ...] = ("same sector", "analogous process industry", "building/other")


class Evidence(BaseModel):
    """One passage of the paper that a claim rests on (verified by code)."""
    model_config = ConfigDict(extra="ignore")

    quote: str
    page: int = Field(ge=1)  # 1-based


class Claim(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: str
    quote: str  # main passage (same as evidence[0] when evidence is present)
    page: int = Field(ge=1)  # 1-based
    verified: bool = False
    kind: Literal["author-stated", "agent-inferred"] = "author-stated"
    evidence: list[Evidence] = Field(default_factory=list)  # every verified supporting passage, main one first


class ExtractionRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fields: dict[str, Claim | None] = Field(default_factory=dict)
    limitations: list[Claim] = Field(default_factory=list)
    sector: str | None = None
    stats: dict[str, int] = Field(default_factory=dict)

    @classmethod
    def empty(cls, field_names: list[str]) -> "ExtractionRecord":
        return cls(fields={name: None for name in field_names})
