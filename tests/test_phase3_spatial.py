from itertools import product

import pytest
from pydantic import ValidationError

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.models.common import Budget, InlinePayload, Ref
from algorithm_benchmark.ports import RunContext
from algorithm_benchmark.serialization import canonical_json, decode_model
from algorithm_benchmark.tracks.spatial import BottomLeftAdapter, BottomLeftParameters, CPSATAdapter, CPSATParameters
from algorithm_benchmark.tracks.strip import Placement, StripDecision, StripEvaluator, StripInput, strip_input

pytest.importorskip("ortools")


def problem(instance_id="strip-fixture-a"):
    return local_catalog().resolve(Ref(id=instance_id, version="1"))


def run_placement(cpm, adapter, params, *, limit=2_000_000_000, elapsed=lambda: 0, seed="111"):
    context = RunContext("strip-test-run", Budget(axis="wall_time_ns", limit=limit), seed, elapsed)
    outcome = adapter.execute(adapter.prepare(cpm, params, context), context)
    return adapter.normalize(outcome, cpm, context)


def evaluate(cpm, solution):
    profile = local_catalog().evaluation_profiles.get(Ref(id="strip-audit", version="1"))
    return StripEvaluator().validate_and_score(cpm, solution, profile)


def candidate(result):
    return decode_model(StripDecision, canonical_json(result.batch.candidates[0].decisions.value))


def count_grid_optimum(data):
    for height in range(data.height_cap + 1):
        domains = [
            list(product(range(data.width - r.w + 1), range(height - r.h + 1))) for r in data.items
        ]
        for coordinates in product(*domains):
            occupied = set()
            for (x, y), rect in zip(coordinates, data.items, strict=True):
                cells = set(product(range(x, x + rect.w), range(y, y + rect.h)))
                if occupied & cells:
                    break
                occupied.update(cells)
            else:
                return height
    return None


@pytest.mark.parametrize("instance_id", ["strip-fixture-a", "strip-shared-row"])
def test_both_methods_match_known_small_optimum_and_canonical_contract(instance_id):
    cpm = problem(instance_id)
    optimum = count_grid_optimum(strip_input(cpm))
    assert optimum == cpm.instance.references[0].value.value == 3
    for adapter, params in ((BottomLeftAdapter(), BottomLeftParameters()), (CPSATAdapter(), CPSATParameters())):
        result = run_placement(cpm, adapter, params)
        repeated = run_placement(cpm, adapter, params)
        assert candidate(result) == candidate(repeated)
        assert result.termination_reason == "completed"
        assert result.batch.candidates[0].decision_schema_ref == cpm.problem_definition.decision_schema_ref
        audit = evaluate(cpm, candidate(result))
        assert audit.feasibility == "feasible"
        assert audit.objectives[0].value == optimum
        assert all(constraint.violation == 0 for constraint in audit.constraint_results)
        if isinstance(adapter, CPSATAdapter):
            assert result.diagnostics["native_status"] == "OPTIMAL"
            assert result.diagnostics["proof_within_deadline"]
            assert result.diagnostics["best_bound"] == optimum
            assert result.diagnostics["relative_gap"] == 0


def test_bottom_left_tie_break_and_contact_convention():
    cpm = problem("strip-shared-row")
    result = run_placement(cpm, BottomLeftAdapter(), BottomLeftParameters(order="input"))
    assert candidate(result).placements == (
        Placement(id="a", x=0, y=0), Placement(id="b", x=3, y=0), Placement(id="c", x=0, y=2),
    )
    assert evaluate(cpm, candidate(result)).feasibility == "feasible"


def test_infeasibility_and_constructive_failure_are_distinct():
    cpm = problem("strip-overfull")
    assert count_grid_optimum(strip_input(cpm)) is None
    construct = run_placement(cpm, BottomLeftAdapter(), BottomLeftParameters())
    assert construct.diagnostics["status"] == "blocked"
    assert construct.batch.sets[0].role == "incumbent"
    audit = evaluate(cpm, candidate(construct))
    assert audit.feasibility == "infeasible"
    assert not audit.objectives
    assert audit.constraint_results[0].violation == 1
    solve = run_placement(cpm, CPSATAdapter(), CPSATParameters())
    assert solve.diagnostics["native_status"] == "INFEASIBLE"
    assert solve.diagnostics["proof_within_deadline"]
    assert solve.batch is None


def test_solver_uses_a_valid_model_for_an_item_that_cannot_fit():
    cpm = problem()
    data = strip_input(cpm).model_dump(mode="json")
    data["items"][0]["w"] = data["width"] + 1
    oversized = cpm.model_copy(update={"instance": cpm.instance.model_copy(update={"input": InlinePayload(value=data)})})
    result = run_placement(oversized, CPSATAdapter(), CPSATParameters())
    assert result.diagnostics["native_status"] == "INFEASIBLE"


def test_independent_audit_rejects_boundary_overlap_and_duplicate_coverage():
    cpm = problem()
    decision = StripDecision(placements=(
        Placement(id="a", x=-1, y=0), Placement(id="a", x=0, y=0),
        Placement(id="b", x=1, y=1), Placement(id="extra", x=0, y=0),
    ))
    audit = evaluate(cpm, decision)
    assert audit.feasibility == "infeasible"
    assert {result.key: result.violation for result in audit.constraint_results} == {
        "all_placed": 2, "boundary": 1, "non_overlap": 3,
    }
    assert not audit.objectives


@pytest.mark.parametrize("modification", [
    {"rotation": "free"}, {"width": 0}, {"width": 1.5}, {"items": ()},
])
def test_strip_input_rejects_unsupported_geometry(modification):
    payload = {"width": 5, "height_cap": 5, "items": ({"id": "a", "w": 2, "h": 1},)} | modification
    with pytest.raises(ValidationError):
        StripInput.model_validate(payload)


def test_parameter_validation():
    with pytest.raises(ValidationError):
        BottomLeftParameters(order="random")
    with pytest.raises(ValidationError):
        CPSATParameters(workers=4)
    with pytest.raises(ValidationError):
        CPSATParameters(workers=True)
    with pytest.raises(ValidationError):
        CPSATParameters(max_deterministic_time=0)


def test_both_methods_honor_expired_deadline_before_search():
    cpm = problem()
    for adapter, params in ((BottomLeftAdapter(), BottomLeftParameters()), (CPSATAdapter(), CPSATParameters())):
        result = run_placement(cpm, adapter, params, limit=8, elapsed=lambda: 8)
        assert result.termination_reason == "time_limit"
        assert result.batch is None


def test_bottom_left_only_retains_placements_available_before_timeout():
    moments = iter((0, 0, 0, 9))
    result = run_placement(problem(), BottomLeftAdapter(), BottomLeftParameters(), limit=8, elapsed=lambda: next(moments, 9))
    assert result.termination_reason == "time_limit"
    assert len(candidate(result).placements) == 1
    assert result.batch.candidates[0].available_at.elapsed_ns <= 8
    assert result.batch.sets[0].role == "incumbent"


def test_cp_sat_secondary_limit_is_forwarded_and_diagnosed():
    result = run_placement(problem(), CPSATAdapter(), CPSATParameters(max_deterministic_time=1e-9))
    assert result.diagnostics["deterministic_limit"] == 1e-9
    assert result.diagnostics["native_status"] in ("UNKNOWN", "FEASIBLE")
    assert not result.diagnostics["proof_within_deadline"]
    assert result.termination_reason in ("budget_exhausted", "time_limit")


def test_cp_sat_discards_callback_candidate_decoded_after_deadline():
    moments = iter((0, 0, 0, 0, 0, 1_000_000_001))
    result = run_placement(
        problem(), CPSATAdapter(), CPSATParameters(),
        limit=1_000_000_000, elapsed=lambda: next(moments, 1_000_000_001),
    )
    assert result.termination_reason == "time_limit"
    assert result.batch is None
    assert not result.diagnostics["proof_within_deadline"]
