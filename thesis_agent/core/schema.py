"""Shape of one paper's extraction record. Every claim carries a quote and a page."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FIELD_NAMES: tuple[str, ...] = (
    "contribution",
    "methodology",
    "main_results",
    "outlook_and_future_work",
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

    def model_post_init(self, _context) -> None:
        for name in FIELD_NAMES:
            self.fields.setdefault(name, None)

    @classmethod
    def empty(cls) -> "ExtractionRecord":
        return cls()


# One distinct question per field. The prompt and the review page both use these, so the page can show
# exactly which question each answer responds to.
FIELD_QUESTIONS: dict[str, str] = {
    "contribution": "What is new in this paper? What do the authors say they contribute that earlier work did not?",
    "methodology": "What is the main mathematical and physical approach? Name the model equations, the physical "
                   "balances or laws (e.g. energy balance, heat transfer), and how the control or optimization problem is built from them.",
    "main_results": "What did the authors find? Give the key numerical results with units (percent savings, kWh, EUR, temperatures, error values, number of switching operations), taken from the results and conclusion sections.",
    "outlook_and_future_work": "What do the authors propose as future work, open problems or next steps?",
    "formulation": "What type of optimization problem is it (LP, MILP, QP, nonlinear, stochastic...) and what are its decision variables?",
    "objective": "What exactly is minimized or maximized (cost, energy, emissions, peak load, switching)?",
    "solver": "Which named solver or software package solves the problem (e.g. Gurobi, CPLEX, HiGHS, CasADi, IPOPT)? "
              "Answer null if no solver or software is named.",
    "horizon_and_timestep": "What are the prediction/control horizon length and the time step or sampling time?",
    "forecasting": "How are demand, prices, weather or production predicted, and with what method or data source?",
    "system_assets": "Which physical equipment is modeled (heat pumps, storage, PV, kilns, chillers, boilers, batteries)?",
    "setting_and_sector": "In which plant, building or industry is it applied or tested?",
    "process_constraints": "Which physical or operational limits are imposed (temperatures, capacities, ramp rates, schedules, comfort bands)?",
    "fuels_and_emissions": "Which energy carriers and fuels are considered, and how is CO2 or primary energy counted?",
    "metrics_and_definitions": "Which performance indicators are defined, and how are they calculated?",
    "economics": "Which tariffs, prices, costs, investments or monetary savings are reported?",
    "validation_and_baseline": "How was it validated (simulation, experiment, field test) and against which baseline?",
}
