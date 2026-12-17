"""Bottom-Left and OR-Tools CP-SAT adapters for the identical strip model."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..errors import BenchmarkError
from ..models.common import Json, Model, Ref, ResourcePrefix
from ..models.experiment import TerminationReason
from ..models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from ..models.problem import CPM
from ..ports import AdapterResult, RunContext
from ..registry import AdapterBinding, Catalog
from ._result import delivered
from .strip import FORMULATION, Placement, Rectangle, StripDecision, StripInput, register_strip_formulation, strip_input

ORTOOLS_VERSION = "9.15.6755"


class BottomLeftParameters(Model):
    order: Literal["input", "area_desc"] = "area_desc"


class CPSATParameters(Model):
    workers: Annotated[int, Field(ge=1, le=1)] = 1
    max_deterministic_time: Annotated[float, Field(gt=0)] | None = None


@dataclass(frozen=True)
class SpatialOutcome:
    reason: TerminationReason
    diagnostics: dict[str, Json]
    decision: StripDecision | None = None
    position: ResourcePrefix | None = None
    partial: bool = False
    details: str | None = None


class _SpatialResult:
    def normalize(self, outcome: SpatialOutcome, cpm: CPM, context: RunContext) -> AdapterResult:
        batch = None
        if outcome.decision is not None and outcome.position is not None:
            batch = delivered(
                cpm, context, outcome.decision.model_dump(mode="json"), outcome.position,
                outcome.diagnostics, partial=outcome.partial,
            )
        return AdapterResult(
            termination_reason=outcome.reason, batch=batch, diagnostics=outcome.diagnostics,
            details=outcome.details,
        )


class BottomLeftAdapter(_SpatialResult):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> tuple[CPM, StripInput, BottomLeftParameters]:
        return cpm, strip_input(cpm), BottomLeftParameters.model_validate(parameters)

    def execute(self, prepared: tuple[CPM, StripInput, BottomLeftParameters], context: RunContext) -> SpatialOutcome:
        cpm, data, params = prepared
        ordered = data.items
        if params.order == "area_desc":
            ordered = tuple(sorted(ordered, key=lambda item: (-item.w * item.h, item.id)))
        return pack_order(cpm, data, ordered, context, order=params.order)


def pack_order(
    cpm: CPM, data: StripInput, ordered: tuple[Rectangle, ...], context: RunContext, *, order: str,
) -> SpatialOutcome:
    """Decode a rectangle order with the shared Bottom-Left geometry."""
    positions: list[Placement] = []
    boxes: list[tuple[int, int, int, int]] = []
    xs, ys = {0}, {0}
    last_decision, last_position = None, None
    status = "packed"
    blocked = None
    checks = 0

    for item in ordered:
        if not context.remaining_wall_ns():
            status = "wall_limit"
            break
        choice = None
        ordered_xs = sorted(xs)
        for y in sorted(ys):
            if y + item.h > data.height_cap:
                break
            for x in ordered_xs:
                if not context.remaining_wall_ns():
                    status = "wall_limit"
                    break
                if x + item.w > data.width:
                    break
                checks += 1
                if all(x + item.w <= left or x >= right or y + item.h <= bottom or y >= top for left, bottom, right, top in boxes):
                    choice = (x, y)
                    break
            if choice is not None or status == "wall_limit":
                break
        if status == "wall_limit":
            break
        if choice is None:
            blocked, status = item.id, "blocked"
            break
        x, y = choice
        positions.append(Placement(id=item.id, x=x, y=y))
        boxes.append((x, y, x + item.w, y + item.h))
        xs.add(x + item.w)
        ys.add(y + item.h)
        canonical = StripDecision(placements=tuple(positions))
        elapsed = context.elapsed_ns()
        if not context.timely(elapsed):
            status = "wall_limit"
            break
        last_decision, last_position = canonical, ResourcePrefix(elapsed_ns=elapsed)
        if context.publish is not None:
            context.publish(delivered(
                cpm, context, canonical.model_dump(mode="json"), last_position,
                {"placed_items": len(positions)}, partial=True, suffix=f"placed-{len(positions)}",
            ))

    placed_count = len(last_decision.placements) if last_decision else 0
    # A blocked first placement is an auditable empty partial layout if discovered in time.
    if last_decision is None and status == "blocked":
        elapsed = context.elapsed_ns()
        if context.timely(elapsed):
            last_decision, last_position = StripDecision(placements=()), ResourcePrefix(elapsed_ns=elapsed)
    return SpatialOutcome(
        reason="time_limit" if status == "wall_limit" else "completed",
        diagnostics={
            "status": status, "order": order, "placed_items": placed_count,
            "unplaced_items": len(ordered) - placed_count, "blocked_item": blocked, "position_checks": checks,
        },
        decision=last_decision, position=last_position, partial=placed_count != len(ordered),
    )


class CPSATAdapter(_SpatialResult):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> tuple[CPM, StripInput, CPSATParameters]:
        return cpm, strip_input(cpm), CPSATParameters.model_validate(parameters)

    def execute(self, prepared: tuple[CPM, StripInput, CPSATParameters], context: RunContext) -> SpatialOutcome:
        cpm, data, params = prepared
        seed = int(context.seed_decimal) % (2**31 - 1)
        controls = {"workers": params.workers, "random_seed": seed, "deterministic_limit": params.max_deterministic_time}

        def no_solver_time() -> SpatialOutcome:
            return SpatialOutcome(reason="time_limit", diagnostics={**controls, "native_status": "NOT_STARTED"})

        if not context.remaining_wall_ns():
            return no_solver_time()
        from ortools.sat.python import cp_model

        model = cp_model.CpModel()
        height = model.new_int_var(0, data.height_cap, "height")
        variables = []
        horizontal, vertical = [], []
        for item in data.items:
            if not context.remaining_wall_ns():
                return no_solver_time()
            x = model.new_int_var(0, data.width, f"x-{item.id}")
            y = model.new_int_var(0, data.height_cap, f"y-{item.id}")
            variables.append((item.id, x, y))
            model.add(x + item.w <= data.width)
            model.add(y + item.h <= height)
            horizontal.append(model.new_fixed_size_interval_var(x, item.w, f"ix-{item.id}"))
            vertical.append(model.new_fixed_size_interval_var(y, item.h, f"iy-{item.id}"))
        model.add_no_overlap_2d(horizontal, vertical)
        model.minimize(height)
        hint = (context.inputs or {}).get("placement_hint")
        hinted: dict[str, Placement] = {}
        if hint is not None:
            for placement in StripDecision.model_validate(hint).placements:
                if placement.id in hinted:
                    raise BenchmarkError("A placement hint cannot assign an item twice")
                hinted[placement.id] = placement
        limit_by_id = {item.id: item for item in data.items}
        if set(hinted) - limit_by_id.keys():
            raise BenchmarkError("Placement hint contains an unknown rectangle")
        for id, x, y in variables:
            if id in hinted:
                placement = hinted[id]
                item = limit_by_id[id]
                if not (0 <= placement.x <= data.width - item.w and 0 <= placement.y <= data.height_cap - item.h):
                    raise BenchmarkError("Placement hint is outside the shared strip")
                model.add_hint(x, placement.x)
                model.add_hint(y, placement.y)
        invalid = model.validate()
        if invalid:
            return SpatialOutcome(reason="error", diagnostics={**controls, "native_status": "MODEL_INVALID"}, details=invalid)

        class Capture(cp_model.CpSolverSolutionCallback):
            def __init__(self):
                super().__init__()
                self.decision = None
                self.position = None
                self.objective = None
                self.incumbents = 0

            def on_solution_callback(self) -> None:
                if not context.remaining_wall_ns():
                    self.stop_search()
                    return
                placement = StripDecision(placements=tuple(
                    Placement(id=id, x=self.value(x), y=self.value(y)) for id, x, y in variables
                ))
                objective = self.value(height)
                elapsed = context.elapsed_ns()
                if not context.timely(elapsed):
                    self.stop_search()
                    return
                self.decision, self.position = placement, ResourcePrefix(elapsed_ns=elapsed)
                self.objective = objective
                self.incumbents += 1
                if context.publish is not None:
                    context.publish(delivered(
                        cpm, context, placement.model_dump(mode="json"), self.position,
                        {"search_objective": objective}, partial=True, suffix=f"incumbent-{self.incumbents}",
                    ))

        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = params.workers
        solver.parameters.random_seed = seed
        if params.max_deterministic_time is not None:
            solver.parameters.max_deterministic_time = params.max_deterministic_time
        capture = Capture()
        remaining = context.remaining_wall_ns()
        if not remaining:
            return no_solver_time()
        solver.parameters.max_time_in_seconds = remaining / 1_000_000_000
        status = solver.solve(model, capture)
        within_budget = context.timely(context.elapsed_ns())
        native_status = solver.status_name(status)
        bound = solver.best_objective_bound if status in (cp_model.OPTIMAL, cp_model.FEASIBLE, cp_model.UNKNOWN) else None
        gap = None
        if capture.objective is not None and bound is not None and bound <= capture.objective:
            gap = (capture.objective - bound) / max(1, abs(capture.objective))
        diagnostics = {
            **controls, "native_status": native_status, "native_wall_limit_ns": remaining,
            "solver_wall_seconds": solver.wall_time, "deterministic_time": solver.deterministic_time,
            "branches": solver.num_branches, "conflicts": solver.num_conflicts, "best_bound": bound,
            "search_objective": capture.objective, "relative_gap": gap,
            "proof_within_deadline": within_budget and status in (cp_model.OPTIMAL, cp_model.INFEASIBLE),
        }
        if hint is not None:
            diagnostics["hinted_items"] = len(hinted)
        if status == cp_model.MODEL_INVALID:
            return SpatialOutcome(reason="error", diagnostics=diagnostics, details=solver.response_stats())
        if not within_budget:
            reason = "time_limit"
        elif status in (cp_model.OPTIMAL, cp_model.INFEASIBLE):
            reason = "completed"
        else:
            reason = "time_limit"
            if params.max_deterministic_time is not None and solver.deterministic_time >= params.max_deterministic_time:
                reason = "budget_exhausted"
        return SpatialOutcome(
            reason=reason, diagnostics=diagnostics, decision=capture.decision, position=capture.position,
            partial=reason != "completed",
        )


def register_spatial(catalog: Catalog) -> None:
    register_strip_formulation(catalog)
    for id, family, name, adapter, params, implementation, diagnostic in (
        ("bottom-left", "constructive", "Bottom-Left", BottomLeftAdapter(), BottomLeftParameters,
         {"variant": "integer-corner-search-v1"}, ("status", "order", "placed_items", "unplaced_items", "blocked_item", "position_checks")),
        ("cp-sat-strip", "constraint-programming", "OR-Tools CP-SAT", CPSATAdapter(), CPSATParameters,
         {"engine_versions": {"ortools": ORTOOLS_VERSION}}, (
             "native_status", "native_wall_limit_ns", "solver_wall_seconds", "deterministic_time", "branches",
             "conflicts", "best_bound", "search_objective", "relative_gap", "proof_within_deadline", "random_seed", "workers",
         )),
    ):
        definition = AlgorithmDefinition(id=id, version="1", family=family, name=name)
        algorithm = AlgorithmVersion(
            id=id, version="1", family=family, definition_ref=definition.ref,
            adapter_ref=Ref(id=f"{id}-adapter", version="1"),
            parameter_schema_ref=Ref(id=f"{id}-parameters", version="1"),
            capabilities=AlgorithmCapabilities(
                formulation_refs=(FORMULATION,), outputs=("final", "incumbent"), objective_modes=("single",),
                constraint_modes=("integer-strip",), budget_axes=("wall_time_ns",),
                determinism="deterministic" if id == "bottom-left" else "configuration_dependent",
                optional_diagnostics=diagnostic,
            ),
            implementation=implementation,
        )
        catalog.algorithm_definitions.register(definition)
        catalog.algorithms.register(algorithm)
        catalog.adapters.register(algorithm.adapter_ref, AdapterBinding(adapter))
        catalog.parameter_schemas.register(algorithm.parameter_schema_ref, params)
