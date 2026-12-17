"""Small deterministic fixture and a separate canonical evaluator."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from math import isfinite
from pathlib import Path
from time import monotonic_ns
from typing import Literal, Self
from uuid import uuid4

from pydantic import BaseModel, model_validator

from .errors import BenchmarkError
from .evaluation import audit_attempt
from .models.common import ArtifactPayload, InlinePayload, Model, Ref, ResourcePrefix
from .models.experiment import BudgetUsed, EnvironmentManifest, EvaluationProfile, ExecutionProfile, MetricProfile
from .models.measurement import MetricDefinition
from .models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from .models.problem import (
    CPM, BenchmarkSuite, BenchmarkTrack, ComplexityVector, ConstraintSpec, ObjectiveSpec, ProblemClass,
    ProblemDefinition, ProblemInstance, SuiteMember, VariableSpec,
)
from .models.solution import (
    CandidateBatch, ConstraintResult, ObjectiveValue, Solution, SolutionSet, ValidationResult,
)
from .ports import RunContext
from .registry import AdapterBinding, Catalog
from .serialization import canonical_json, decode_model
from .storage.artifacts import ArtifactStore
from .storage.repository import Repository


class BoxInput(Model):
    lower: tuple[float, float]
    upper: tuple[float, float]
    unit: Literal["dimensionless"]

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        if any(lower > upper for lower, upper in zip(self.lower, self.upper, strict=True)):
            raise ValueError("fixture lower bound exceeds upper bound")
        return self


class VectorDecision(Model):
    x: tuple[float, float]
    unit: Literal["dimensionless"]


class FixtureParameters(Model):
    outcome: Literal["feasible", "infeasible"] = "feasible"


class FixtureEvaluator:
    def validate_and_score(self, cpm: CPM, decisions: BaseModel, profile: EvaluationProfile) -> ValidationResult:
        point = VectorDecision.model_validate(decisions)
        data = decode_model(BoxInput, canonical_json(cpm.instance.input.value))
        violations = (
            max(0.0, lower - value, value - upper)
            for value, lower, upper in zip(point.x, data.lower, data.upper, strict=True)
        )
        reports = tuple(
            ConstraintResult(
                key="box", subject=f"x{index}", outcome="violated" if violation else "satisfied",
                violation=violation, unit=data.unit,
            )
            for index, violation in enumerate(violations)
        )
        quality = sum(value * value for value in point.x)
        objectives = (ObjectiveValue(key="squared_norm", value=quality, unit=data.unit),) if isfinite(quality) else ()
        return ValidationResult(
            feasibility="infeasible" if any(report.violation for report in reports) else "feasible",
            objectives=objectives,
            constraint_results=reports,
        )


class FixtureAdapter:
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> FixtureParameters:
        return FixtureParameters.model_validate(parameters)

    def execute(self, prepared: FixtureParameters, context: RunContext) -> VectorDecision:
        x = (0.0, 0.0) if prepared.outcome == "feasible" else (2.0, 0.0)
        return VectorDecision(x=x, unit="dimensionless")

    def normalize(self, outcome: VectorDecision, cpm: CPM, context: RunContext) -> CandidateBatch:
        checkpoint = ResourcePrefix(elapsed_ns=context.elapsed_ns(), objective_evaluations=0)
        solution = Solution(
            solution_id=f"{context.run_id}-solution", run_id=context.run_id,
            class_ref=cpm.problem_class.ref, definition_ref=cpm.problem_definition.ref,
            instance_ref=cpm.instance.ref, decision_schema_ref=cpm.problem_definition.decision_schema_ref,
            decisions=InlinePayload(value=outcome.model_dump(mode="json")), available_at=checkpoint,
            reported_diagnostics={"claimed_objective": -999.0},
        )
        group = SolutionSet(
            set_id=f"{context.run_id}-final", run_id=context.run_id,
            role="final", solution_ids=(solution.solution_id,), checkpoint=checkpoint,
        )
        return CandidateBatch(candidates=(solution,), sets=(group,))


def _ref(id: str) -> Ref:
    return Ref(id=id, version="1")


def fixture_catalog(artifacts: ArtifactStore | None = None) -> Catalog:
    catalog = Catalog(artifacts=artifacts)
    problem_class = ProblemClass(
        id="bounded-real", version="1", name="Bounded continuous optimization", category="continuous",
        description="Choose a real vector in a declared box.",
    )
    formulation = ProblemDefinition(
        id="fixture-sphere", version="1", class_ref=problem_class.ref, description="Two-dimensional box-constrained sphere.",
        instance_schema_ref=_ref("fixture-box"), decision_schema_ref=_ref("fixture-vector"),
        evaluator_ref=_ref("fixture-sphere-audit"),
        variables=(VariableSpec(key="x", domain="real", size=2, lower=-1.0, upper=1.0, unit="dimensionless"),),
        objectives=(ObjectiveSpec(key="squared_norm", sense="min", unit="dimensionless", evaluator_key="squared_norm"),),
        constraints=(ConstraintSpec(key="box", kind="bound", hardness="hard", unit="dimensionless", evaluator_key="box"),),
    )
    instance = ProblemInstance(
        id="fixture-box-2", version="1", definition_ref=formulation.ref,
        input=InlinePayload(value={"lower": [-1.0, -1.0], "upper": [1.0, 1.0], "unit": "dimensionless"}),
        features=("axis-aligned-box",), unit="dimensionless",
        complexity=ComplexityVector(decision_variables=2, hard_constraint_families=1, soft_constraint_families=0, objectives=1),
        provenance={"source": "phase-2-synthetic-fixture"},
    )
    audit = EvaluationProfile(id="fixture-audit", version="1", evaluator_ref=formulation.evaluator_ref)
    metric = MetricDefinition(
        id="fixture-quality", version="1", scope="solution", unit="dimensionless", sense="min",
        formula="Sum of squared coordinates after independent decision validation.",
        applicable_formulations=(formulation.ref,), requires=("audited_squared_norm",),
    )
    metric_profile = MetricProfile(id="fixture-metrics", version="1", metric_refs=(metric.ref,))
    track = BenchmarkTrack(
        id="fixture-counted", version="1", formulation_refs=(formulation.ref,),
        budget_axis="objective_evaluations", evaluation_profile_ref=audit.ref, metric_profile_ref=metric_profile.ref,
    )
    suite = BenchmarkSuite(
        id="fixture-suite", version="1", description="Phase 2 schema and persistence fixture.",
        members=(SuiteMember(instance_ref=instance.ref, split="test", stratum="fixture", track_refs=(track.ref,)),),
    )
    algorithm_definition = AlgorithmDefinition(
        id="fixture-candidate", version="1", name="Fixed fixture candidate", family="fixture",
    )
    algorithm = AlgorithmVersion(
        id="fixture-candidate", version="1", family="fixture", definition_ref=algorithm_definition.ref,
        adapter_ref=_ref("fixture-adapter"), parameter_schema_ref=_ref("fixture-parameters"),
        capabilities=AlgorithmCapabilities(
            formulation_refs=(formulation.ref,), outputs=("final",), objective_modes=("single",),
            constraint_modes=("fixture-box",), budget_axes=("objective_evaluations",),
            determinism="deterministic", optional_diagnostics=("claimed_objective",),
        ),
        implementation={"distribution": "algorithm-benchmarking", "version": "0.2.0"},
    )
    catalog.instance_schemas.register(formulation.instance_schema_ref, BoxInput)
    catalog.decision_schemas.register(formulation.decision_schema_ref, VectorDecision)
    catalog.evaluators.register(formulation.evaluator_ref, FixtureEvaluator())
    catalog.adapters.register(algorithm.adapter_ref, AdapterBinding(FixtureAdapter()))
    catalog.parameter_schemas.register(algorithm.parameter_schema_ref, FixtureParameters)
    catalog.classes.register(problem_class)
    catalog.formulations.register(formulation)
    catalog.instances.register(instance)
    catalog.suites.register(suite)
    catalog.tracks.register(track)
    catalog.evaluation_profiles.register(audit)
    catalog.metrics.register(metric)
    catalog.metric_profiles.register(metric_profile)
    catalog.algorithm_definitions.register(algorithm_definition)
    catalog.algorithms.register(algorithm)
    catalog.execution_profiles.register(ExecutionProfile(id="fixture-local", version="1", workers=1, threads=1))
    return catalog


@contextmanager
def fixture_ownership(database_path: Path) -> Iterator[None]:
    """An OS-held lock proves a previous local fixture process has released ownership."""
    try:
        import fcntl
    except ImportError as exc:
        raise BenchmarkError("The local fixture runner currently requires POSIX file locking") from exc
    lock_path = database_path.with_name(database_path.name + ".fixture.lock")
    with lock_path.open("a+b") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BenchmarkError("Another fixture process owns this database") from exc
        yield


def run_fixture(
    repository: Repository, catalog: Catalog, store: ArtifactStore, experiment_id: str, environment: EnvironmentManifest,
    *, after_checkpoint: Callable[[], None] | None = None,
) -> str:
    config = repository.load_config(experiment_id)
    if (config.method.kind, config.method.id, config.method.version) != ("algorithm", "fixture-candidate", "1"):
        raise BenchmarkError("fixture-run only executes the registered Phase 2 fixture")
    owner = f"fixture-owner-{uuid4().hex}"
    with fixture_ownership(repository.database.path):
        for attempt in repository.list_attempts(experiment_id):
            if attempt.execution_state != "terminal":
                if not attempt.owner_id.startswith("fixture-owner-"):
                    raise BenchmarkError("Active attempt is owned by a different runner")
                repository.recover_interrupted(experiment_id, attempt.owner_id)
        attempts = repository.list_attempts(experiment_id)
        for attempt in attempts:
            if attempt.audit_state != "complete":
                audit_attempt(catalog, repository, store, attempt.run_id)
        if attempts and attempts[-1].termination_reason == "completed":
            return attempts[-1].run_id

        cpm = catalog.resolve(config.instance_ref)
        algorithm = catalog.algorithms.get(_ref("fixture-candidate"))
        adapter = catalog.adapters.get(algorithm.adapter_ref).adapter
        parameters = decode_model(FixtureParameters, canonical_json(config.parameters))
        run = repository.create_attempt(experiment_id, owner, environment)
        repository.start_attempt(run.run_id, owner)
        start = monotonic_ns()
        context = RunContext(run.run_id, config.budget, config.seed.named_streams["algorithm"], lambda: monotonic_ns() - start)
        try:
            outcome = adapter.execute(adapter.prepare(cpm, parameters, context), context)
            batch = adapter.normalize(outcome, cpm, context)
            candidate = batch.candidates[0]
            reference = store.put_bytes(canonical_json(candidate.decisions.value), "application/json")
            artifact_candidate = candidate.model_copy(update={"decisions": ArtifactPayload(artifact=reference)})
            repository.record_checkpoint(
                run.run_id, owner, CandidateBatch(candidates=(artifact_candidate,), sets=batch.sets),
            )
            if after_checkpoint is not None:
                after_checkpoint()
        except Exception as exc:
            repository.finish_attempt(
                run.run_id, owner, "error", BudgetUsed(wall_time_ns=context.elapsed_ns(), objective_evaluations=0),
                details=str(exc) or type(exc).__name__,
            )
            raise
        repository.finish_attempt(
            run.run_id, owner, "completed", BudgetUsed(wall_time_ns=context.elapsed_ns(), objective_evaluations=0),
        )
        audit_attempt(catalog, repository, store, run.run_id)
        return run.run_id
