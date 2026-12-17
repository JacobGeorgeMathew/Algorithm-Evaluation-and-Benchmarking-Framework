"""Strip-specific search operators with canonical placement outputs."""

from dataclasses import dataclass, replace
from itertools import combinations
from math import exp
from random import Random
from typing import Annotated

from pydantic import BaseModel, Field

from ..errors import BenchmarkError
from ..models.common import Count, Identifier, Json, Model, Ref, ResourcePrefix
from ..models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from ..models.problem import CPM
from ..ports import AdapterResult, RunContext
from ..registry import AdapterBinding, Catalog, HandoffBinding
from ..serialization import canonical_json, decode_model
from ._result import delivered
from .spatial import ORTOOLS_VERSION, BottomLeftAdapter, BottomLeftParameters, CPSATAdapter, CPSATParameters, SpatialOutcome
from .spatial import _SpatialResult, pack_order
from .strip import FORMULATION, Placement, Rectangle, StripDecision, StripInput, strip_input

PLACEMENT_SEED = Ref(id="strip-placement-seed", version="1")
PLACEMENT_HINT = Ref(id="strip-placement-hint", version="1")
ORDER_SEED = Ref(id="strip-order-seed", version="1")


class AnnealingParameters(Model):
    steps: Count = 500
    initial_temperature: Annotated[float, Field(gt=0)] = 2.0
    cooling: Annotated[float, Field(gt=0, le=1)] = .99


class GeneticParameters(Model):
    population: Annotated[int, Field(ge=2, le=200)] = 12
    generations: Count = 24
    mutation_rate: Annotated[float, Field(ge=0, le=1)] = .4


class LocalParameters(Model):
    passes: Annotated[int, Field(ge=1, le=30)] = 2


class StripOrder(Model):
    order: tuple[Identifier, ...]


def _placement(cpm: CPM, payload: object) -> StripDecision:
    value = decode_model(StripDecision, canonical_json(payload))
    items = {item.id: item for item in strip_input(cpm).items}
    if len({p.id for p in value.placements}) != len(value.placements) or any(p.id not in items for p in value.placements):
        raise BenchmarkError("Placement handoff must use distinct item IDs from the instance")
    return value


def _order(cpm: CPM, payload: object) -> StripOrder:
    value = decode_model(StripOrder, canonical_json(payload))
    ids = {item.id for item in strip_input(cpm).items}
    if len(ids) != len(value.order) or set(value.order) != ids:
        raise BenchmarkError("Order handoff must be a permutation of every strip rectangle")
    return value


def _height(decision: StripDecision, items: dict[str, Rectangle]) -> int:
    return max((item.y + items[item.id].h for item in decision.placements), default=0)


def _move(
    decision: StripDecision, items: dict[str, Rectangle], width: int, cap: int, rng: Random,
) -> StripDecision | None:
    index = rng.randrange(len(decision.placements))
    chosen = decision.placements[index]
    rectangle = items[chosen.id]
    others = [p for i, p in enumerate(decision.placements) if i != index]
    xs = {0, chosen.x, width - rectangle.w}
    ys = {0, chosen.y, cap - rectangle.h}
    for other in others:
        shape = items[other.id]
        xs.update((other.x + shape.w, other.x - rectangle.w))
        ys.update((other.y + shape.h, other.y - rectangle.h))
    x = rng.choice(sorted(value for value in xs if 0 <= value <= width - rectangle.w))
    y = rng.choice(sorted(value for value in ys if 0 <= value <= cap - rectangle.h))
    if (x, y) == (chosen.x, chosen.y) or any(
        x < p.x + items[p.id].w and p.x < x + rectangle.w
        and y < p.y + items[p.id].h and p.y < y + rectangle.h for p in others
    ):
        return None
    moved = Placement(id=chosen.id, x=x, y=y)
    return StripDecision(placements=decision.placements[:index] + (moved,) + decision.placements[index + 1:])


class AnnealingAdapter(_SpatialResult):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext):
        return cpm, strip_input(cpm), AnnealingParameters.model_validate(parameters)

    def execute(self, prepared, context: RunContext) -> SpatialOutcome:
        cpm, data, params = prepared
        items = {item.id: item for item in data.items}
        seed = (context.inputs or {}).get("placement_seed")
        cold = seed is None
        if cold:
            initial = BottomLeftAdapter().execute((cpm, data, BottomLeftParameters()), replace(context, publish=None))
            if initial.decision is None or initial.partial:
                return initial
            current = initial.decision
        else:
            current = _placement(cpm, seed.model_dump(mode="json"))
            if len(current.placements) != len(items):
                raise BenchmarkError("Annealing requires a feasible complete starting layout")
        best = current
        seed_height = best_height = current_height = _height(current, items)
        position = ResourcePrefix(elapsed_ns=context.elapsed_ns())
        temperature = params.initial_temperature
        proposals = accepted = improvements = 0
        rng = Random(int(context.seed_decimal))
        for _ in range(params.steps):
            if not context.remaining_wall_ns():
                break
            proposal = _move(current, items, data.width, data.height_cap, rng)
            proposals += 1
            if proposal is not None:
                height = _height(proposal, items)
                difference = height - current_height
                if difference <= 0 or rng.random() < exp(-difference / max(temperature, 1e-12)):
                    current, current_height = proposal, height
                    accepted += 1
                    if height < best_height and context.remaining_wall_ns():
                        best, best_height = proposal, height
                        position = ResourcePrefix(elapsed_ns=context.elapsed_ns())
                        improvements += 1
            temperature *= params.cooling
        status = "completed" if proposals == params.steps and context.remaining_wall_ns() else "time_limit"
        return SpatialOutcome(
            reason=status, diagnostics={"cold_start": cold, "proposals": proposals, "accepted": accepted,
                                        "improvements": improvements, "height": best_height, "seed_height": seed_height},
            decision=best if context.timely(position.elapsed_ns) else None,
            position=position if context.timely(position.elapsed_ns) else None,
        )


@dataclass(frozen=True)
class Individual:
    order: tuple[str, ...]
    placement: StripDecision
    fitness: tuple[int, int]
    position: ResourcePrefix


class OrderSearch:
    def __init__(self, cpm: CPM, context: RunContext):
        self.cpm = cpm
        self.data = strip_input(cpm)
        self.items = {item.id: item for item in self.data.items}
        self.context = context
        self.rng = Random(int(context.seed_decimal))
        self.decodes = 0

    def decode(self, order: tuple[str, ...]) -> Individual | None:
        if not self.context.remaining_wall_ns():
            return None
        result = pack_order(self.cpm, self.data, tuple(self.items[id] for id in order),
                            replace(self.context, publish=None), order="permutation")
        self.decodes += 1
        if result.reason == "time_limit" or result.decision is None:
            return None
        return Individual(order, result.decision, (
            len(order) - len(result.decision.placements), _height(result.decision, self.items),
        ), result.position)

    def swap(self, order: tuple[str, ...]) -> tuple[str, ...]:
        if len(order) < 2:
            return order
        i, j = self.rng.sample(range(len(order)), 2)
        result = list(order)
        result[i], result[j] = result[j], result[i]
        return tuple(result)

    def offspring(self, a: Individual, b: Individual, rate: float) -> tuple[str, ...]:
        lo = self.rng.randrange(len(a.order))
        hi = self.rng.randrange(lo + 1, len(a.order) + 1)
        shared = a.order[lo:hi]
        remaining = tuple(item for item in b.order if item not in shared)
        order = (*remaining[:lo], *shared, *remaining[lo:])
        return self.swap(order) if self.rng.random() < rate else order

    def finish(self, best: Individual | None, diagnostics: dict[str, Json]) -> AdapterResult:
        data = {**diagnostics, "order_decodes": self.decodes}
        batch = None
        handoffs = {}
        if best is not None:
            batch = self.candidate(best, data)
            handoffs["genome"] = {"order": list(best.order)}
        return AdapterResult(
            termination_reason="completed" if self.context.remaining_wall_ns() else "time_limit",
            batch=batch, handoffs=handoffs, diagnostics=data,
        )

    def candidate(self, best: Individual, diagnostics: dict[str, Json], *, suffix="result"):
        return delivered(self.cpm, self.context, best.placement.model_dump(mode="json"), best.position,
                         diagnostics, partial=bool(best.fitness[0]), suffix=suffix)


class GeneticAdapter:
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext):
        return OrderSearch(cpm, context), GeneticParameters.model_validate(parameters)

    def execute(self, prepared, context: RunContext) -> AdapterResult:
        search, params = prepared
        initial = tuple(sorted(search.items, key=lambda id: (-search.items[id].w * search.items[id].h, id)))
        population = []
        for index in range(params.population):
            order = initial if not index else tuple(search.rng.sample(initial, len(initial)))
            point = search.decode(order)
            if point is None:
                break
            population.append(point)
        if not population:
            return search.finish(None, {"generations": 0, "local_improvements": 0})
        generations = improvements = 0
        for generation in range(1, params.generations + 1):
            if not context.remaining_wall_ns():
                break
            rank = sorted(population, key=lambda entry: entry.fitness)
            elite = rank[0]
            if context.refine is not None and generation % context.refine_every == 0:
                returned = context.refine({"order": list(elite.order)}, search.candidate(elite, {}, suffix=f"generation-{generation}"))
                if returned is not None:
                    refined = search.decode(_order(search.cpm, returned).order)
                    if refined is not None and refined.fitness < elite.fitness:
                        elite = refined
                        improvements += 1
            children = [elite]
            while len(children) < params.population:
                a, b = (min(search.rng.choices(rank, k=3), key=lambda e: e.fitness) for _ in range(2))
                child = search.decode(search.offspring(a, b, params.mutation_rate))
                if child is None:
                    break
                children.append(child)
            population = children
            if len(children) != params.population:
                break
            generations += 1
        return search.finish(min(population, key=lambda e: e.fitness),
                             {"generations": generations, "local_improvements": improvements})

    def normalize(self, outcome: AdapterResult, cpm: CPM, context: RunContext) -> AdapterResult:
        return outcome


class PermutationLocalAdapter(GeneticAdapter):
    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext):
        order = (context.inputs or {}).get("order_seed")
        if order is None:
            raise BenchmarkError("Permutation local search requires a chromosome handoff")
        return OrderSearch(cpm, context), LocalParameters.model_validate(parameters), StripOrder.model_validate(order)

    def execute(self, prepared, context: RunContext) -> AdapterResult:
        search, params, seed = prepared
        best = search.decode(seed.order)
        changes = 0
        for _ in range(params.passes):
            if best is None or not context.remaining_wall_ns():
                break
            previous = best
            for i, j in combinations(range(len(best.order)), 2):
                order = list(previous.order)
                order[i], order[j] = order[j], order[i]
                neighbor = search.decode(tuple(order))
                if neighbor is None:
                    break
                if neighbor.fitness < best.fitness:
                    best = neighbor
            if best is previous:
                break
            changes += 1
        return search.finish(best, {"improving_passes": changes})


def register_refinement(catalog: Catalog) -> None:
    for ref, source, target, convert, feasible in (
        (PLACEMENT_SEED, "candidate", "placement_seed", _placement, True),
        (PLACEMENT_HINT, "candidate", "placement_hint", _placement, False),
        (ORDER_SEED, "genome", "order_seed", _order, False),
    ):
        catalog.handoffs.register(ref, HandoffBinding(source, target, FORMULATION, convert, requires_feasible=feasible))
    for id, family, adapter, params, port, required, outputs, callback, implementation in (
        ("strip-sa", "annealing", AnnealingAdapter(), AnnealingParameters, "placement_seed", False, (), False, {"variant": "strip-grid-neighbor"}),
        ("strip-ga", "evolutionary", GeneticAdapter(), GeneticParameters, None, False, ("genome",), True, {"variant": "strip-order-crossover"}),
        ("strip-order-local", "local-search", PermutationLocalAdapter(), LocalParameters, "order_seed", True, ("genome",), False, {"variant": "strip-swap-descent"}),
        ("strip-cp-refine", "constraint-programming", CPSATAdapter(), CPSATParameters, "placement_hint", True, (), False, {"engine_versions": {"ortools": ORTOOLS_VERSION}}),
    ):
        definition = AlgorithmDefinition(id=id, version="1", name=id, family=family)
        algorithm = AlgorithmVersion(
            id=id, version="1", family=family, definition_ref=definition.ref,
            adapter_ref=Ref(id=f"{id}-adapter", version="1"),
            parameter_schema_ref=Ref(id=f"{id}-parameters", version="1"),
            capabilities=AlgorithmCapabilities(
                formulation_refs=(FORMULATION,), objective_modes=("single",), budget_axes=("wall_time_ns",),
                constraint_modes=("integer-strip",), outputs=("final", "incumbent"),
                determinism="stochastic" if id in ("strip-sa", "strip-ga") else "configuration_dependent",
                accepted_input=("canonical_instance", port) if port else ("canonical_instance",),
                required_input=("canonical_instance", port) if required else ("canonical_instance",),
                handoff_outputs=outputs, supports_memetic_callback=callback,
            ), implementation=implementation,
        )
        catalog.algorithm_definitions.register(definition)
        catalog.algorithms.register(algorithm)
        catalog.adapters.register(algorithm.adapter_ref, AdapterBinding(adapter))
        catalog.parameter_schemas.register(algorithm.parameter_schema_ref, params)
