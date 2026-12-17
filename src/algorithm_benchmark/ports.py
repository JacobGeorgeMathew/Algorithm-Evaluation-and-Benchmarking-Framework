from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field

from .models.common import ArtifactRef, Budget, Count, Definition, Json, Model, Ref, Text
from .models.experiment import EvaluationProfile, ExperimentConfig, Plan, RunEvent, TerminationReason
from .models.problem import CPM
from .models.pipeline import StageExchange, StageExecution
from .models.solution import CandidateBatch, ValidationResult


@dataclass(frozen=True)
class RunContext:
    run_id: str
    budget: Budget
    seed_decimal: str
    elapsed_ns: Callable[[], int]
    oracle: ObjectiveOracle | None = None
    wall_limit_ns: int | None = None
    publish: Callable[[CandidateBatch], None] | None = None
    inputs: dict[str, BaseModel] | None = None
    stage_event: Callable[[StageExecution | StageExchange], None] | None = None
    refine: Callable[[Json, CandidateBatch], Json | None] | None = None
    refine_every: int = 1

    def remaining_wall_ns(self) -> int:
        if self.budget.axis != "wall_time_ns":
            raise ValueError("A wall-clock budget is required")
        limit = self.budget.limit if self.wall_limit_ns is None else self.wall_limit_ns
        return max(0, limit - self.elapsed_ns())

    def timely(self, elapsed_ns: int) -> bool:
        limit = self.wall_limit_ns
        if limit is None and self.budget.axis == "wall_time_ns":
            limit = self.budget.limit
        return limit is None or elapsed_ns <= limit


class AdapterResult(Model):
    """Canonical method outcome, including native diagnostics without a candidate."""

    termination_reason: TerminationReason
    batch: CandidateBatch | None = None
    iterations: Count | None = None
    diagnostics: dict[str, Json] = Field(default_factory=dict)
    details: Text | None = None
    handoffs: dict[str, Json] = Field(default_factory=dict)


class AlgorithmAdapter[PreparedT, OutcomeT](Protocol):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> PreparedT: ...
    def execute(self, prepared: PreparedT, context: RunContext) -> OutcomeT: ...
    def normalize(self, outcome: OutcomeT, cpm: CPM, context: RunContext) -> AdapterResult: ...


class Evaluator(Protocol):
    def validate_and_score(self, cpm: CPM, decisions: BaseModel, profile: EvaluationProfile) -> ValidationResult: ...


class ObjectiveOracle(Protocol):
    def evaluate(self, decisions: object) -> tuple[int | float, ...]: ...


class RunEventSink(Protocol):
    def emit(self, event: RunEvent) -> None: ...


class ProblemResolver(Protocol):
    def resolve(self, instance_ref: Ref) -> CPM: ...


class ArtifactReader(Protocol):
    def read(self, reference: ArtifactRef) -> bytes: ...


class ExperimentRepository(Protocol):
    def save_plan(self, plan: Plan, definitions: tuple[tuple[str, Definition], ...]) -> None: ...
    def load_config(self, experiment_id: str) -> ExperimentConfig: ...
