from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import (
    Count, Definition, Identifier, Json, Model, NonnegativeNumber, Number, Payload,
    PositiveCount, Ref, Sense, Split, Text, VersionedRecord,
)


class ProblemClass(Definition):
    name: Text
    category: Identifier
    description: Text


class VariableSpec(Model):
    key: Identifier
    domain: Literal["real", "integer", "binary", "categorical", "permutation", "placement", "route"]
    lower: Number | None = None
    upper: Number | None = None
    choices: tuple[str, ...] = ()
    size: PositiveCount | None = None
    repeat_over: Identifier | None = None
    unit: Text | None = None

    @model_validator(mode="after")
    def validate_domain(self) -> Self:
        if self.size is not None and self.repeat_over is not None:
            raise ValueError("variable size and repeat_over are mutually exclusive")
        bounded = self.lower is not None or self.upper is not None
        if bounded and self.domain not in ("real", "integer", "binary"):
            raise ValueError("bounds require a numeric domain")
        for bound in (self.lower, self.upper):
            if bound is not None and self.domain in ("integer", "binary") and not isinstance(bound, int):
                raise ValueError("discrete bounds must be integers")
            if bound is not None and self.domain == "binary" and bound not in (0, 1):
                raise ValueError("binary bounds must be 0 or 1")
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError("lower bound exceeds upper bound")
        if self.domain in ("categorical", "permutation"):
            if not self.choices or len(set(self.choices)) != len(self.choices):
                raise ValueError("categorical and permutation domains require distinct choices")
            if self.domain == "permutation" and self.size not in (None, len(self.choices)):
                raise ValueError("permutation size must match its choices")
        elif self.choices:
            raise ValueError("choices require a categorical or permutation domain")
        return self


class ObjectiveSpec(Model):
    key: Identifier
    name: Text | None = None
    sense: Sense
    unit: Text
    evaluator_key: Identifier
    scale: Annotated[Number, Field(gt=0)] | None = None
    offset: Number | None = None


class ConstraintSpec(Model):
    key: Identifier
    kind: Literal["bound", "equality", "inequality", "predicate", "rule_family"]
    hardness: Literal["hard", "soft"]
    unit: Text
    evaluator_key: Identifier
    tolerance: NonnegativeNumber = 0
    priority: Count | None = None


class ReferenceValue(Model):
    kind: Literal["proven_optimum", "valid_bound", "best_known", "reference_front", "feasible_witness"]
    objective_key: Identifier | None = None
    direction: Literal["lower", "upper"] | None = None
    source: Text
    source_version: Text
    value: Payload
    proof: Payload | None = None
    mapping: Literal["exact", "restricted", "surrogate"] = "exact"

    @model_validator(mode="after")
    def validate_bound(self) -> Self:
        if self.kind == "valid_bound" and (self.direction is None or self.objective_key is None):
            raise ValueError("a bound requires an objective and bound direction")
        return self


class ProblemDefinition(Definition):
    class_ref: Ref
    description: Text
    instance_schema_ref: Ref
    decision_schema_ref: Ref
    evaluator_ref: Ref
    variables: Annotated[tuple[VariableSpec, ...], Field(min_length=1)]
    objectives: Annotated[tuple[ObjectiveSpec, ...], Field(min_length=1)]
    constraints: tuple[ConstraintSpec, ...] = ()

    @model_validator(mode="after")
    def validate_keys(self) -> Self:
        for group in (self.variables, self.objectives, self.constraints):
            if len({item.key for item in group}) != len(group):
                raise ValueError("variable, objective and constraint keys must be unique within each group")
        return self


class GraphComplexity(Model):
    nodes: Count
    edges: Count
    components: Count | None = None
    directed: bool
    density: Annotated[float, Field(ge=0, le=1)] | None = None

    @model_validator(mode="after")
    def validate_components(self) -> Self:
        if self.components is not None and self.components > self.nodes:
            raise ValueError("component count exceeds node count")
        return self


class ComplexityVector(Model):
    objects: Count | None = None
    decision_variables: Count | None = None
    hard_constraint_families: Count | None = None
    soft_constraint_families: Count | None = None
    objectives: PositiveCount
    graph: GraphComplexity | None = None
    geometry_vertices: Count | None = None
    choice_counts_by_group: dict[str, Count] = Field(default_factory=dict)
    obstacle_density: Annotated[float, Field(ge=0, le=1)] | None = None
    extra_descriptors: dict[str, Json] = Field(default_factory=dict)


class ProblemInstance(Definition):
    definition_ref: Ref
    input: Payload
    features: tuple[Identifier, ...] = ()
    complexity: ComplexityVector
    references: tuple[ReferenceValue, ...] = ()
    provenance: Annotated[dict[str, Json], Field(min_length=1)]
    unit: Text | None = None
    coordinate_frame: Text | None = None
    rule_profile_ref: Ref | None = None

    @model_validator(mode="after")
    def validate_features(self) -> Self:
        if len(set(self.features)) != len(self.features):
            raise ValueError("instance features must be unique")
        return self


class CPM(VersionedRecord):
    problem_class: ProblemClass
    problem_definition: ProblemDefinition
    instance: ProblemInstance

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        definition = self.problem_definition
        if definition.class_ref != self.problem_class.ref:
            raise ValueError("formulation references a different class")
        if self.instance.definition_ref != definition.ref:
            raise ValueError("instance references a different formulation")
        complexity = self.instance.complexity
        if complexity.objectives != len(definition.objectives):
            raise ValueError("complexity objective count differs from formulation")
        for hardness, count in (
            ("hard", complexity.hard_constraint_families),
            ("soft", complexity.soft_constraint_families),
        ):
            if count is not None and count != sum(rule.hardness == hardness for rule in definition.constraints):
                raise ValueError(f"complexity {hardness} constraint count differs from formulation")
        objective_keys = {objective.key for objective in definition.objectives}
        for reference in self.instance.references:
            if reference.objective_key is not None and reference.objective_key not in objective_keys:
                raise ValueError("reference targets an unknown objective")
        return self


class BenchmarkTrack(Definition):
    formulation_refs: Annotated[tuple[Ref, ...], Field(min_length=1)]
    budget_axis: Literal["wall_time_ns", "objective_evaluations", "iterations", "native_limit"]
    evaluation_profile_ref: Ref
    metric_profile_ref: Ref
    allowed_information: tuple[Identifier, ...] = ("canonical_instance",)
    target_policy_ref: Ref | None = None


class SuiteMember(Model):
    instance_ref: Ref
    split: Split
    stratum: Identifier
    track_refs: Annotated[tuple[Ref, ...], Field(min_length=1)]


class BenchmarkSuite(Definition):
    description: Text
    members: Annotated[tuple[SuiteMember, ...], Field(min_length=1)]
    provenance: dict[str, Json] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_members(self) -> Self:
        if len({member.instance_ref for member in self.members}) != len(self.members):
            raise ValueError("suite instance references must be unique")
        if any(len(set(member.track_refs)) != len(member.track_refs) for member in self.members):
            raise ValueError("suite member track references must be unique")
        return self
