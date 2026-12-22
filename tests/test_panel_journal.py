from itertools import product
from time import monotonic_ns

import pytest

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.models.common import Budget, Ref
from algorithm_benchmark.models.experiment import MethodSelection
from algorithm_benchmark.models.method import MethodRef
from algorithm_benchmark.ports import RunContext
from algorithm_benchmark.serialization import canonical_json, decode_model
from algorithm_benchmark.tracks.panel.formulation import ROUTED_TRACK, to_cpm
from algorithm_benchmark.tracks.panel.pdm import PanelDecision, PanelInput
from algorithm_benchmark.tracks.panel.search import population_order
from test_phase6_panel import assignment, audit, data


def execute(cpm, method, **parameters):
    catalog = local_catalog()
    definition, resolved = catalog.resolve_algorithm(MethodSelection(
        method=MethodRef(id=method, version="1", kind="algorithm"), parameters=parameters,
    ))
    adapter = catalog.adapters.get(definition.adapter_ref).adapter
    start = monotonic_ns()
    context = RunContext("journal-anchor", Budget(axis="wall_time_ns", limit=4_000_000_000), "47", lambda: monotonic_ns() - start)
    outcome = adapter.execute(adapter.prepare(cpm, resolved, context), context)
    return adapter.normalize(outcome, cpm, context)


def result_audits(cpm, result):
    return [audit(cpm, decode_model(PanelDecision, canonical_json(item.decisions.value))) for item in result.batch.candidates]


def test_cold_solvers_match_independent_exhaustive_placement_anchor(data):
    pytest.importorskip("ortools")
    pytest.importorskip("scipy")
    cpm = to_cpm(data)
    enumerated = [audit(cpm, assignment(a.id, b.id)) for a, b in product(data.pdm.slots, repeat=2)]
    best = min(result.objectives[0].value for result in enumerated if result.feasibility == "feasible")
    for method in ("panel-cp-sat", "panel-milp"):
        result = execute(cpm, method)
        assert result.termination_reason == "completed"
        assert result_audits(cpm, result)[0].objectives[0].value == best == 4
    blocked_pdm = data.pdm.model_copy(update={"slots": (data.pdm.slots[0],)})
    infeasible = to_cpm(PanelInput(pdm=blocked_pdm, rules=data.rules))
    assert audit(infeasible, assignment("s0", "s0")).feasibility == "infeasible"
    assert execute(infeasible, "panel-cp-sat").diagnostics["native_status"] == "INFEASIBLE"
    assert execute(infeasible, "panel-milp").diagnostics["native_status"] == 2


@pytest.mark.parametrize("method", ["panel-bottom-left", "panel-sa", "panel-ga", "panel-nsga2"])
def test_slot_search_reproduces_decisions_and_preserves_feasibility(data, method):
    cpm = to_cpm(data, pareto=method == "panel-nsga2")
    runs = [execute(cpm, method) for _ in range(2)]
    assert [item.decisions for item in runs[0].batch.candidates] == [item.decisions for item in runs[1].batch.candidates]
    assert all(result.feasibility == "feasible" for result in result_audits(cpm, runs[0]))
    if method == "panel-nsga2":
        assert runs[0].batch.sets[0].role == "pareto_front"
        assert population_order([(0, 3), (1, 2), (2, 0), (3, 3)], multi=True)[-1] == 3


def test_routed_objective_requires_every_net_and_distinguishes_placement(data):
    cpm = to_cpm(data, routed=True)
    result = audit(cpm, assignment())
    assert result.feasibility == "feasible"
    assert [(value.key, value.value) for value in result.objectives] == [("channel_length_mm", 4)]
    disconnected = data.pdm.model_copy(update={"routing": data.pdm.routing.model_copy(update={"links": ()})})
    blocked = to_cpm(PanelInput(pdm=disconnected, rules=data.rules), routed=True)
    result = audit(blocked, assignment())
    assert result.feasibility == "infeasible" and not result.objectives
    assert result.measurements["unrouted_nets"] == 1
    assert audit(to_cpm(PanelInput(pdm=disconnected, rules=data.rules)), assignment()).feasibility == "feasible"
    catalog = local_catalog()
    cp = catalog.algorithms.get(Ref(id="panel-cp-sat", version="1"))
    assert not catalog.check(cpm, catalog.tracks.get(ROUTED_TRACK), cp, Budget(axis="wall_time_ns", limit=100)).eligible


@pytest.mark.parametrize("method", ["panel-route-once", "panel-route-proxy", "panel-route-feedback"])
def test_routed_stage_can_deliver_independently_audited_channel_length(data, method):
    cpm = to_cpm(data, routed=True)
    result = execute(cpm, method)
    independent = result_audits(cpm, result)[0]
    assert independent.feasibility == "feasible"
    assert independent.objectives[0].value in (4, 8)
    assert result.diagnostics["shortest_path_calls"] >= 1
