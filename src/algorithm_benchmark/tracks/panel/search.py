"""Journal adapters over the existing finite panel slot decisions."""

from functools import lru_cache
from math import exp, inf
from random import Random
from typing import Annotated, Literal

from pydantic import Field

from ...errors import BenchmarkError
from ...models.common import Model, ResourcePrefix
from .._result import delivered
from .algorithms import Candidate, Outcome, PanelAdapter, decision_for
from .formulation import PARETO, ROUTED, adjacency, choices, panel_input, preferred_miss, route_net, wire_cost
from .pdm import PanelDecision, indexed, separation


class PlacementSpace:
    def __init__(self, data):
        self.data = data
        self.parts = data.pdm.components
        domains = choices(data)
        self.domains = tuple(domains[part.id] for part in self.parts)
        self.slot_ids = tuple({slot.id: slot for slot in domain} for domain in self.domains)
        self.gap = data.rules.component_clearance.mm
        self.terminals = {part.id: indexed(part.terminals) for part in self.parts}
        self.zones = indexed(data.pdm.zones)
        self.order = tuple(sorted(range(len(self.parts)), key=lambda i: (len(self.domains[i]), -self.parts[i].width * self.parts[i].height, self.parts[i].id)))

    def compatible(self, i, a, j, b):
        return separation(self.parts[i].box_at(a), self.parts[j].box_at(b)) >= self.gap

    def construct(self, context, rng=None):
        assigned = {}
        for i in self.order:
            domain = self.domains[i] if rng is None else rng.sample(self.domains[i], len(self.domains[i]))
            for slot in domain:
                if context.remaining_wall_ns() <= 0:
                    return None
                if all(self.compatible(i, slot, j, other) for j, other in assigned.items()):
                    assigned[i] = slot
                    break
            else:
                return None
        return tuple(assigned[i] for i in range(len(self.parts)))

    def from_hint(self, hint):
        slots = {assignment.component_id: assignment.slot_id for assignment in PanelDecision.model_validate(hint).placements}
        if len(slots) != len(self.parts) or set(slots) != {part.id for part in self.parts}:
            raise BenchmarkError("Panel search requires a complete hint")
        try:
            state = tuple(domain[slots[part.id]] for domain, part in zip(self.slot_ids, self.parts))
        except KeyError as exc:
            raise BenchmarkError("Hint contains an ineligible slot") from exc
        if not self.legal(state):
            raise BenchmarkError("Panel search hint has a clearance conflict")
        return state

    def legal(self, state):
        return all(self.compatible(i, slot, j, state[j]) for i, slot in enumerate(state) for j in range(i))

    def neighbor(self, state, rng):
        i, j = rng.sample(range(len(state)), 2)
        if rng.random() < .5 and state[i].id in self.slot_ids[j] and state[j].id in self.slot_ids[i]:
            a, b = state[j], state[i]
            if self.compatible(i, a, j, b) and all(
                self.compatible(i, a, k, other) and self.compatible(j, b, k, other)
                for k, other in enumerate(state) if k not in (i, j)
            ):
                result = list(state)
                result[i], result[j] = a, b
                return tuple(result)
        slot = rng.choice(self.domains[i])
        if slot != state[i] and all(self.compatible(i, slot, j, other) for j, other in enumerate(state) if j != i):
            return (*state[:i], slot, *state[i + 1:])
        return state

    def assigned(self, state):
        return {part.id: slot for part, slot in zip(self.parts, state)}

    def quality(self, state):
        assigned = self.assigned(state)
        wire = wire_cost(assigned, self.data.pdm.nets, self.terminals)
        misses = sum(preferred_miss(part, part.box_at(slot), self.zones) for part, slot in zip(self.parts, state))
        return wire, misses

    def candidate(self, state, objective, context):
        decision = decision_for(self.assigned(state))
        return Candidate(decision, ResourcePrefix(elapsed_ns=context.elapsed_ns()), *objective)


class SlotBottomLeft(PanelAdapter):
    def prepare(self, cpm, parameters, context):
        return PlacementSpace(panel_input(cpm))

    def execute(self, space, context):
        state = space.construct(context)
        candidates = () if state is None else (space.candidate(state, space.quality(state), context),)
        return Outcome("completed" if context.remaining_wall_ns() else "time_limit", candidates, {
            "construction": "fewest eligible slots, descending area, lowest y and x",
            "complete_placement": bool(candidates),
        })


class AnnealingParameters(Model):
    steps: Annotated[int, Field(ge=0, le=100_000)] = 500
    temperature_mm: Annotated[float, Field(gt=0)] = 28.0
    cooling: Annotated[float, Field(gt=0, le=1)] = .99


class RouteParameters(AnnealingParameters):
    policy: Literal["once", "proxy", "feedback"] = "feedback"


class RoutingScore:
    """Search-side cache. Independent audit recomputes all routes from the placement."""

    def __init__(self, space):
        graph = space.data.pdm.routing
        if graph is None:
            raise BenchmarkError("Routing search requires the declared channel graph")
        connected = adjacency(graph)
        self.calls = 0
        self.nets = tuple(tuple(endpoint.component_id for endpoint in net.endpoints) for net in space.data.pdm.nets)
        self.space = space

        @lru_cache(maxsize=4096)
        def path(a, b):
            self.calls += 1
            return route_net(connected, a, b)
        self.path = path

    def __call__(self, state):
        assigned = self.space.assigned(state)
        paths = [self.path(assigned[a].outlet_id, assigned[b].outlet_id) for a, b in self.nets]
        return sum(path is None for path in paths), sum(path[0] for path in paths if path is not None)


class AnnealingPanel(PanelAdapter):
    def __init__(self, routed=False):
        self.routed = routed

    def prepare(self, cpm, parameters, context):
        schema = RouteParameters if self.routed else AnnealingParameters
        return cpm, PlacementSpace(panel_input(cpm)), schema.model_validate(parameters)

    def execute(self, prepared, context):
        cpm, space, settings = prepared
        rng = Random(int(context.seed_decimal))
        hint = (context.inputs or {}).get("panel_hint")
        state = space.from_hint(hint) if hint is not None else space.construct(context)
        if hint is None and state is None:
            for _ in range(12):
                state = space.construct(context, rng)
                if state is not None or not context.remaining_wall_ns():
                    break
        if state is None:
            return Outcome("completed" if context.remaining_wall_ns() else "time_limit", (), {"status": "no_initial_placement"})

        policy = settings.policy if self.routed else "scalar"
        routing = RoutingScore(space) if self.routed else None

        def score(current):
            if policy == "feedback":
                return routing(current)
            return 0, space.quality(current)[0]

        def capture(current):
            if not self.routed:
                return space.candidate(current, space.quality(current), context)
            unrouted, length = routing(current)
            return space.candidate(current, (length, unrouted), context)

        value = best_value = score(state)
        best_state = state
        point = capture(state) if policy in ("scalar", "feedback") else None
        temperature = settings.temperature_mm
        steps = accepted = 0
        # Reserve time for the open-loop route and terminal normalization.
        reserve_ns = 12_000_000
        for _ in range(0 if policy == "once" else settings.steps):
            if context.remaining_wall_ns() <= reserve_ns:
                break
            steps += 1
            proposed = space.neighbor(state, rng)
            if proposed != state:
                observed = score(proposed)
                if observed <= value or (
                    observed[0] == value[0] and rng.random() < exp(-(observed[1] - value[1]) / max(temperature, 1e-6))
                ):
                    state, value = proposed, observed
                    accepted += 1
                if observed < best_value:
                    best_value, best_state = observed, proposed
                    if policy in ("scalar", "feedback"):
                        current = capture(best_state)
                        if context.timely(current.position.elapsed_ns):
                            point = current
                            if context.publish is not None:
                                context.publish(delivered(
                                    cpm, context, point.decision.model_dump(mode="json"), point.position, {},
                                    partial=True, suffix=f"move-{steps}",
                                ))
            temperature *= settings.cooling
        if policy in ("once", "proxy"):
            point = capture(best_state)
        diagnostics = {
            "steps": steps, "accepted_moves": accepted, "used_placement_hint": hint is not None,
            "policy": policy, "shortest_path_calls": routing.calls if routing else None,
        }
        if self.routed and point is not None:
            diagnostics["search_unrouted_nets"] = point.misses
        candidates = (point,) if point is not None and context.timely(point.position.elapsed_ns) else ()
        limited = not context.remaining_wall_ns() or (policy != "once" and steps < settings.steps)
        return Outcome("time_limit" if limited else "completed", candidates, diagnostics)


class PopulationParameters(Model):
    population: Annotated[int, Field(ge=4, le=48)] = 12
    generations: Annotated[int, Field(ge=1, le=1000)] = 20
    mutation_attempts: Annotated[int, Field(ge=1, le=16)] = 3


def population_order(values, multi):
    """Return NSGA-II rank/crowding order, or scalar quality order for GA."""
    if not multi:
        return sorted(range(len(values)), key=lambda i: (values[i][0], i))
    dominates = [[] for _ in values]
    count = [0] * len(values)
    for i, (x, y) in enumerate(values):
        for j, (u, v) in enumerate(values):
            if (x < u and y <= v) or (x <= u and y < v):
                dominates[i].append(j)
                count[j] += 1
    front = [i for i, n in enumerate(count) if n == 0]
    ordered = []
    while front:
        crowd = dict.fromkeys(front, 0.0)
        for axis in (0, 1):
            sorted_front = sorted(front, key=lambda i: (values[i][axis], i))
            span = values[sorted_front[-1]][axis] - values[sorted_front[0]][axis]
            if span:
                crowd[sorted_front[0]] = crowd[sorted_front[-1]] = inf
                for left, middle, right in zip(sorted_front, sorted_front[1:], sorted_front[2:]):
                    crowd[middle] += (values[right][axis] - values[left][axis]) / span
        ordered.extend(sorted(front, key=lambda i: (-crowd[i], i)))
        successor = []
        for i in front:
            for j in dominates[i]:
                count[j] -= 1
                if count[j] == 0:
                    successor.append(j)
        front = successor
    return ordered


class PopulationPanel(PanelAdapter):
    def prepare(self, cpm, parameters, context):
        return cpm, PlacementSpace(panel_input(cpm)), PopulationParameters.model_validate(parameters)

    def execute(self, prepared, context):
        cpm, space, settings = prepared
        multi = cpm.problem_definition.ref == PARETO
        rng = Random(int(context.seed_decimal))
        archive = {}
        evaluations = generations = rejected_crossovers = 0
        reserve_ns = 15_000_000

        def evaluate(state):
            nonlocal evaluations
            quality = space.quality(state)
            evaluations += 1
            key = quality if multi else quality[:1]
            dominated = [existing for existing in archive if all(a <= b for a, b in zip(key, existing))]
            if not any(all(a <= b for a, b in zip(existing, key)) for existing in archive):
                point = space.candidate(state, quality, context)
                if context.timely(point.position.elapsed_ns):
                    for existing in dominated:
                        del archive[existing]
                    archive[key] = point
                    if context.publish is not None:
                        context.publish(delivered(
                            cpm, context, point.decision.model_dump(mode="json"), point.position, {},
                            partial=True, suffix=f"population-{evaluations}",
                        ))
            return state, quality

        population = []
        initial = space.construct(context)
        if initial is not None:
            population.append(evaluate(initial))
        for _ in range(settings.population * 3):
            if len(population) == settings.population or context.remaining_wall_ns() <= reserve_ns:
                break
            state = space.construct(context, rng)
            if state is not None:
                population.append(evaluate(state))
        if population:
            population = (population * settings.population)[:settings.population]
            for _ in range(settings.generations):
                order = population_order([value for _, value in population], multi)
                parents = [population[index][0] for index in order]
                offspring = []
                for _ in range(settings.population):
                    if context.remaining_wall_ns() <= reserve_ns:
                        break
                    a, b = [parents[min(rng.randrange(len(parents)), rng.randrange(len(parents)))] for _ in range(2)]
                    child = tuple(rng.choice((x, y)) for x, y in zip(a, b))
                    if not space.legal(child):
                        child = a
                        rejected_crossovers += 1
                    for _ in range(settings.mutation_attempts):
                        child = space.neighbor(child, rng)
                    offspring.append(evaluate(child))
                if not offspring:
                    break
                merged = population + offspring
                order = population_order([value for _, value in merged], multi)
                population = [merged[index] for index in order[:settings.population]]
                generations += 1
        diagnostics = {"generations": generations, "candidate_scores": evaluations, "rejected_crossovers": rejected_crossovers}
        limited = context.remaining_wall_ns() <= reserve_ns
        return Outcome("time_limit" if limited else "completed", tuple(archive.values()), diagnostics)
