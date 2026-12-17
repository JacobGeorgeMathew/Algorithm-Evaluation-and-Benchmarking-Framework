from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from .models.common import ArtifactRef, Budget, Definition, Ref
from .models.experiment import EvaluationProfile, ExperimentConfig, Plan, RunEvent
from .models.problem import CPM
from .models.solution import CandidateBatch, ValidationResult


@dataclass(frozen=True)
class RunContext:
    run_id: str
    budget: Budget
    seed_decimal: str
    elapsed_ns: Callable[[], int]


class AlgorithmAdapter[PreparedT, OutcomeT](Protocol):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> PreparedT: ...
    def execute(self, prepared: PreparedT, context: RunContext) -> OutcomeT: ...
    def normalize(self, outcome: OutcomeT, cpm: CPM, context: RunContext) -> CandidateBatch: ...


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
