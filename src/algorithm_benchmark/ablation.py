"""Registered strip hybrids and frozen equal-budget/matched-prefix contrasts."""

from .errors import BenchmarkError
from .models.common import InlinePayload, Ref
from .models.experiment import AblationContrast, Campaign, MethodSelection
from .models.method import MemeticSchedule, MethodRef, PipelineAllocation, PipelineEdge, PipelineStage, PipelineVersion
from .models.problem import BenchmarkSuite, ComplexityVector, ProblemInstance, ReferenceValue, SuiteMember
from .pipeline import RETENTION, SELECTION
from .registry import Catalog
from .tracks.refinement import ORDER_SEED, PLACEMENT_HINT, PLACEMENT_SEED, register_refinement
from .tracks.strip import FORMULATION


def ref(name: str) -> Ref:
    return Ref(id=name, version="1")


def stage(name, method, milliseconds: int | None, *, inputs=(), outputs=("candidate",), required=(), **params) -> PipelineStage:
    return PipelineStage(id=name, algorithm_ref=ref(method), wall_cap_ns=None if milliseconds is None else milliseconds * 1_000_000,
                         inputs=inputs, outputs=outputs, required_handoffs=required, parameters=params)


def edge(source, target, port, transform, source_port="candidate") -> PipelineEdge:
    return PipelineEdge(from_stage=source, from_port=source_port, to_stage=target, to_port=port, transform_ref=transform)


def pipeline(name, scheduler, stages, edges, **settings) -> PipelineVersion:
    return PipelineVersion(
        id=name, version="1", scheduler=scheduler, stages=stages, edges=edges,
        allocation=PipelineAllocation(finalization_reserve_ns=30_000_000),
        selection_policy_ref=SELECTION, retention_policy_ref=RETENTION,
        failure_policy="retain_last_eligible_checkpoint", **settings,
    )


def strip_pipelines() -> tuple[PipelineVersion, ...]:
    bl = stage("construct", "bottom-left", 120)
    ga = stage("evolve", "strip-ga", 650, outputs=("candidate", "genome"))
    ls = stage("local", "strip-order-local", 85, inputs=("order_seed",), outputs=("candidate", "genome"))
    cp = stage("repair", "strip-cp-refine", 1400, inputs=("placement_hint",))
    anneal = edge("construct", "refine", "placement_seed", PLACEMENT_SEED)
    improve = edge("evolve", "local", "order_seed", ORDER_SEED, source_port="genome")
    repair = edge("evolve", "repair", "placement_hint", PLACEMENT_HINT)
    memetic = MemeticSchedule(parent_stage="evolve", local_stage="local", every_generations=4)
    agents = (
        stage("explore", "strip-sa", 240, inputs=("placement_seed",), initial_temperature=3.0),
        stage("polish", "strip-sa", 240, inputs=("placement_seed",), initial_temperature=.8),
    )
    return (
        pipeline("strip-bl-sa", "sequential", (bl, stage(
            "refine", "strip-sa", 470, inputs=("placement_seed",), required=("placement_seed",),
        )),
                 (anneal,)),
        pipeline("strip-bl-control", "sequential",
                 (bl, stage("refine", "strip-sa", 470, inputs=("placement_seed",), required=("placement_seed",), steps=0)), (anneal,)),
        pipeline("strip-ga-memetic", "memetic", (ga, ls), (improve,), memetic=memetic, max_invocations=3),
        pipeline("strip-ga-cp", "solver_assisted", (ga, cp), (repair,)),
        pipeline("strip-ga-memetic-cp", "memetic", (ga, ls, cp), (improve, repair),
                 memetic=memetic, max_invocations=3),
        pipeline("strip-cooperative-sa", "cooperative", agents, (
            edge("explore", "polish", "placement_seed", PLACEMENT_SEED),
            edge("polish", "explore", "placement_seed", PLACEMENT_SEED),
        ), max_invocations=4),
    )


def register_hybrids(catalog: Catalog) -> None:
    register_refinement(catalog)
    for definition in strip_pipelines():
        catalog.pipelines.register(definition)
    items = ((4, 1), (3, 1), (4, 3), (2, 3), (1, 2), (2, 1))
    case = ProblemInstance(
        id="strip-order-sensitive", version="1", definition_ref=FORMULATION,
        input=InlinePayload(value={
            "width": 6, "height_cap": 11, "unit": "cell", "rotation": "fixed",
            "items": [{"id": str(index), "w": w, "h": h} for index, (w, h) in enumerate(items)],
        }),
        features=("rectangles", "exact_integer_grid", "fixed_orientation"),
        complexity=ComplexityVector(
            objects=len(items), decision_variables=2 * len(items), hard_constraint_families=3,
            soft_constraint_families=0, objectives=1, geometry_vertices=4 * len(items),
        ),
        references=(ReferenceValue(
            kind="proven_optimum", objective_key="height", source="synthetic-strip-anchor", source_version="1",
            value=InlinePayload(value=5),
            proof=InlinePayload(value={
                "argument": "Area lower bound ceil(29/6)=5.",
                "witness": {"placements": [
                    {"id": str(index), "x": x, "y": y}
                    for index, (x, y) in enumerate(((1, 0), (0, 1), (2, 2), (0, 2), (5, 0), (3, 1)))
                ]},
            }),
        ),), provenance={"source": "phase-5-synthetic-order-sensitive"},
        unit="cell", coordinate_frame="x-right-y-up-origin-bottom-left",
    )
    catalog.instances.register(case)
    catalog.suites.register(BenchmarkSuite(
        id="strip-hybrids", version="1", description="Two exact strip anchors, including an order-sensitive case.",
        members=(
            SuiteMember(instance_ref=ref("strip-shared-row"), split="test", stratum="shared-row", track_refs=(ref("strip-wall"),)),
            SuiteMember(instance_ref=case.ref, split="test", stratum="order-sensitive", track_refs=(ref("strip-wall"),)),
        ),
    ))


def generate_ablation(template: Campaign, family: str) -> Campaign:
    """Declare comparable arms without changing the template's cases, limits or replicates."""
    registrants = {p.id for p in strip_pipelines()}
    group = {
        "sequential": (
            ("constructor-vs-annealing", "bottom-left", "strip-bl-sa", None),
            ("charged-matched-prefix", "strip-bl-control", "strip-bl-sa", "construct"),
        ),
        "genetic": (
            ("ga-local-search", "strip-ga", "strip-ga-memetic", None),
            ("ga-solver-refinement", "strip-ga", "strip-ga-cp", None),
            ("memetic-solver-refinement", "strip-ga-memetic", "strip-ga-memetic-cp", None),
            ("hinted-vs-cold-solver", "cp-sat-strip", "strip-ga-cp", None),
        ),
        "cooperative": (("cooperative-vs-single-agent", "strip-sa", "strip-cooperative-sa", None),),
    }
    definitions = [contrast for contrasts in group.values() for contrast in contrasts] if family == "all" else group[family]
    methods = {}
    contrasts = []
    for name, baseline, variant, prefix in definitions:
        for id in (baseline, variant):
            methods[id] = MethodRef(id=id, version="1", kind="pipeline" if id in registrants else "algorithm")
        contrasts.append(AblationContrast(
            name=name, baseline=methods[baseline], variant=methods[variant],
            design="matched_prefix" if prefix else "equal_budget", prefix_stage=prefix,
        ))
    configured = {selection.method: selection for selection in template.methods}
    if len(configured) != len(template.methods):
        raise BenchmarkError("Ablation generation expects one parameter profile per comparison arm")
    return Campaign.model_validate({
        **template.model_dump(),
        "methods": tuple(configured.get(method, MethodSelection(method=method)) for method in methods.values()),
        "ablations": tuple(contrasts),
    })
