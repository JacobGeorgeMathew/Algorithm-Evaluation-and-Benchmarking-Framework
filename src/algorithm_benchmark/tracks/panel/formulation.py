"""Panel CPM mapping, independent geometry audit and common channel measurements."""

from collections import Counter, defaultdict
from heapq import heappop, heappush
from itertools import combinations

from pydantic import BaseModel

from ...errors import BenchmarkError
from ...models.common import InlinePayload, Ref
from ...models.experiment import EvaluationProfile, MetricProfile
from ...models.measurement import MetricDefinition
from ...models.problem import (
    CPM, BenchmarkTrack, ComplexityVector, ConstraintSpec, GraphComplexity, ObjectiveSpec,
    ProblemClass, ProblemDefinition, ProblemInstance, VariableSpec,
)
from ...models.solution import ConstraintResult, ObjectiveValue, ValidationResult
from ...registry import Catalog
from ...serialization import canonical_json, decode_model, sha256_json
from .pdm import (
    Assignment, Component, LayoutSource, MountedComponent, PanelDecision, PanelInput, PanelLayout, RoutingGraph, Slot,
    Terminal, contains, indexed, separation,
)

PANEL_CLASS = ProblemClass(
    id="electrical_panel_placement", version="1", name="Electrical panel slot layout",
    category="engineering", description="Assign fixed-orientation rectangular components to declared mounting slots.",
)
SCALAR = Ref(id="panel_slot_wire", version="1")
PARETO = Ref(id="panel_slot_wire_zoning", version="1")
ROUTED = Ref(id="panel_slot_channel_length", version="1")
SCALAR_TRACK = Ref(id="panel-wall", version="1")
PARETO_TRACK = Ref(id="panel-pareto-wall", version="1")
ROUTED_TRACK = Ref(id="panel-channel-wall", version="1")
HARD_RULES = ("coverage", "enclosure", "mounting", "required_zone", "keepout", "component_clearance")
WIRE = ObjectiveSpec(key="wire_proxy_mm", sense="min", unit="mm", evaluator_key="terminal_manhattan")
ZONING = ObjectiveSpec(key="preferred_zone_misses", sense="min", unit="count", evaluator_key="preferred_zones")
CHANNEL = ObjectiveSpec(key="channel_length_mm", sense="min", unit="mm", evaluator_key="complete_channel_routes")


def formulation(pareto: bool, *, routed: bool = False) -> ProblemDefinition:
    ref = ROUTED if routed else PARETO if pareto else SCALAR
    hard_rules = (*HARD_RULES, "complete_channel_routes") if routed else HARD_RULES
    return ProblemDefinition(
        **ref.model_dump(), class_ref=PANEL_CLASS.ref,
        description="Fixed-orientation integer-millimetre slot assignment with explicit mounting, geometry and zone rules.",
        instance_schema_ref=Ref(id="panel-input", version="1"),
        decision_schema_ref=Ref(id="panel-slot-assignment", version="1"),
        evaluator_ref=Ref(id="panel-layout-audit", version="1"),
        variables=(VariableSpec(key="slot_by_component", domain="placement", repeat_over="components"),),
        objectives=(CHANNEL,) if routed else (WIRE, ZONING) if pareto else (WIRE,),
        constraints=tuple(ConstraintSpec(
            key=key, kind="rule_family", hardness="hard", unit="count", evaluator_key=key,
        ) for key in hard_rules) + (
            ConstraintSpec(key="preferred_zone", kind="rule_family", hardness="soft", unit="count", evaluator_key="preferred_zones"),
        ),
    )


def to_cpm(data: PanelInput, *, pareto: bool = False, routed: bool = False) -> CPM:
    data = PanelInput.model_validate(data)
    pdm = data.pdm
    if routed and (pareto or pdm.routing is None):
        raise BenchmarkError("The routed scalar track requires a declared channel graph")
    definition = formulation(pareto, routed=routed)
    # Partition at rectangle x-edges to compute exact union area even for overlapping keepouts.
    x_edges = sorted({x for keepout in pdm.keepouts for x in (keepout.x, keepout.x + keepout.width)})
    obstacle_area = 0
    for start, end in zip(x_edges, x_edges[1:]):
        top = 0
        for low, high in sorted((r.y, r.y + r.height) for r in pdm.keepouts if r.x <= start < r.x + r.width):
            obstacle_area += (end - start) * max(0, high - max(low, top))
            top = max(top, high)
    count = len(pdm.components)
    n = len(pdm.routing.nodes) if pdm.routing else 0
    edges = len(pdm.routing.links) if pdm.routing else 0
    instance = ProblemInstance(
        id=f"{pdm.id}-channel" if routed else f"{pdm.id}-pareto" if pareto else pdm.id,
        version=pdm.revision, definition_ref=definition.ref,
        input=InlinePayload(value=data.model_dump(mode="json")),
        features=("fixed_orientation", "mounting_slots", "functional_zones") + (("routing_graph",) if n else ()),
        complexity=ComplexityVector(
            objects=count, decision_variables=count, hard_constraint_families=len(HARD_RULES) + int(routed),
            soft_constraint_families=1, objectives=len(definition.objectives),
            graph=GraphComplexity(nodes=n, edges=edges, directed=False, density=2 * edges / (n * (n - 1)) if n > 1 else 0) if n else None,
            geometry_vertices=4 * (1 + count + len(pdm.zones) + len(pdm.keepouts)),
            choice_counts_by_group={"slots": len(pdm.slots), "rails": len(pdm.rails), "zones": len(pdm.zones)},
            obstacle_density=obstacle_area / (pdm.width * pdm.height),
            extra_descriptors={
                "terminal_nets": len(pdm.nets), "keepouts": len(pdm.keepouts), "pairwise_clearance_checks": count * (count - 1) // 2,
                "required_zone_assignments": sum(bool(c.required_zones) for c in pdm.components),
                "preferred_zone_assignments": sum(bool(c.preferred_zones) for c in pdm.components),
                "eligible_slots": sum(len(slots) for slots in choices(data).values()),
                "footprint_mm2_min": min(c.width * c.height for c in pdm.components),
                "footprint_mm2_max": max(c.width * c.height for c in pdm.components),
            },
        ),
        provenance={
            **pdm.provenance.model_dump(mode="json"), "pdm_ref": {"id": pdm.id, "version": pdm.revision},
            "pdm_sha256": sha256_json(pdm), "rule_profile_sha256": sha256_json(data.rules),
        },
        unit="mm", coordinate_frame=pdm.frame, rule_profile_ref=data.rules.ref,
    )
    return CPM(problem_class=PANEL_CLASS, problem_definition=definition, instance=instance)


def panel_input(cpm: CPM) -> PanelInput:
    if cpm.problem_definition.ref not in (SCALAR, PARETO, ROUTED) or cpm.instance.input.kind != "inline":
        raise BenchmarkError("Panel adapters require an inline instance of a panel slot formulation")
    result = decode_model(PanelInput, canonical_json(cpm.instance.input.value))
    if cpm.problem_definition.ref == ROUTED and result.pdm.routing is None:
        raise BenchmarkError("The routed scalar track requires a declared channel graph")
    return result


def preferred_miss(part: Component, box, zones) -> int:
    return int(bool(part.preferred_zones) and not any(contains(zones[zone].box, box) for zone in part.preferred_zones))


def choices(data: PanelInput) -> dict[str, tuple[Slot, ...]]:
    """Filter slot domains before search. Independent audit still checks any assignment."""
    pdm = data.pdm
    zones, rails = indexed(pdm.zones), indexed(pdm.rails)
    domains = {}
    for part in pdm.components:
        available = []
        for slot in pdm.slots:
            box = part.box_at(slot)
            if not contains(pdm.box, box):
                continue
            if part.mounting == "din":
                if slot.rail_id not in part.allowed_rails or box[2] > rails[slot.rail_id].x_end:
                    continue
            elif slot.rail_id is not None:
                continue
            if part.required_zones and not any(contains(zones[zone].box, box) for zone in part.required_zones):
                continue
            if any(separation(box, rect.box) < data.rules.keepout_clearance.mm for rect in pdm.keepouts):
                continue
            available.append(slot)
        domains[part.id] = tuple(sorted(available, key=lambda slot: (slot.y, slot.x, slot.id)))
    return domains


def wire_cost(assigned: dict[str, Slot], nets, terminals) -> int:
    cost = 0
    for net in nets:
        first, second = net.endpoints
        a, b = assigned.get(first.component_id), assigned.get(second.component_id)
        if a is None or b is None:
            continue
        t, u = terminals[first.component_id][first.terminal_id], terminals[second.component_id][second.terminal_id]
        cost += abs(a.x + t.x - b.x - u.x) + abs(a.y + t.y - b.y - u.y)
    return cost


def adjacency(graph: RoutingGraph) -> dict:
    nodes = indexed(graph.nodes)
    connected = defaultdict(list)
    for link in graph.links:
        a, b = nodes[link.start_id], nodes[link.end_id]
        distance, axis = abs(a.x - b.x) + abs(a.y - b.y), int(a.x == b.x)
        connected[a.id].append((b.id, distance, axis, link.id))
        connected[b.id].append((a.id, distance, axis, link.id))
    return connected


def route_net(connected: dict, start: str, end: str) -> tuple[int, int, tuple[str, ...]] | None:
    queue = [(0, 0, (), start, -1)]
    visited = set()
    while queue:
        length, turns, links, node, last_axis = heappop(queue)
        if (node, last_axis) in visited:
            continue
        visited.add((node, last_axis))
        if node == end:
            return length, turns, links
        for target, distance, axis, link_id in connected[node]:
            if (target, axis) not in visited:
                heappush(queue, (length + distance, turns + int(last_axis not in (-1, axis)), (*links, link_id), target, axis))
    return None


def panel_measurements(data: PanelInput, assigned: dict[str, Slot], wire: int, misses: int) -> dict:
    pdm = data.pdm
    groups = defaultdict(list)
    rail_used = Counter()
    for part in pdm.components:
        slot = assigned[part.id]
        if slot.rail_id:
            rail_used[slot.rail_id] += part.width
        if part.functional_group:
            groups[part.functional_group].append((2 * slot.x + part.width, 2 * slot.y + part.height))
    distances = [
        (abs(x - u) + abs(y - v)) / 2 for group in groups.values()
        for (x, y), (u, v) in combinations(group, 2)
    ]
    available = sum(rail.x_end - rail.x_start for rail in pdm.rails)
    metrics = {
        "wire_proxy_mm": wire, "preferred_zone_misses": misses,
        "din_rail_occupied_mm": sum(rail_used.values()), "din_rail_available_mm": available,
        "din_rail_utilization": sum(rail_used.values()) / available if available else None,
        "din_rail_occupied_by_id_mm": {rail.id: rail_used[rail.id] for rail in pdm.rails},
        "functional_group_mean_distance_mm": sum(distances) / len(distances) if distances else None,
        "functional_group_pairs": len(distances),
        "routed_nets": None, "unrouted_nets": None, "channel_length_mm": None, "routing_turns": None,
    }
    if pdm.routing is not None:
        connected = adjacency(pdm.routing)
        routes = {}
        for net in pdm.nets:
            first, second = net.endpoints
            start = assigned[first.component_id].outlet_id
            end = assigned[second.component_id].outlet_id
            path = route_net(connected, start, end)
            routes[net.id] = None if path is None else {
                "length_mm": path[0], "turns": path[1], "links": list(path[2]), "start": start, "end": end,
            }
        delivered = [route for route in routes.values() if route is not None]
        metrics.update(
            routes=routes, routed_nets=len(delivered), unrouted_nets=len(routes) - len(delivered),
            channel_length_mm=sum(route["length_mm"] for route in delivered) if delivered else None,
            routing_turns=sum(route["turns"] for route in delivered) if delivered else None,
        )
    return metrics


class PanelEvaluator:
    def validate_and_score(self, cpm: CPM, decisions: BaseModel, profile: EvaluationProfile) -> ValidationResult:
        data = panel_input(cpm)
        pdm = data.pdm
        decision = PanelDecision.model_validate(decisions)
        parts, slots, rails, zones = map(indexed, (pdm.components, pdm.slots, pdm.rails, pdm.zones))
        counts = Counter(item.component_id for item in decision.placements)
        violations = Counter()
        violations["coverage"] = len(parts.keys() - counts.keys()) + sum(
            count - int(component_id in parts) for component_id, count in counts.items()
        )
        assigned = {}
        boxes = []
        misses = 0
        for assignment in decision.placements:
            part, slot = parts.get(assignment.component_id), slots.get(assignment.slot_id)
            if part is None:
                continue
            if slot is None:
                violations["mounting"] += 1
                continue
            assigned[part.id] = slot
            box = part.box_at(slot)
            boxes.append(box)
            if not contains(pdm.box, box):
                violations["enclosure"] += 1
            rail = rails.get(slot.rail_id)
            if part.mounting == "din":
                if rail is None or rail.id not in part.allowed_rails or not (rail.x_start <= box[0] and box[2] <= rail.x_end and rail.y == box[1]):
                    violations["mounting"] += 1
            elif rail is not None:
                violations["mounting"] += 1
            if part.required_zones and all(not contains(zones[zone_id].box, box) for zone_id in part.required_zones):
                violations["required_zone"] += 1
            violations["keepout"] += sum(separation(box, obstacle.box) < data.rules.keepout_clearance.mm for obstacle in pdm.keepouts)
            misses += preferred_miss(part, box, zones)
        violations["component_clearance"] = sum(
            separation(left, right) < data.rules.component_clearance.mm for left, right in combinations(boxes, 2)
        )
        feasible = not any(violations.values())
        violations["preferred_zone"] = misses
        results = tuple(ConstraintResult(
            key=key, hardness="soft" if key == "preferred_zone" else "hard",
            unit="count", outcome="violated" if violations[key] else "satisfied", violation=violations[key],
        ) for key in (*HARD_RULES, "preferred_zone"))
        if not feasible:
            if cpm.problem_definition.ref == ROUTED:
                results += (ConstraintResult(
                    key="complete_channel_routes", outcome="not_applicable", violation=None, unit="count",
                    evidence="Routing is assessed after legal placement.",
                ),)
            return ValidationResult(feasibility="infeasible", constraint_results=results)
        wire = wire_cost(assigned, pdm.nets, {part.id: indexed(part.terminals) for part in pdm.components})
        if cpm.problem_definition.ref == ROUTED:
            measurements = panel_measurements(data, assigned, wire, misses)
            unrouted = measurements["unrouted_nets"]
            results += (ConstraintResult(
                key="complete_channel_routes", outcome="violated" if unrouted else "satisfied",
                violation=unrouted, unit="count",
            ),)
            values = () if unrouted else (ObjectiveValue(key=CHANNEL.key, value=measurements[CHANNEL.key], unit="mm"),)
            return ValidationResult(feasibility="infeasible" if unrouted else "feasible", objectives=values,
                                    constraint_results=results, measurements=measurements)
        objectives = (ObjectiveValue(key=WIRE.key, unit="mm", value=wire),)
        if cpm.problem_definition.ref == PARETO:
            objectives += (ObjectiveValue(key=ZONING.key, unit="count", value=misses),)
        measurements = {} if profile.settings.get("audit_mode") == "online" else panel_measurements(data, assigned, wire, misses)
        return ValidationResult(feasibility="feasible", objectives=objectives, constraint_results=results, measurements=measurements)


class PDMAdapter:
    """Map slot decisions both ways while checking identity, geometry and source digests."""

    to_cpm = staticmethod(to_cpm)

    def export_layout(self, cpm: CPM, decision: PanelDecision, *, source: LayoutSource | None = None) -> PanelLayout:
        data = panel_input(cpm)
        pdm = data.pdm
        result = PanelEvaluator().validate_and_score(
            cpm, decision, EvaluationProfile(id="panel-layout-export", version="1", evaluator_ref=cpm.problem_definition.evaluator_ref,
                                             settings={"audit_mode": "online"}),
        )
        if result.feasibility != "feasible":
            raise BenchmarkError("Physical layout export requires an independently feasible decision")
        parts, slots = indexed(pdm.components), indexed(pdm.slots)
        placements = []
        for placement in sorted(decision.placements, key=lambda item: item.component_id):
            part, slot = parts[placement.component_id], slots[placement.slot_id]
            placements.append(MountedComponent(
                **placement.model_dump(), x=slot.x, y=slot.y, orientation_deg=part.orientation_deg,
                rail_id=slot.rail_id, functional_group=part.functional_group,
                zone_ids=tuple(sorted(zone.id for zone in pdm.zones if contains(zone.box, part.box_at(slot)))),
                terminals=tuple(Terminal(id=t.id, x=slot.x + t.x, y=slot.y + t.y) for t in part.terminals),
            ))
        return PanelLayout(
            pdm_ref=Ref(id=pdm.id, version=pdm.revision), pdm_sha256=sha256_json(pdm),
            rule_profile_ref=data.rules.ref, rule_profile_sha256=sha256_json(data.rules),
            placements=tuple(placements), nets=pdm.nets, source=source,
        )

    def to_decision(self, cpm: CPM, layout: PanelLayout) -> PanelDecision:
        decision = PanelDecision(placements=tuple(
            Assignment(component_id=item.component_id, slot_id=item.slot_id)
            for item in sorted(layout.placements, key=lambda item: item.component_id)
        ))
        exported = self.export_layout(cpm, decision, source=layout.source)
        if layout.model_copy(update={"placements": tuple(sorted(layout.placements, key=lambda item: item.component_id))}) != exported:
            raise BenchmarkError("Layout identity, geometry or connectivity disagrees with its PDM and rule profile")
        return decision


def register_formulations(catalog: Catalog) -> None:
    catalog.classes.register(PANEL_CLASS)
    evaluator_ref = formulation(False).evaluator_ref
    profile = EvaluationProfile(id="panel-audit", version="1", evaluator_ref=evaluator_ref)
    catalog.evaluation_profiles.register(profile)
    catalog.evaluators.register(evaluator_ref, PanelEvaluator())
    catalog.instance_schemas.register(formulation(False).instance_schema_ref, PanelInput)
    catalog.decision_schemas.register(formulation(False).decision_schema_ref, PanelDecision)
    metrics = []
    for key, unit, formula in (
        ("wire_proxy_mm", "mm", "Sum of Manhattan distances between connected terminal pairs."),
        ("preferred_zone_misses", "count", "Components outside all of their declared preferred zones."),
        ("din_rail_utilization", "fraction", "Occupied component width divided by the declared rail length."),
        ("functional_group_mean_distance_mm", "mm", "Mean Manhattan centre distance over declared within-group pairs."),
        ("channel_length_mm", "mm", "Sum of shortest channel path lengths over routed nets."),
        ("routing_turns", "count", "Channel path axis changes over routed nets."),
        ("unrouted_nets", "count", "Nets whose outlet nodes are disconnected in the declared routing graph."),
    ):
        metric = MetricDefinition(id=key, version="1", scope="solution", unit=unit, formula=formula,
                                  applicable_formulations=(SCALAR, PARETO))
        metrics.append(metric.ref)
        catalog.metrics.register(metric)
    metric_profile = MetricProfile(id="panel-metrics", version="1", metric_refs=tuple(metrics))
    catalog.metric_profiles.register(metric_profile)
    for pareto, track_ref in ((False, SCALAR_TRACK), (True, PARETO_TRACK)):
        definition = formulation(pareto)
        catalog.formulations.register(definition)
        catalog.tracks.register(BenchmarkTrack(
            **track_ref.model_dump(), formulation_refs=(definition.ref,), budget_axis="wall_time_ns",
            evaluation_profile_ref=profile.ref, metric_profile_ref=metric_profile.ref,
        ))
    route_definition = formulation(False, routed=True)
    catalog.formulations.register(route_definition)
    routed_metrics = MetricProfile(id="panel-channel-metrics", version="1", metric_refs=tuple(
        Ref(id=key, version="2") for key in ("channel_length_mm", "routing_turns", "unrouted_nets")
    ))
    for ref, unit, formula in zip(routed_metrics.metric_refs, ("mm", "count", "count"), (
        "Length of complete required routes on the fixed channel graph",
        "Axis changes on delivered paths", "Required nets lacking a path",
    ), strict=True):
        catalog.metrics.register(MetricDefinition(**ref.model_dump(), scope="solution", unit=unit, formula=formula,
                                                  applicable_formulations=(ROUTED,)))
    catalog.metric_profiles.register(routed_metrics)
    catalog.tracks.register(BenchmarkTrack(
        **ROUTED_TRACK.model_dump(), formulation_refs=(ROUTED,), budget_axis="wall_time_ns",
        evaluation_profile_ref=profile.ref, metric_profile_ref=routed_metrics.ref,
    ))
