from itertools import count

import pytest
from pydantic import ValidationError

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.models.common import Budget, Ref
from algorithm_benchmark.oracles import CountedOracle, EvaluationLimit
from algorithm_benchmark.ports import RunContext
from algorithm_benchmark.serialization import canonical_json, decode_model
from algorithm_benchmark.tracks.ioh_provider import BBOBInput, BBOBOracle, RealVector
from algorithm_benchmark.tracks.numerical import (
    BBOBEvaluator, DEParameters, DifferentialEvolutionAdapter, RandomSearchAdapter, RandomSearchParameters,
)

ioh = pytest.importorskip("ioh")
pytest.importorskip("scipy")


@pytest.fixture
def sphere():
    return local_catalog().resolve(Ref(id="bbob-f1-d2-i1", version="1"))


def run_search(cpm, adapter, params, *, seed="1234", limit=37, provider=None):
    oracle = CountedOracle(provider or BBOBOracle(cpm), limit)
    context = RunContext("run-numeric-test", Budget(axis="objective_evaluations", limit=limit), seed, count().__next__, oracle)
    outcome = adapter.execute(adapter.prepare(cpm, params, context), context)
    return adapter.normalize(outcome, cpm, context), oracle


@pytest.mark.parametrize(("adapter", "params"), [
    (RandomSearchAdapter(), RandomSearchParameters()),
    (DifferentialEvolutionAdapter(), DEParameters(population_size=7, strategy="rand1bin")),
])
def test_reproducible_seeded_search_and_independent_audit(sphere, adapter, params):
    first, oracle = run_search(sphere, adapter, params)
    second, _ = run_search(sphere, adapter, params)
    changed, _ = run_search(sphere, adapter, params, seed="1235")
    candidate = first.batch.candidates[0]
    assert candidate.decisions == second.batch.candidates[0].decisions
    assert candidate.decisions != changed.batch.candidates[0].decisions
    assert first.termination_reason == "budget_exhausted"
    assert first.batch.sets[0].checkpoint.objective_evaluations == 37
    assert 1 <= candidate.available_at.objective_evaluations <= 37
    assert oracle.provider_evaluations == oracle.evaluations == 37

    decisions = decode_model(RealVector, canonical_json(candidate.decisions.value))
    catalog = local_catalog()
    profile = catalog.evaluation_profiles.get(Ref(id="bbob-audit", version="1"))
    result = BBOBEvaluator().validate_and_score(sphere, decisions, profile)
    assert result.feasibility == "feasible"
    assert result.objectives[0].value == pytest.approx(first.diagnostics["search_objective"])
    assert oracle.provider_evaluations == 37


@pytest.mark.parametrize("cap", [1, 4, 10, 11, 23])
def test_de_budget_guard_covers_partial_initialization_and_generations(sphere, cap):
    result, meter = run_search(sphere, DifferentialEvolutionAdapter(), DEParameters(), limit=cap)
    assert meter.evaluations == cap
    assert result.batch.candidates
    assert result.termination_reason == "budget_exhausted"
    assert result.iterations == max(0, (cap - 10) // 10)
    if cap in (1, 4, 11, 23):
        assert result.diagnostics["scipy_nfev"] is None
    else:
        assert result.diagnostics["scipy_nfev"] == cap


def test_de_explicit_generation_limit(sphere):
    result, oracle = run_search(sphere, DifferentialEvolutionAdapter(), DEParameters(max_generations=2), limit=101)
    assert oracle.evaluations == 30
    assert result.diagnostics["scipy_nfev"] == 30
    assert result.iterations == 2
    assert result.termination_reason == "completed"
    assert result.diagnostics["status"] == "generation_limit"


def test_ioh_native_logging_preserves_call_count_and_audit_is_independent(sphere):
    native = BBOBOracle(sphere, trace=True)
    result, meter = run_search(sphere, RandomSearchAdapter(), RandomSearchParameters(), limit=7, provider=native)
    log = native.logger.data()["None"][1][2][1][0]
    assert [row["evaluations"] for row in log.values()] == list(range(1, 8))
    assert min(row["current_y"] for row in log.values()) == pytest.approx(result.diagnostics["search_objective"])
    optimum = ioh.get_problem(1, 1, 2, ioh.ProblemClass.BBOB).optimum
    profile = local_catalog().evaluation_profiles.get(Ref(id="bbob-audit", version="1"))
    audited = BBOBEvaluator().validate_and_score(sphere, RealVector(x=tuple(optimum.x)), profile)
    assert audited.objectives[0].value == pytest.approx(optimum.y)
    assert native.evaluations == meter.evaluations == 7
    assert len(native.logger.data()["None"][1][2][1][0]) == 7


def test_pbo_direction_probe_is_independent_of_bbob_track():
    one_max = ioh.get_problem(1, 1, 4, ioh.ProblemClass.PBO)
    trigger = ioh.logger.trigger.Always()
    logger = ioh.logger.Store(
        [trigger], [ioh.logger.property.EVALUATIONS, ioh.logger.property.CURRENTY],
    )
    one_max.attach_logger(logger)
    assert one_max.meta_data.optimization_type == ioh.OptimizationType.MAX
    assert one_max([0] * 4) == 0
    assert one_max([1] * 4) == 4
    trace = logger.data()["None"][1][4][1][0]
    assert [(sample["evaluations"], sample["current_y"]) for sample in trace.values()] == [(1, 0), (2, 4)]
    assert one_max.state.evaluations == 2


def test_invalid_inputs_and_unmetered_adapter_are_rejected(sphere):
    profile = local_catalog().evaluation_profiles.get(Ref(id="bbob-audit", version="1"))
    evaluator = BBOBEvaluator()
    outside = evaluator.validate_and_score(sphere, RealVector(x=(6.0, 2.0)), profile)
    assert outside.feasibility == "infeasible" and outside.constraint_results[0].violation == 1
    assert evaluator.validate_and_score(sphere, RealVector(x=(0.0,)), profile).feasibility == "unknown"
    native = BBOBOracle(sphere)
    with pytest.raises(BenchmarkError, match="dimension or"):
        native.evaluate((0.0, 2.0, 3.0))
    assert native.evaluations == 0
    with pytest.raises(ValidationError):
        BBOBInput(function_id=2, dimension=2)
    with pytest.raises(ValidationError):
        BBOBInput(function_id=True, dimension=2)
    with pytest.raises(ValidationError):
        DEParameters(population_size=4)
    with pytest.raises(ValidationError):
        DEParameters(mutation=2.0)
    with pytest.raises(ValidationError):
        RandomSearchParameters(workers=2)
    context = RunContext("missing-oracle", Budget(axis="objective_evaluations", limit=5), "1", lambda: 0)
    with pytest.raises(BenchmarkError, match="injected"):
        RandomSearchAdapter().prepare(sphere, RandomSearchParameters(), context)


def test_failed_objective_queries_consume_permits_and_never_exceed_cap():
    class FailingProvider:
        def evaluate(self, decisions):
            raise RuntimeError("provider failed")

    meter = CountedOracle(FailingProvider(), 1)
    with pytest.raises(RuntimeError, match="provider failed"):
        meter.evaluate((0.0, 0.0))
    with pytest.raises(EvaluationLimit):
        meter.evaluate((0.0, 0.0))
    assert meter.evaluations == 1
