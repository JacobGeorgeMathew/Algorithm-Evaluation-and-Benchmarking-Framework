"""Constructive, CP-SAT and solver-assisted methods for the panel slot formulation."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from ...ablation import edge, pipeline, stage
from ...errors import BenchmarkError
from ...models.common import Json, Model, Ref, ResourcePrefix
from ...models.experiment import TerminationReason
from ...models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from ...models.problem import CPM
from ...models.solution import CandidateBatch, SolutionSet
from ...ports import AdapterResult, RunContext
from ...registry import AdapterBinding, Catalog, HandoffBinding
from ...serialization import canonical_json, decode_model
from .._result import delivered
from ..spatial import CPSATParameters, ORTOOLS_VERSION
from .formulation import PARETO, ROUTED, SCALAR, choices, panel_input, preferred_miss, register_formulations, wire_cost
from .pdm import Assignment, PanelDecision, PanelInput, indexed, separation

HINT = Ref(id="panel-placement-hint", version="1")
GREEDY = "panel-greedy"
CP_SAT = "panel-cp-sat"
HYBRID = "panel-greedy-cp"


class GreedyParameters(Model):
    order: Literal["constrained", "largest_first"] = "constrained"


@dataclass(frozen=True)
class Candidate:
    decision: PanelDecision
    position: ResourcePrefix
    wire: int
    misses: int


@dataclass(frozen=True)
class Outcome:
    termination: TerminationReason
    candidates: tuple[Candidate, ...]
    diagnostics: dict[str, Json]
    details: str | None = None


def decision_for(assigned) -> PanelDecision:
    return PanelDecision(placements=tuple(
        Assignment(component_id=key, slot_id=value.id) for key, value in sorted(assigned.items())
    ))


def candidate_for(assigned, data, context) -> Candidate:
    pdm = data.pdm
    wire = wire_cost(assigned, pdm.nets, {part.id: indexed(part.terminals) for part in pdm.components})
    zones = indexed(pdm.zones)
    misses = sum(
        preferred_miss(part, part.box_at(assigned[part.id]), zones) for part in pdm.components if part.id in assigned
    )
    return Candidate(decision_for(assigned), ResourcePrefix(elapsed_ns=context.elapsed_ns()), wire, misses)


class PanelAdapter:
    def normalize(self, outcome: Outcome, cpm: CPM, context: RunContext) -> AdapterResult:
        candidates = outcome.candidates
        batch = None
        component_count = len(panel_input(cpm).pdm.components) if candidates else 0
        if candidates and cpm.problem_definition.ref != PARETO:
            best = min(candidates, key=lambda point: (point.wire, point.position.elapsed_ns))
            incomplete = len(best.decision.placements) != component_count or (cpm.problem_definition.ref == ROUTED and best.misses > 0)
            batch = delivered(cpm, context, best.decision.model_dump(mode="json"), best.position,
                              outcome.diagnostics, partial=incomplete or outcome.termination != "completed",
                              checkpoint=ResourcePrefix(elapsed_ns=context.elapsed_ns()))
        elif candidates:
            complete = [point for point in candidates if len(point.decision.placements) == component_count]
            by_value = {}
            for point in complete:
                by_value.setdefault((point.wire, point.misses), point)
            front = [point for xy, point in sorted(by_value.items()) if not any(
                other != xy and other[0] <= xy[0] and other[1] <= xy[1] for other in by_value
            )]
            if front:
                solutions = tuple(delivered(
                    cpm, context, point.decision.model_dump(mode="json"), point.position,
                    {"search_wire_proxy_mm": point.wire, "search_preferred_zone_misses": point.misses}, suffix=f"pareto-{index}",
                ).candidates[0] for index, point in enumerate(front))
                batch = CandidateBatch(candidates=solutions, sets=(SolutionSet(
                    set_id=f"{context.run_id}-panel-front", run_id=context.run_id, role="pareto_front",
                    solution_ids=tuple(solution.solution_id for solution in solutions),
                    checkpoint=ResourcePrefix(elapsed_ns=context.elapsed_ns()),
                ),))
            else:
                point = candidates[-1]
                batch = delivered(cpm, context, point.decision.model_dump(mode="json"), point.position,
                                  outcome.diagnostics, partial=True, checkpoint=ResourcePrefix(elapsed_ns=context.elapsed_ns()))
        return AdapterResult(termination_reason=outcome.termination, batch=batch,
                             diagnostics=outcome.diagnostics, details=outcome.details)


class GreedyPanelAdapter(PanelAdapter):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext):
        return cpm, panel_input(cpm), GreedyParameters.model_validate(parameters)

    def execute(self, prepared: tuple[CPM, PanelInput, GreedyParameters], context: RunContext) -> Outcome:
        cpm, data, params = prepared
        pdm = data.pdm
        domains = choices(data)
        zones = indexed(pdm.zones)
        terminals = {part.id: indexed(part.terminals) for part in pdm.components}
        ordered = sorted(pdm.components, key=lambda part: (
            len(domains[part.id]) if params.order == "constrained" else 0,
            -part.width * part.height, part.id,
        ))
        diagnostics = {"position_checks": 0, "blocked_components": [], "order": params.order}
        candidates = []
        for zoning_first in ((False, True) if cpm.problem_definition.ref == PARETO else (False,)):
            assigned, boxes = {}, []
            for part in ordered:
                ranked = []
                for slot in domains[part.id]:
                    if not context.remaining_wall_ns():
                        break
                    box = part.box_at(slot)
                    diagnostics["position_checks"] += 1
                    if any(separation(box, earlier) < data.rules.component_clearance.mm for earlier in boxes):
                        continue
                    assigned[part.id] = slot
                    wire = wire_cost(assigned, pdm.nets, terminals)
                    misses = preferred_miss(part, box, zones)
                    score = (misses, wire) if zoning_first else (wire, misses)
                    ranked.append((*score, slot.y, slot.x, slot.id, slot))
                assigned.pop(part.id, None)
                if not ranked or not context.remaining_wall_ns():
                    diagnostics["blocked_components"].append(part.id)
                    break
                slot = min(ranked)[-1]
                assigned[part.id] = slot
                boxes.append(part.box_at(slot))
            point = candidate_for(assigned, data, context)
            if context.timely(point.position.elapsed_ns):
                candidates.append(point)
            else:
                break
        diagnostics["placed_components"] = max((len(point.decision.placements) for point in candidates), default=0)
        reason = "completed" if context.remaining_wall_ns() else "time_limit"
        diagnostics["status"] = "complete_layout" if diagnostics["placed_components"] == len(ordered) else "incomplete_layout"
        return Outcome(reason, tuple(candidates), diagnostics)


class CPSATPanelAdapter(PanelAdapter):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext):
        return cpm, panel_input(cpm), CPSATParameters.model_validate(parameters)

    def execute(self, prepared: tuple[CPM, PanelInput, CPSATParameters], context: RunContext) -> Outcome:
        cpm, data, params = prepared
        pdm = data.pdm
        seed = int(context.seed_decimal) % (2**31 - 1)
        diagnostics = {
            "random_seed": seed, "workers": params.workers, "passes": [], "hinted_components": 0,
            "deterministic_limit": params.max_deterministic_time, "native_status": "NOT_STARTED",
        }
        if not context.remaining_wall_ns():
            return Outcome("time_limit", (), diagnostics)
        from ortools.sat.python import cp_model

        model = cp_model.CpModel()
        domains = choices(data)
        x, y, indexes, misses = {}, {}, {}, []
        horizontal, vertical = [], []
        gap = data.rules.component_clearance.mm
        zones = indexed(pdm.zones)
        for part in pdm.components:
            if not context.remaining_wall_ns():
                return Outcome("time_limit", (), diagnostics)
            allowed = domains[part.id]
            if not allowed:
                diagnostics.update(native_status="INFEASIBLE", empty_domain=part.id, proof_within_deadline=True)
                return Outcome("completed", (), diagnostics)
            ident = part.id
            indexes[ident] = model.new_int_var(0, len(allowed) - 1, f"slot-{ident}")
            x[ident] = model.new_int_var(0, pdm.width, f"x-{ident}")
            y[ident] = model.new_int_var(0, pdm.height, f"y-{ident}")
            miss = model.new_bool_var(f"preferred-miss-{ident}")
            model.add_allowed_assignments(
                [indexes[ident], x[ident], y[ident], miss],
                [(i, slot.x, slot.y, preferred_miss(part, part.box_at(slot), zones)) for i, slot in enumerate(allowed)],
            )
            misses.append(miss)
            horizontal.append(model.new_fixed_size_interval_var(x[ident], part.width + gap, f"width-{ident}"))
            vertical.append(model.new_fixed_size_interval_var(y[ident], part.height + gap, f"height-{ident}"))
        model.add_no_overlap_2d(horizontal, vertical)
        distances = []
        terminals = {part.id: indexed(part.terminals) for part in pdm.components}
        for net in pdm.nets:
            if not context.remaining_wall_ns():
                return Outcome("time_limit", (), diagnostics)
            a, b = net.endpoints
            first, second = a.component_id, b.component_id
            t, u = terminals[first][a.terminal_id], terminals[second][b.terminal_id]
            dx = model.new_int_var(0, pdm.width, f"dx-{net.id}")
            dy = model.new_int_var(0, pdm.height, f"dy-{net.id}")
            model.add_abs_equality(dx, x[first] + t.x - x[second] - u.x)
            model.add_abs_equality(dy, y[first] + t.y - y[second] - u.y)
            distances.extend((dx, dy))
        hint = (context.inputs or {}).get("panel_hint")
        if hint is not None:
            placements = PanelDecision.model_validate(hint).placements
            if len({a.component_id for a in placements}) != len(placements):
                raise BenchmarkError("Panel hint repeats a component")
            for a in placements:
                allowed = {slot.id: i for i, slot in enumerate(domains.get(a.component_id, ()))}
                if a.slot_id not in allowed:
                    raise BenchmarkError("Panel hint refers to an unknown component or ineligible slot")
                model.add_hint(indexes[a.component_id], allowed[a.slot_id])
            diagnostics["hinted_components"] = len(placements)

        class Capture(cp_model.CpSolverSolutionCallback):
            def __init__(self, phase):
                super().__init__()
                self.phase = phase
                self.count = 0
                self.best = None

            def on_solution_callback(self):
                assigned = {component: domains[component][self.value(value)] for component, value in indexes.items()}
                point = candidate_for(assigned, data, context)
                if not context.timely(point.position.elapsed_ns):
                    self.stop_search()
                    return
                self.best = point
                self.count += 1
                if context.publish is not None:
                    context.publish(delivered(
                        cpm, context, point.decision.model_dump(mode="json"), point.position,
                        {"search_wire_proxy_mm": point.wire, "search_preferred_zone_misses": point.misses},
                        partial=True, suffix=f"panel-{self.phase}-{self.count}",
                    ))

        wire = sum(distances)
        zoning = sum(misses)
        objectives = (wire,) if cpm.problem_definition.ref == SCALAR else (
            (len(pdm.components) + 1) * wire + zoning,
            (len(pdm.nets) * (pdm.width + pdm.height) + 1) * zoning + wire,
        )
        candidates = []
        reason = "time_limit"
        deterministic_remaining = params.max_deterministic_time
        for phase, objective in enumerate(objectives):
            if not context.remaining_wall_ns() or (deterministic_remaining is not None and deterministic_remaining <= 0):
                break
            model.minimize(objective)
            invalid = model.validate()
            if invalid:
                diagnostics["native_status"] = "MODEL_INVALID"
                return Outcome("error", tuple(candidates), diagnostics, invalid)
            solver = cp_model.CpSolver()
            solver.parameters.num_search_workers = params.workers
            solver.parameters.random_seed = seed
            if deterministic_remaining is not None:
                solver.parameters.max_deterministic_time = deterministic_remaining / (len(objectives) - phase)
            remaining = context.remaining_wall_ns() // (len(objectives) - phase)
            if remaining <= 0:
                break
            solver.parameters.max_time_in_seconds = remaining / 1e9
            capture = Capture(phase)
            status = solver.solve(model, capture)
            timely = context.timely(context.elapsed_ns())
            native = solver.status_name(status)
            diagnostics["passes"].append({
                "native_status": native, "native_wall_limit_ns": remaining, "search_objective": solver.objective_value if capture.best else None,
                "best_bound": solver.best_objective_bound if status in (cp_model.UNKNOWN, cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
                "branches": solver.num_branches, "conflicts": solver.num_conflicts, "incumbents": capture.count,
                "deterministic_time": solver.deterministic_time, "solver_wall_seconds": solver.wall_time,
                "proof_within_deadline": timely and status in (cp_model.OPTIMAL, cp_model.INFEASIBLE),
            })
            diagnostics["native_status"] = native
            if capture.best is not None:
                candidates.append(capture.best)
            if status == cp_model.MODEL_INVALID:
                return Outcome("error", tuple(candidates), diagnostics, solver.response_stats())
            if deterministic_remaining is not None:
                deterministic_remaining -= solver.deterministic_time
            if status == cp_model.INFEASIBLE:
                reason = "completed" if timely else "time_limit"
                break
            if phase == len(objectives) - 1:
                all_proven = all(result["proof_within_deadline"] for result in diagnostics["passes"])
                if all_proven:
                    reason = "completed"
                elif timely and deterministic_remaining is not None and deterministic_remaining <= 0:
                    reason = "budget_exhausted"
        return Outcome(reason, tuple(candidates), diagnostics)


def register_panel(catalog: Catalog) -> None:
    register_formulations(catalog)
    for method, family, name, adapter, params, implementation in (
        (GREEDY, "constructive", "Panel slot greedy", GreedyPanelAdapter(), GreedyParameters, {"variant": "constrained-wire-greedy-v1"}),
        (CP_SAT, "constraint-programming", "Panel CP-SAT", CPSATPanelAdapter(), CPSATParameters, {"engine_versions": {"ortools": ORTOOLS_VERSION}}),
    ):
        definition = AlgorithmDefinition(id=method, version="1", family=family, name=name)
        version = AlgorithmVersion(
            id=method, version="1", definition_ref=definition.ref, family=family,
            adapter_ref=Ref(id=f"{method}-adapter", version="1"), parameter_schema_ref=Ref(id=f"{method}-parameters", version="1"),
            implementation=implementation,
            capabilities=AlgorithmCapabilities(
                formulation_refs=(SCALAR, PARETO),
                accepted_input=("canonical_instance", "panel_hint") if method == CP_SAT else ("canonical_instance",),
                outputs=("final", "incumbent", "pareto_front"),
                objective_modes=("single", "multi"), constraint_modes=("panel_slots",), budget_axes=("wall_time_ns",),
                determinism="deterministic" if method == GREEDY else "configuration_dependent",
                optional_diagnostics=("status", "position_checks") if method == GREEDY else ("native_status", "passes", "hinted_components"),
            ),
        )
        catalog.algorithm_definitions.register(definition)
        catalog.algorithms.register(version)
        catalog.adapters.register(version.adapter_ref, AdapterBinding(adapter))
        catalog.parameter_schemas.register(version.parameter_schema_ref, params)
    catalog.handoffs.register(HINT, HandoffBinding(
        source_port="candidate", target_port="panel_hint", definition_ref=SCALAR,
        convert=lambda cpm, decision: decode_model(PanelDecision, canonical_json(decision)), requires_feasible=True,
    ))
    catalog.pipelines.register(pipeline(
        HYBRID, "solver_assisted",
        (stage("construct", GREEDY, 160), stage("refine", CP_SAT, None, inputs=("panel_hint",))),
        (edge("construct", "refine", "panel_hint", HINT),),
    ))
