"""Generate frozen campaigns for the PanelFlow synthetic study using the canonical planner."""

import argparse
from pathlib import Path

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.models.common import Budget, Ref
from algorithm_benchmark.models.experiment import AblationContrast, Campaign, ExecutionControls, MethodSelection
from algorithm_benchmark.models.method import MethodRef
from algorithm_benchmark.models.problem import BenchmarkSuite, SuiteMember
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.serialization import canonical_json
from algorithm_benchmark.statistics import ComparisonSpec
from algorithm_benchmark.tracks.panel.formulation import PARETO_TRACK, ROUTED_TRACK, SCALAR_TRACK, to_cpm
from algorithm_benchmark.tracks.panel.pdm import PanelInput, PhysicalDesign
from algorithm_benchmark.tracks.panel.study import generate_panel, synthetic_rules

TIERS = ("small", "medium", "large")
PILOT = tuple(zip(TIERS, ("congested", "open", "congested"), (41201, 41202, 41203), strict=True))
MAIN = tuple((tier, scenario, 41910 + 2*i + j) for i, tier in enumerate(TIERS)
             for j, scenario in enumerate(("open", "congested")))
TRACKS = {"placement": SCALAR_TRACK, "pareto": PARETO_TRACK, "routing": ROUTED_TRACK}
ARMS = {
    "placement": (
        "panel-greedy", "panel-bottom-left", "panel-sa", "panel-ga", "panel-cp-sat", "panel-milp",
        "panel-greedy-cp", "panel-bl-sa", "panel-bl-control", "panel-ga-cp",
    ),
    "pareto": ("panel-greedy", "panel-cp-sat", "panel-nsga2"),
    "routing": ("panel-channel-once", "panel-channel-proxy", "panel-channel-feedback"),
}
PIPELINES = {
    "panel-greedy-cp", "panel-bl-sa", "panel-bl-control", "panel-ga-cp",
    "panel-channel-once", "panel-channel-proxy", "panel-channel-feedback",
}


def method(name):
    return MethodRef(id=name, version="1", kind="pipeline" if name in PIPELINES else "algorithm")


def contrast(name, baseline, variant, prefix=None):
    return AblationContrast(name=name, baseline=method(baseline), variant=method(variant),
                            design="matched_prefix" if prefix else "equal_budget", prefix_stage=prefix)


def stress(pdm, track, input_scenario):
    record = pdm.model_dump()
    record["id"] += "-stress"
    record["provenance"] = pdm.provenance.model_copy(update={
        "scenario": f"{input_scenario}-stress",
        "evidence": "Fixed held-out case perturbation, synthetic removal by stable identity.",
    })
    if track == "routing":
        channels = pdm.routing
        middle = pdm.width // 2
        nodes = {node.id: node for node in channels.nodes}
        crossing = [
            link for link in channels.links
            if min(nodes[link.start_id].x, nodes[link.end_id].x) < middle <= max(nodes[link.start_id].x, nodes[link.end_id].x)
        ]
        # Prefer a crossing close to the vertical midpoint. Use a stable fallback on sparse graphs.
        removed = min(crossing or channels.links, key=lambda link: (
            abs(nodes[link.start_id].y + nodes[link.end_id].y - pdm.height), link.id,
        ))
        record["routing"] = channels.model_copy(update={"links": tuple(link for link in channels.links if link != removed)})
    else:
        # One absent rail slot nearest the horizontal midpoint. Stable ID breaks ties.
        ix = min((slot for slot in pdm.slots if slot.rail_id), key=lambda slot: (abs(slot.x - pdm.width / 2), slot.id))
        record["slots"] = tuple(slot for slot in pdm.slots if slot.id != ix.id)
    return PhysicalDesign.model_validate(record)


def make_campaign(phase, track, wall_ms, replicates):
    catalog = local_catalog()
    selected_cases = PILOT if phase == "pilot" else MAIN
    if phase == "stress":
        selected_cases = [case for case in MAIN if case[1] == "congested"]
    track_ref = TRACKS[track]
    id = f"journal-{phase}-{track}"
    rules = synthetic_rules()
    designs = tuple(generate_panel(*case) for case in selected_cases)
    if phase == "stress":
        designs = tuple(stress(pdm, track, pdm.provenance.scenario) for pdm in designs)
    instances = tuple(to_cpm(PanelInput(pdm=pdm, rules=rules), pareto=track=="pareto", routed=track=="routing").instance for pdm in designs)
    split = "tuning" if phase == "pilot" else "test"
    suite = BenchmarkSuite(
        id=f"{id}-suite", version="1", description=f"PanelFlow synthetic {phase} {track} cases from independent generator seeds.",
        members=tuple(SuiteMember(
            instance_ref=instance.ref, split=split, stratum=f"{pdm.provenance.tier}-{pdm.provenance.scenario}",
            track_refs=(track_ref,),
        ) for pdm, instance in zip(designs, instances, strict=True)),
        provenance={"split": split, "scope": "synthetic", "case_seeds": [pdm.provenance.generator_seed for pdm in designs]},
    )
    comparisons = ()
    if track == "placement":
        comparisons = (
            contrast("bottom-left-plus-sa", "panel-bottom-left", "panel-bl-sa"),
            contrast("standalone-sa-vs-seeded-sa", "panel-sa", "panel-bl-sa"),
            contrast("charged-bottom-left-prefix", "panel-bl-control", "panel-bl-sa", "construct"),
            contrast("greedy-plus-cp", "panel-greedy", "panel-greedy-cp"),
            contrast("cold-vs-greedy-hinted-cp", "panel-cp-sat", "panel-greedy-cp"),
            contrast("ga-plus-cp", "panel-ga", "panel-ga-cp"),
            contrast("cold-vs-ga-hinted-cp", "panel-cp-sat", "panel-ga-cp"),
        )
    elif track == "routing":
        comparisons = (
            contrast("route-once-vs-feedback", "panel-channel-once", "panel-channel-feedback"),
            contrast("proxy-vs-feedback", "panel-channel-proxy", "panel-channel-feedback"),
            contrast("matched-start-feedback", "panel-channel-proxy", "panel-channel-feedback", "construct"),
        )
    if phase == "stress" and track == "placement":
        arms = ("panel-greedy", "panel-cp-sat", "panel-greedy-cp")
        comparisons = tuple(c for c in comparisons if c.baseline.id in arms and c.variant.id in arms)
    else:
        arms = ARMS[track]
    campaign = Campaign(
        id=id, version="1", suite_ref=suite.ref, track_ref=track_ref, split=split,
        methods=tuple(MethodSelection(method=method(name)) for name in arms),
        budgets=(Budget(axis="wall_time_ns", limit=wall_ms * 1_000_000),), root_seed="410226",
        replicates=replicates, execution_profile_ref=Ref(id="local-sequential", version="1"),
        controls=ExecutionControls(record_checkpoints=True), local_suite=suite, local_instances=instances, ablations=comparisons,
    )
    scales = {
        instance.id: (float(len(pdm.nets) * (pdm.width + pdm.height) + 1), float(len(pdm.components) + 1))
        for instance, pdm in zip(instances, designs, strict=True)
    } if track == "pareto" else {}
    spec = ComparisonSpec(
        endpoint="hypervolume" if scales else "objective",
        test="friedman" if phase == "main" else "descriptive",
        block_assumption="independent_instances" if phase == "main" else "fixed_suite",
        seed="410226", resamples=3000, pareto_scales=scales,
    )
    return Planner(catalog).compile(campaign), spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("pilot", "main", "stress"))
    parser.add_argument("track", choices=tuple(TRACKS))
    parser.add_argument("--wall-ms", type=int, required=True)
    parser.add_argument("--replicates", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan, spec = make_campaign(args.phase, args.track, args.wall_ms, args.replicates)
    args.output.mkdir(parents=True, exist_ok=False)
    for filename, data in (("campaign.json", plan.campaign), ("analysis-profile.json", spec), ("plan.json", plan)):
        (args.output / filename).write_bytes(canonical_json(data) + b"\n")
    print(f"{len(plan.experiments)} planned trials in {args.output}")


if __name__ == "__main__":
    main()
