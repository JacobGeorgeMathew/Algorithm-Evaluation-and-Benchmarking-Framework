"""Canonical integer-grid strip formulation and independent geometry audit."""

from collections import Counter
from itertools import combinations
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from ..errors import BenchmarkError
from ..models.common import Identifier, InlinePayload, Model, Ref
from ..models.experiment import EvaluationProfile, MetricProfile
from ..models.measurement import MetricDefinition
from ..models.problem import (
    CPM, BenchmarkSuite, BenchmarkTrack, ComplexityVector, ConstraintSpec, ObjectiveSpec, ProblemClass,
    ProblemDefinition, ProblemInstance, ReferenceValue, SuiteMember, VariableSpec,
)
from ..models.solution import ConstraintResult, ObjectiveValue, ValidationResult
from ..registry import Catalog
from ..serialization import canonical_json, decode_model

FORMULATION = Ref(id="rectangular_strip_integer", version="1")
GridSize = Annotated[int, Field(gt=0, le=100_000_000)]


class Rectangle(Model):
    id: Identifier
    w: GridSize
    h: GridSize


class StripInput(Model):
    width: GridSize
    height_cap: GridSize
    unit: Literal["cell"] = "cell"
    rotation: Literal["fixed"] = "fixed"
    items: Annotated[tuple[Rectangle, ...], Field(min_length=1, max_length=10000)]

    @model_validator(mode="after")
    def distinct_items(self) -> Self:
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("Strip item IDs must be unique")
        return self


class Placement(Model):
    id: Identifier
    x: int
    y: int


class StripDecision(Model):
    placements: tuple[Placement, ...]


def strip_input(cpm: CPM) -> StripInput:
    if cpm.instance.input.kind != "inline":
        raise BenchmarkError("Phase 3 strip adapters require inline instance data")
    return decode_model(StripInput, canonical_json(cpm.instance.input.value))


class StripEvaluator:
    def validate_and_score(self, cpm: CPM, decisions: BaseModel, profile: EvaluationProfile) -> ValidationResult:
        data = strip_input(cpm)
        decision = StripDecision.model_validate(decisions)
        items = {item.id: item for item in data.items}
        counts = Counter(position.id for position in decision.placements)
        omissions = len(items.keys() - counts.keys())
        extras = sum(count for key, count in counts.items() if key not in items)
        duplicate_known = sum(count - 1 for key, count in counts.items() if key in items)
        coverage = omissions + extras + duplicate_known

        boxes = [
            (position.x, position.y, position.x + items[position.id].w, position.y + items[position.id].h)
            for position in decision.placements if position.id in items
        ]
        boundary = max(
            (max(0, -left, -bottom, right - data.width, top - data.height_cap) for left, bottom, right, top in boxes),
            default=0,
        )
        overlap = sum(
            min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])
            for a, b in combinations(boxes, 2)
        )
        objectives = () if coverage else (ObjectiveValue(key="height", unit="cell", value=max(box[3] for box in boxes)),)
        outcomes = (
            ConstraintResult(
                key="all_placed", unit="count", outcome="violated" if coverage else "satisfied", violation=coverage,
                evidence=f"missing={omissions}, duplicate={duplicate_known}, unexpected={extras}",
            ),
            ConstraintResult(key="boundary", unit="cell", outcome="violated" if boundary else "satisfied", violation=boundary),
            ConstraintResult(key="non_overlap", unit="count", outcome="violated" if overlap else "satisfied", violation=overlap),
        )
        return ValidationResult(
            feasibility="infeasible" if coverage or boundary or overlap else "feasible",
            constraint_results=outcomes, objectives=objectives,
        )


def register_strip_formulation(catalog: Catalog) -> None:
    problem_class = ProblemClass(
        id="rectangular_strip", version="1", name="Rectangular strip packing",
        category="geometric", description="Pack a fixed item set in a fixed-width strip and minimize height.",
    )
    definition = ProblemDefinition(
        id=FORMULATION.id, version=FORMULATION.version, class_ref=problem_class.ref,
        description="Bottom-left origin, fixed orientations, integer grid, shared height cap, and edge contact permitted.",
        instance_schema_ref=Ref(id="strip_input", version="1"),
        decision_schema_ref=Ref(id="placement_grid", version="1"),
        evaluator_ref=Ref(id="strip_geometry", version="1"),
        variables=(VariableSpec(key="xy_by_item", domain="integer", repeat_over="items", lower=0, unit="cell"),),
        objectives=(ObjectiveSpec(key="height", sense="min", unit="cell", evaluator_key="used_height"),),
        constraints=(
            ConstraintSpec(key="all_placed", kind="predicate", hardness="hard", unit="count", evaluator_key="coverage"),
            ConstraintSpec(key="boundary", kind="inequality", hardness="hard", unit="cell", evaluator_key="strip_bounds"),
            ConstraintSpec(key="non_overlap", kind="predicate", hardness="hard", unit="count", evaluator_key="overlap_pairs"),
        ),
    )
    assessment = EvaluationProfile(id="strip-audit", version="1", evaluator_ref=definition.evaluator_ref)
    metric = MetricDefinition(
        id="strip-audited-height", version="1", scope="solution", unit="cell", sense="min",
        formula="Maximum y plus height over all mandatory rectangle placements.", applicable_formulations=(FORMULATION,),
    )
    metrics = MetricProfile(id="strip-metrics", version="1", metric_refs=(metric.ref,))
    track = BenchmarkTrack(
        id="strip-wall", version="1", formulation_refs=(FORMULATION,), budget_axis="wall_time_ns",
        evaluation_profile_ref=assessment.ref, metric_profile_ref=metrics.ref,
    )
    instances = (
        ("strip-fixture-a", 5, 3, (("a", 4, 2), ("b", 3, 1)), "exact-anchor",
         "The widths sum to more than five, so the two vertical intervals must be disjoint. Stacking attains height three."),
        ("strip-shared-row", 5, 5, (("a", 3, 2), ("b", 2, 2), ("c", 5, 1)), "exact-anchor",
         "The area lower bound is 15/5 = 3. The first two items share a row and the third fills one row."),
        ("strip-overfull", 5, 3, (("a", 4, 2), ("b", 4, 2)), "infeasible-control", None),
    )
    members = []
    for instance_id, width, cap, items, stratum, proof in instances:
        data = StripInput(width=width, height_cap=cap, items=tuple(Rectangle(id=id, w=w, h=h) for id, w, h in items))
        references = () if proof is None else (ReferenceValue(
            kind="proven_optimum", objective_key="height", source="phase-3-synthetic-fixture",
            source_version="1", proof=InlinePayload(value=proof), value=InlinePayload(value=3),
        ),)
        instance = ProblemInstance(
            id=instance_id, version="1", definition_ref=FORMULATION,
            input=InlinePayload(value=data.model_dump(mode="json")), features=("rectangles", "exact_integer_grid", "fixed_orientation"),
            complexity=ComplexityVector(
                objects=len(items), decision_variables=2 * len(items), hard_constraint_families=3,
                soft_constraint_families=0, objectives=1, geometry_vertices=4 * len(items),
                choice_counts_by_group={"orientation": 1}, obstacle_density=0,
            ), unit="cell", coordinate_frame="x-right-y-up-origin-bottom-left", references=references,
            provenance={"source": "phase-3-synthetic-fixture", "stratum": stratum},
        )
        catalog.instances.register(instance)
        members.append(SuiteMember(instance_ref=instance.ref, split="test", stratum=stratum, track_refs=(track.ref,)))
    catalog.classes.register(problem_class)
    catalog.formulations.register(definition)
    catalog.tracks.register(track)
    catalog.suites.register(BenchmarkSuite(
        id="strip-fixtures", version="1", description="Exact anchors and an infeasible integer-grid control.", members=tuple(members),
    ))
    catalog.instance_schemas.register(definition.instance_schema_ref, StripInput)
    catalog.decision_schemas.register(definition.decision_schema_ref, StripDecision)
    catalog.evaluators.register(definition.evaluator_ref, StripEvaluator())
    catalog.evaluation_profiles.register(assessment)
    catalog.metric_profiles.register(metrics)
    catalog.metrics.register(metric)
