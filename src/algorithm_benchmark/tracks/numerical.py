"""Seeded Random Search and SciPy DE on the same counted scalar oracle."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..errors import BenchmarkError
from ..models.common import Count, InlinePayload, Json, Model, Ref, ResourcePrefix
from ..models.experiment import EvaluationProfile, MetricProfile
from ..models.measurement import MetricDefinition
from ..models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from ..models.problem import (
    CPM, BenchmarkSuite, BenchmarkTrack, ComplexityVector, ConstraintSpec, ObjectiveSpec, ProblemClass,
    ProblemDefinition, ProblemInstance, SuiteMember, VariableSpec,
)
from ..models.solution import ConstraintResult, ObjectiveValue, ValidationResult
from ..oracles import CountedOracle, EvaluationLimit
from ..ports import AdapterResult, RunContext
from ..registry import AdapterBinding, Catalog
from ._result import delivered
from .ioh_provider import BOX, FUNCTIONS, IOH_VERSION, BBOBInput, BBOBOracle, RealVector, bbob_input

FORMULATION = Ref(id="bbob-boxed", version="1")
NUMPY_VERSION = "2.5.5"
SCIPY_VERSION = "1.18.1"


class RandomSearchParameters(Model):
    """Uniform and independent sampling is the fixed baseline policy."""


class DEParameters(Model):
    population_size: Annotated[int, Field(ge=5, le=10000)] = 10
    strategy: Literal["best1bin", "rand1bin"] = "best1bin"
    mutation: Annotated[float, Field(gt=0, lt=2)] = 0.8
    recombination: Annotated[float, Field(ge=0, le=1)] = 0.7
    max_generations: Count | None = None


class BBOBEvaluator:
    def validate_and_score(self, cpm: CPM, decisions: BaseModel, profile: EvaluationProfile) -> ValidationResult:
        vector = RealVector.model_validate(decisions).x
        data = bbob_input(cpm)
        if len(vector) != data.dimension:
            return ValidationResult(feasibility="unknown", evidence="BBOB decision dimension disagrees with the instance")
        violation = max(max(data.lower - x, x - data.upper, 0.0) for x in vector)
        constraint = ConstraintResult(
            key="box", unit="dimensionless", outcome="violated" if violation else "satisfied", violation=violation,
        )
        if violation:
            return ValidationResult(feasibility="infeasible", constraint_results=(constraint,))
        # A separate native instance preserves the official function and leaves the search state untouched.
        value, = BBOBOracle(cpm).evaluate(vector)
        return ValidationResult(
            feasibility="feasible",
            objectives=(ObjectiveValue(key="bbob_value", value=value, unit="dimensionless"),),
            constraint_results=(constraint,),
        )


@dataclass
class Search:
    bounds: tuple[tuple[float, float], ...]
    oracle: CountedOracle
    best: tuple[float, ...] | None = None
    value: float | None = None
    best_position: ResourcePrefix | None = None
    cpm: CPM | None = None

    def evaluate(self, point, context: RunContext) -> float:
        vector = tuple(float(x) for x in point)
        value, = self.oracle.evaluate(vector)
        if self.value is None or value < self.value:
            self.best = vector
            self.value = float(value)
            self.best_position = ResourcePrefix(
                elapsed_ns=context.elapsed_ns(), objective_evaluations=self.oracle.evaluations,
            )
            if context.publish is not None and self.cpm is not None and context.timely(self.best_position.elapsed_ns):
                context.publish(delivered(
                    self.cpm, context, {"x": list(vector)}, self.best_position, {"search_objective": self.value},
                    partial=True, suffix=f"eval-{self.oracle.evaluations}",
                ))
        return float(value)


@dataclass(frozen=True)
class SearchOutcome:
    search: Search
    diagnostics: dict[str, Json]
    generations: int | None = None


def _search(cpm: CPM, context: RunContext) -> Search:
    data = bbob_input(cpm)
    if context.budget.axis != "objective_evaluations" or not isinstance(context.oracle, CountedOracle):
        raise BenchmarkError("BBOB search requires an injected, evaluation-budgeted oracle")
    return Search(bounds=((data.lower, data.upper),) * data.dimension, oracle=context.oracle, cpm=cpm)


def _normalize(outcome: SearchOutcome, cpm: CPM, context: RunContext) -> AdapterResult:
    search = outcome.search
    if search.best is None or search.best_position is None:
        raise BenchmarkError("Numerical method terminated without an evaluated incumbent")
    native_count = search.oracle.provider_evaluations
    if native_count is not None and native_count != search.oracle.evaluations:
        raise BenchmarkError("Canonical and IOH evaluation counts disagree")
    diagnostics = {
        **outcome.diagnostics, "provider_evaluations": native_count,
        "search_objective": search.value, "best_evaluation": search.best_position.objective_evaluations,
    }
    batch = delivered(
        cpm, context, RealVector(x=search.best).model_dump(mode="json"), search.best_position, diagnostics,
        checkpoint=ResourcePrefix(
            elapsed_ns=context.elapsed_ns(), objective_evaluations=search.oracle.evaluations,
            iterations=outcome.generations,
        ),
    )
    return AdapterResult(
        termination_reason="budget_exhausted" if search.oracle.remaining == 0 else "completed",
        batch=batch, iterations=outcome.generations, diagnostics=diagnostics,
    )


class _NumericalResult:
    def normalize(self, outcome: SearchOutcome, cpm: CPM, context: RunContext) -> AdapterResult:
        return _normalize(outcome, cpm, context)


class RandomSearchAdapter(_NumericalResult):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> Search:
        RandomSearchParameters.model_validate(parameters)
        return _search(cpm, context)

    def execute(self, prepared: Search, context: RunContext) -> SearchOutcome:
        from numpy.random import Generator, PCG64

        rng = Generator(PCG64(int(context.seed_decimal)))
        lows, highs = zip(*prepared.bounds, strict=True)
        while prepared.oracle.remaining:
            prepared.evaluate(rng.uniform(lows, highs), context)
        return SearchOutcome(prepared, {"status": "evaluation_limit", "rng": "numpy.PCG64"})


class DifferentialEvolutionAdapter(_NumericalResult):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> tuple[Search, DEParameters]:
        return _search(cpm, context), DEParameters.model_validate(parameters)

    def execute(self, prepared: tuple[Search, DEParameters], context: RunContext) -> SearchOutcome:
        from numpy.random import Generator, PCG64
        from scipy.optimize import differential_evolution

        search, params = prepared
        rng = Generator(PCG64(int(context.seed_decimal)))
        effective_size = params.population_size
        lows, highs = zip(*search.bounds, strict=True)
        population = rng.uniform(lows, highs, size=(effective_size, len(search.bounds)))
        calls_after_init = max(0, search.oracle.remaining - effective_size)
        generations = (calls_after_init + effective_size - 1) // effective_size
        if params.max_generations is not None:
            generations = min(generations, params.max_generations)

        completed = 0

        def on_generation(intermediate_result) -> bool:
            nonlocal completed
            completed = intermediate_result.nit
            return False

        scipy_nfev = None
        scipy_message = None
        result = None
        try:
            result = differential_evolution(
                lambda vector: search.evaluate(vector, context), search.bounds,
                init=population, strategy=params.strategy, mutation=params.mutation,
                recombination=params.recombination, maxiter=generations, rng=rng,
                callback=on_generation, tol=0, atol=0, workers=1,
                updating="immediate", polish=False, vectorized=False,
            )
            scipy_nfev = int(result.nfev)
            scipy_message = str(result.message)
            completed = int(result.nit)
            if scipy_nfev != search.oracle.evaluations:
                raise BenchmarkError("SciPy and canonical evaluation counts disagree")
        except EvaluationLimit:
            # This also handles caps smaller than the minimum SciPy initialization population.
            pass
        status = "evaluation_limit"
        if result is not None and search.oracle.remaining:
            status = "converged" if result.success else "generation_limit"
        return SearchOutcome(
            search, {
                "status": status, "scipy_nfev": scipy_nfev, "scipy_message": scipy_message,
                "effective_population_size": effective_size, "strategy": params.strategy, "rng": "numpy.PCG64",
            }, completed,
        )


def register_numerical(catalog: Catalog) -> None:
    problem_class = ProblemClass(
        id="continuous-black-box", version="1", name="Continuous black-box optimization",
        category="continuous", description="Optimize a bounded real vector through a declared oracle.",
    )
    definition = ProblemDefinition(
        id=FORMULATION.id, version=FORMULATION.version, class_ref=problem_class.ref,
        description="Single-objective IOH BBOB on the declared hard box.",
        instance_schema_ref=Ref(id="bbob-provider-address", version="1"),
        decision_schema_ref=Ref(id="bbob-real-vector", version="1"),
        evaluator_ref=Ref(id="bbob-independent-evaluator", version="1"),
        variables=(VariableSpec(key="x", domain="real", lower=BOX[0], upper=BOX[1], unit="dimensionless"),),
        objectives=(ObjectiveSpec(key="bbob_value", sense="min", unit="dimensionless", evaluator_key="ioh_value"),),
        constraints=(ConstraintSpec(key="box", kind="bound", hardness="hard", unit="dimensionless", evaluator_key="box"),),
    )
    assessment = EvaluationProfile(id="bbob-audit", version="1", evaluator_ref=definition.evaluator_ref)
    metric = MetricDefinition(
        id="bbob-audited-value", version="1", scope="solution", unit="dimensionless", sense="min",
        formula="IOH BBOB objective recomputed after checking dimension and domain.", applicable_formulations=(FORMULATION,),
    )
    metrics = MetricProfile(id="bbob-metrics", version="1", metric_refs=(metric.ref,))
    track = BenchmarkTrack(
        id="bbob-counted-box", version="1", formulation_refs=(FORMULATION,), budget_axis="objective_evaluations",
        evaluation_profile_ref=assessment.ref, metric_profile_ref=metrics.ref,
    )
    members = []
    for function_id in FUNCTIONS:
        for dimension in (2, 5):
            address = BBOBInput(function_id=function_id, dimension=dimension)
            instance = ProblemInstance(
                id=f"bbob-f{function_id}-d{dimension}-i1", version="1", definition_ref=FORMULATION,
                input=InlinePayload(value=address.model_dump(mode="json")), features=("box", "scalar-oracle"),
                complexity=ComplexityVector(
                    decision_variables=dimension, hard_constraint_families=1, soft_constraint_families=0, objectives=1,
                ),
                unit="dimensionless",
                provenance={"source": "IOHexperimenter", "suite": "BBOB", "function_name": FUNCTIONS[function_id]},
            )
            catalog.instances.register(instance)
            members.append(SuiteMember(instance_ref=instance.ref, split="test", stratum=f"f{function_id}", track_refs=(track.ref,)))
    catalog.classes.register(problem_class)
    catalog.formulations.register(definition)
    catalog.tracks.register(track)
    catalog.suites.register(BenchmarkSuite(
        id="bbob-phase3", version="1", description="Declared Phase 3 subset of boxed IOH BBOB.", members=tuple(members),
    ))
    catalog.instance_schemas.register(definition.instance_schema_ref, BBOBInput)
    catalog.decision_schemas.register(definition.decision_schema_ref, RealVector)
    catalog.oracles.register(FORMULATION, BBOBOracle)
    catalog.evaluators.register(definition.evaluator_ref, BBOBEvaluator())
    catalog.evaluation_profiles.register(assessment)
    catalog.metric_profiles.register(metrics)
    catalog.metrics.register(metric)
    for method_id, family, name, adapter, params, implementation, specific in (
        ("random-search", "random", "Uniform Random Search", RandomSearchAdapter(), RandomSearchParameters,
         {"ioh": IOH_VERSION, "numpy": NUMPY_VERSION}, ()),
        ("differential-evolution", "evolutionary", "Differential Evolution", DifferentialEvolutionAdapter(), DEParameters,
         {"ioh": IOH_VERSION, "scipy": SCIPY_VERSION, "numpy": NUMPY_VERSION}, ("scipy_nfev", "scipy_message", "effective_population_size", "strategy")),
    ):
        identity = AlgorithmDefinition(id=method_id, version="1", family=family, name=name)
        algorithm = AlgorithmVersion(
            id=method_id, version="1", family=family, definition_ref=identity.ref,
            adapter_ref=Ref(id=f"{method_id}-adapter", version="1"),
            parameter_schema_ref=Ref(id=f"{method_id}-parameters", version="1"),
            capabilities=AlgorithmCapabilities(
                formulation_refs=(FORMULATION,), outputs=("final",), objective_modes=("single",),
                constraint_modes=("bounded-real",), budget_axes=("objective_evaluations",), determinism="stochastic",
                optional_diagnostics=("status", "provider_evaluations", "search_objective", "best_evaluation", "rng", *specific),
            ),
            implementation={"engine_versions": implementation},
        )
        catalog.algorithm_definitions.register(identity)
        catalog.algorithms.register(algorithm)
        catalog.adapters.register(algorithm.adapter_ref, AdapterBinding(adapter))
        catalog.parameter_schemas.register(algorithm.parameter_schema_ref, params)
