"""Shape of one paper's extraction record. Every claim carries a quote and a page."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FIELD_NAMES: tuple[str, ...] = (
    "formulation",
    "objective",
    "solver",
    "horizon_and_timestep",
    "forecasting",
    "system_assets",
    "setting_and_sector",
    "process_constraints",
    "fuels_and_emissions",
    "metrics_and_definitions",
    "economics",
    "validation_and_baseline",
)
SECTORS: tuple[str, ...] = ("same sector", "analogous process industry", "building/other")


class Claim(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: str
    quote: str
    page: int = Field(ge=1)  # 1-based
    verified: bool = False
    kind: Literal["author-stated", "agent-inferred"] = "author-stated"


class ExtractionRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fields: dict[str, Claim | None] = Field(default_factory=dict)
    limitations: list[Claim] = Field(default_factory=list)
    sector: str | None = None
    stats: dict[str, int] = Field(default_factory=dict)

    def model_post_init(self, _context) -> None:
        for name in FIELD_NAMES:
            self.fields.setdefault(name, None)

    @classmethod
    def empty(cls) -> "ExtractionRecord":
        return cls()
