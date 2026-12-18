"""Reproducible synthetic PDM instances and portable comparison campaigns."""

from itertools import combinations, pairwise
from random import Random

from ...errors import BenchmarkError
from ...models.common import Budget, Ref
from ...models.experiment import AblationContrast, Campaign, ExecutionControls, MethodSelection
from ...models.method import MethodRef
from ...models.problem import BenchmarkSuite, SuiteMember
from ...serialization import sha256_json
from .algorithms import CP_SAT, GREEDY, HYBRID
from .formulation import PARETO_TRACK, SCALAR_TRACK, to_cpm
from .pdm import (
    ChannelLink, ChannelNode, Component, Endpoint, GapRule, Keepout, Net, PanelInput, PhysicalDesign, Provenance,
    Rail, Rect, RoutingGraph, RuleProfile, RuleSource, Slot, Terminal, crosses,
)

GENERATOR = "synthetic-panel-grid"
GENERATOR_VERSION = "1"


def synthetic_rules() -> RuleProfile:
    source = RuleSource(kind="synthetic_placeholder", reference="Synthetic panel-grid recipe for controlled research", revision="1")
    return RuleProfile(
        id="synthetic-panel-rules", version="1", classification="synthetic",
        component_clearance=GapRule(mm=2, source=source), keepout_clearance=GapRule(mm=1, source=source),
    )


def generate_panel(tier: str, scenario: str, seed: int) -> PhysicalDesign:
    if tier not in ("small", "medium", "large") or scenario not in ("open", "congested") or not 0 <= seed < 2**63:
        raise BenchmarkError("Panel recipe requires a known tier, scenario and unsigned 63-bit seed")
    columns, rail_count, count = {"small": (4, 2, 6), "medium": (5, 3, 12), "large": (6, 4, 20)}[tier]
    dense = scenario == "congested"
    rng = Random(f"{GENERATOR}/{GENERATOR_VERSION}/{tier}/{scenario}/{seed}")
    pitch_x, pitch_y = 25, 36
    width, height = columns * pitch_x + 8, (rail_count + 1) * pitch_y
    rail_ys = [8 + pitch_y * row for row in range(rail_count)]
    xs = [5 + pitch_x * column for column in range(columns)]
    ys = [*rail_ys, 8 + pitch_y * rail_count]
    rails = tuple(Rail(id=f"rail-{row}", x_start=5, x_end=width - 3, y=y) for row, y in enumerate(rail_ys))
    split = xs[columns // 2] - 2
    zones = (
        Rect(id="left", x=0, y=0, width=split, height=height),
        Rect(id="right", x=split, y=0, width=width - split, height=height),
    )
    slots = tuple(Slot(id=f"slot-{row}-{col}", x=x, y=y, rail_id=rails[row].id if row < rail_count else None,
                       outlet_id=f"node-{row}-{col}") for row, y in enumerate(ys) for col, x in enumerate(xs))
    available_din = [slot for slot in slots if slot.rail_id is not None]
    available_plate = [slot for slot in slots if slot.rail_id is None]
    plate_count = max(1, count // 5)
    anchors = rng.sample(available_din, count - plate_count) + rng.sample(available_plate, plate_count)
    rng.shuffle(anchors)
    parts = []
    for index, slot in enumerate(anchors):
        w, h = (rng.randint(9, 21), rng.randint(12, 22)) if dense else (rng.randint(10, 16), rng.randint(9, 16))
        zone = "left" if slot.x < split else "right"
        compatible = tuple(
            rail.id for rail in rails if slot.rail_id and (rail.id == slot.rail_id or not dense or rng.random() < .45)
        )
        required = (zone,) if rng.random() < (.55 if dense else .24) else ()
        preferred = (rng.choice(("left", "right")),) if index % 3 != 0 else ()
        parts.append(Component(
            id=f"device-{index+1:02d}", width=w, height=h, orientation_deg=0,
            mounting="din" if slot.rail_id else "plate", allowed_rails=compatible, required_zones=required,
            preferred_zones=preferred, functional_group=f"function-{index % max(2, count // 4)}",
            terminals=(Terminal(id="in", x=1, y=3), Terminal(id="out", x=w - 1, y=h - 3)),
        ))
    # Obstacles occupy the horizontal channel between two mounting rows, leaving a feasible planted layout.
    obstacle_rows = min(rail_count, 3) if dense else 1
    keepouts = tuple(
        Keepout(id=f"obstacle-{row}-{index}", x=xs[col]-2, y=ys[row]+24, width=10 if dense else 5,
                height=8 if dense else 4, blocks_routing=True)
        for row in range(obstacle_rows)
        for index, col in enumerate(rng.sample(range(columns), max(1, columns // 2) if dense else 1))
    )
    grid = [[ChannelNode(id=f"node-{row}-{col}", x=x, y=y - 3)
             for col, x in enumerate(xs)] for row, y in enumerate(ys)]
    possible = [link for track in (*grid, *zip(*grid)) for link in pairwise(track)]
    links = tuple(
        ChannelLink(id=f"link-{index}", start_id=a.id, end_id=b.id) for index, (a, b) in enumerate(possible)
        if not any(crosses(obstacle, a, b) for obstacle in keepouts)
    )
    net_pairs = list(pairwise(range(count)))
    additional = sorted(set(combinations(range(count), 2)) - set(net_pairs))
    net_pairs += rng.sample(additional, count // 2 if dense else max(1, count // 6))
    nets = tuple(Net(id=f"net-{index+1:02d}", endpoints=(
        Endpoint(component_id=parts[a].id, terminal_id="out"), Endpoint(component_id=parts[b].id, terminal_id="in"),
    )) for index, (a, b) in enumerate(net_pairs))
    return PhysicalDesign(
        schema_version="panel-pdm/1.0", id=f"panel-{tier}-{scenario}-{seed}", revision=GENERATOR_VERSION,
        unit="mm", frame="bottom_left_xy", width=width, height=height,
        provenance=Provenance(
            kind="synthetic", source_id=GENERATOR, revision=GENERATOR_VERSION, redistribution="approved",
            evidence="Seeded public geometry and synthetic connectivity from the panel-grid recipe.",
            tier=tier, scenario=scenario, generator_seed=seed,
        ),
        rule_profile_ref=synthetic_rules().ref, components=tuple(parts), slots=slots, rails=rails, zones=zones,
        keepouts=keepouts, nets=nets, routing=RoutingGraph(nodes=tuple(node for row in grid for node in row), links=links),
    )


def panel_campaign(
    pdms: tuple[PhysicalDesign, ...], rules: RuleProfile, *, id: str, version: str,
    seeds: str, replicates: int, wall_ms: int, pareto: bool,
) -> Campaign:
    if any(pdm.provenance.redistribution != "approved" for pdm in pdms):
        raise BenchmarkError("Portable panel campaigns require PDM redistribution approval because reports include frozen inputs")
    if len({(pdm.id, pdm.revision) for pdm in pdms}) != len(pdms):
        raise BenchmarkError("Repeated PDM identity and revision in panel campaign")
    cpms = [to_cpm(PanelInput(pdm=pdm, rules=rules), pareto=pareto)
            for pdm in sorted(pdms, key=lambda item: (item.id, item.revision))]
    instances = tuple(cpm.instance for cpm in cpms)
    track = PARETO_TRACK if pareto else SCALAR_TRACK
    members = tuple(SuiteMember(
        instance_ref=instance.ref, split="test", stratum=f"{instance.provenance['tier'] or 'project'}-{instance.provenance['scenario'] or 'case'}",
        track_refs=(track,),
    ) for instance in instances)
    suite = BenchmarkSuite(
        id=f"{id}-suite", version=version, description="Versioned panel slot benchmark instances with frozen PDM and rule inputs.",
        members=members, provenance={"rule_profile_sha256": sha256_json(rules), "objective_track": track.id},
    )
    greedy = MethodRef(id=GREEDY, version="1", kind="algorithm")
    cp = MethodRef(id=CP_SAT, version="1", kind="algorithm")
    hybrid = MethodRef(id=HYBRID, version="1", kind="pipeline")
    methods = (greedy, cp) if pareto else (greedy, cp, hybrid)
    return Campaign(
        id=id, version=version, suite_ref=suite.ref, track_ref=track, split="test",
        methods=tuple(MethodSelection(method=method) for method in methods),
        budgets=(Budget(axis="wall_time_ns", limit=wall_ms * 1_000_000),), root_seed=seeds, replicates=replicates,
        execution_profile_ref=Ref(id="local-sequential", version="1"), controls=ExecutionControls(record_checkpoints=True),
        local_suite=suite, local_instances=instances,
        ablations=() if pareto else (
            AblationContrast(name="constructor-vs-refinement", baseline=greedy, variant=hybrid, design="equal_budget"),
            AblationContrast(name="cold-vs-hinted-solver", baseline=cp, variant=hybrid, design="equal_budget"),
        ),
    )
