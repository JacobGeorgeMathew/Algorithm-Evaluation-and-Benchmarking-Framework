from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import (
    BudgetAxis, Count, Definition, Identifier, Json, Model, PositiveCount, Ref, SolutionRole, Text,
)


class AlgorithmCapabilities(Model):
    formulation_refs: Annotated[tuple[Ref, ...], Field(min_length=1)]
    accepted_input: tuple[Identifier, ...] = ("canonical_instance",)
    required_input: tuple[Identifier, ...] = ("canonical_instance",)
    outputs: Annotated[tuple[SolutionRole, ...], Field(min_length=1)]
    objective_modes: Annotated[tuple[Literal["single", "multi"], ...], Field(min_length=1)]
    constraint_modes: tuple[Identifier, ...] = ()
    budget_axes: Annotated[tuple[BudgetAxis, ...], Field(min_length=1)]
    determinism: Literal["deterministic", "stochastic", "configuration_dependent"]
    optional_diagnostics: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def validate_available_inputs(self) -> Self:
        if not set(self.required_input) <= set(self.accepted_input):
            raise ValueError("required method inputs must also be accepted")
        return self


class AlgorithmDefinition(Definition):
    name: Text
    family: Identifier
    citation: Text | None = None


class AlgorithmVersion(Definition):
    family: Identifier
    adapter_ref: Ref
    parameter_schema_ref: Ref
    capabilities: AlgorithmCapabilities
    implementation: Annotated[dict[str, Json], Field(min_length=1)]
    definition_ref: Ref | None = None
    parameter_defaults: dict[str, Json] = Field(default_factory=dict)


class MethodRef(Ref):
    kind: Literal["algorithm", "pipeline"]


class CompatibilityReport(Model):
    eligible: bool
    mapping: Literal["exact", "restricted", "surrogate"] = "exact"
    reasons: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def validate_reasons(self) -> Self:
        if not self.eligible and not self.reasons:
            raise ValueError("incompatible methods require a reason")
        return self


class PipelineStage(Model):
    id: Identifier
    algorithm_ref: Ref
    parameters: dict[str, Json] = Field(default_factory=dict)
    inputs: tuple[Identifier, ...] = ()
    outputs: tuple[Identifier, ...] = ()
    wall_cap_ns: PositiveCount | None = None


class PipelineEdge(Model):
    from_stage: Identifier
    from_port: Identifier
    to_stage: Identifier
    to_port: Identifier
    transform_ref: Ref


class PipelineAllocation(Model):
    transfer_unused: bool = False
    finalization_reserve_ns: Count = 0


class PipelineVersion(Definition):
    scheduler: Literal["sequential", "memetic", "solver_assisted", "cooperative"]
    stages: Annotated[tuple[PipelineStage, ...], Field(min_length=1)]
    edges: tuple[PipelineEdge, ...] = ()
    allocation: PipelineAllocation
    failure_policy: Identifier
    selection_policy_ref: Ref
    retention_policy_ref: Ref
    max_invocations: PositiveCount | None = None

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        stages = {stage.id: stage for stage in self.stages}
        order = {stage.id: index for index, stage in enumerate(self.stages)}
        if len(stages) != len(self.stages):
            raise ValueError("pipeline stage IDs must be unique")
        if self.scheduler in ("cooperative", "memetic") and self.max_invocations is None:
            raise ValueError("repeated scheduling requires max_invocations")
        targets = set()
        for edge in self.edges:
            source, target = stages.get(edge.from_stage), stages.get(edge.to_stage)
            if source is None or target is None or edge.from_port not in source.outputs or edge.to_port not in target.inputs:
                raise ValueError("pipeline edge references an unknown port")
            if self.scheduler in ("sequential", "solver_assisted") and order[source.id] >= order[target.id]:
                raise ValueError("sequential and solver-assisted pipelines must be in topological order")
            destination = (target.id, edge.to_port)
            if destination in targets:
                raise ValueError("pipeline input ports require a single source")
            targets.add(destination)
        return self
