from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from ..serialization import CANONICAL_JSON_PROFILE, sha256_json
from .common import (
    Budget, Count, Definition, Digest, Identifier, Json, Model, PositiveCount, Ref, SeedDecimal,
    Split, Text, UtcTimestamp, VersionedRecord,
)
from .method import MethodRef, PipelineVersion
from .problem import BenchmarkSuite, ProblemInstance


class MethodSelection(Model):
    method: MethodRef
    parameters: dict[str, Json] = Field(default_factory=dict)


class ExecutionControls(Model):
    runtime_limit_ns: PositiveCount | None = None
    record_checkpoints: bool = True


class Campaign(Definition):
    suite_ref: Ref
    track_ref: Ref
    split: Split
    methods: Annotated[tuple[MethodSelection, ...], Field(min_length=1)]
    budgets: Annotated[tuple[Budget, ...], Field(min_length=1)]
    root_seed: SeedDecimal
    replicates: PositiveCount = 1
    execution_profile_ref: Ref
    instance_refs: tuple[Ref, ...] = ()
    controls: ExecutionControls | None = Field(default=None, exclude_if=lambda value: value is None)
    pipelines: tuple[PipelineVersion, ...] = Field(default=(), exclude_if=lambda value: not value)
    ablations: tuple["AblationContrast", ...] = Field(default=(), exclude_if=lambda value: not value)

    local_suite: BenchmarkSuite | None = Field(default=None, exclude_if=lambda value: value is None)
    local_instances: tuple[ProblemInstance, ...] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_selections(self) -> Self:
        if self.local_suite is None and self.local_instances:
            raise ValueError("Embedded instances require an embedded suite")
        if self.local_suite is not None:
            if self.local_suite.ref != self.suite_ref:
                raise ValueError("Embedded suite does not match suite_ref")
            refs = {item.ref for item in self.local_instances}
            if len(refs) != len(self.local_instances) or refs != {member.instance_ref for member in self.local_suite.members}:
                raise ValueError("Embedded instances must uniquely define every embedded suite member")
        if len(set(self.instance_refs)) != len(self.instance_refs):
            raise ValueError("campaign instance references must be unique")
        if len(set(self.budgets)) != len(self.budgets):
            raise ValueError("campaign budgets must be unique")
        if len({item.ref for item in self.pipelines}) != len(self.pipelines):
            raise ValueError("campaign pipeline definitions must be unique")
        methods = {selection.method for selection in self.methods}
        if any(contrast.baseline not in methods or contrast.variant not in methods for contrast in self.ablations):
            raise ValueError("ablation arms must be included in the campaign methods")
        return self


class AblationContrast(Model):
    name: Identifier
    baseline: MethodRef
    variant: MethodRef
    design: Literal["equal_budget", "matched_prefix"]
    prefix_stage: Identifier | None = None

    @model_validator(mode="after")
    def validate_arms(self) -> Self:
        if self.baseline == self.variant or (self.design == "matched_prefix") != (self.prefix_stage is not None):
            raise ValueError("ablation requires distinct arms and a prefix stage for matched-prefix studies")
        return self


class SeedManifest(Model):
    root_decimal: SeedDecimal
    derivation: Literal["seed-tree-v1"] = "seed-tree-v1"
    named_streams: dict[Identifier, SeedDecimal] = Field(default_factory=dict)


class ExecutionProfile(Definition):
    workers: PositiveCount
    threads: PositiveCount


class EvaluationProfile(Definition):
    evaluator_ref: Ref
    settings: dict[str, Json] = Field(default_factory=dict)


class MetricProfile(Definition):
    metric_refs: tuple[Ref, ...]


class ExperimentConfig(VersionedRecord):
    experiment_id: Identifier
    campaign_ref: Ref
    suite_ref: Ref
    instance_ref: Ref
    track_ref: Ref
    split: Split
    method: MethodRef
    parameters: dict[str, Json]
    replicate_index: Count
    seed: SeedManifest
    budget: Budget
    execution_profile_ref: Ref
    evaluation_profile_ref: Ref
    metric_profile_ref: Ref
    hashing_profile: Literal["canonical-json-v1"] = CANONICAL_JSON_PROFILE
    controls: ExecutionControls | None = Field(default=None, exclude_if=lambda value: value is None)
    pipeline: PipelineVersion | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def wall_limit_ns(self) -> int | None:
        runtime = self.controls.runtime_limit_ns if self.controls else None
        if self.budget.axis == "wall_time_ns":
            return min(runtime, self.budget.limit) if runtime is not None else self.budget.limit
        return runtime

    @property
    def config_sha256(self) -> str:
        return sha256_json(self.model_dump(mode="json", exclude={"experiment_id"}))


class Plan(VersionedRecord):
    campaign: Campaign
    experiments: Annotated[tuple[ExperimentConfig, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_trials(self) -> Self:
        if len({experiment.experiment_id for experiment in self.experiments}) != len(self.experiments):
            raise ValueError("experiment IDs must be unique within a plan")
        for experiment in self.experiments:
            if (experiment.campaign_ref, experiment.suite_ref, experiment.track_ref, experiment.split) != (
                self.campaign.ref, self.campaign.suite_ref, self.campaign.track_ref, self.campaign.split,
            ):
                raise ValueError("experiment metadata disagrees with the campaign")
        return self


class EnvironmentManifest(Definition):
    python: Text
    sqlite: Text
    platform: Text
    machine: Text
    cpu_count: PositiveCount | None = None
    software: dict[str, Text]
    source_revision: Text | None = None
    implementation_sha256: Digest | None = None
    lock_sha256: Digest | None = None


ExecutionState = Literal["planned", "running", "terminal"]
TerminationReason = Literal["completed", "budget_exhausted", "time_limit", "cancelled", "error", "worker_lost"]
Availability = Literal["none", "partial", "present"]
AuditState = Literal["pending", "complete", "error"]


class BudgetUsed(Model):
    wall_time_ns: Count | None = None
    objective_evaluations: Count | None = None
    iterations: Count | None = None


class Attempt(VersionedRecord):
    run_id: Identifier
    experiment_id: Identifier
    attempt: PositiveCount
    retry_of: Identifier | None = None
    owner_id: Identifier
    execution_state: ExecutionState
    termination_reason: TerminationReason | None = None
    candidate_availability: Availability = "none"
    audit_state: AuditState = "pending"
    environment_manifest_ref: Ref
    created_at: UtcTimestamp
    started_at: UtcTimestamp | None = None
    finished_at: UtcTimestamp | None = None
    budget_used: BudgetUsed = Field(default_factory=BudgetUsed)
    details: Text | None = None
    diagnostics: dict[str, Json] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_lifecycle(self) -> Self:
        if (self.attempt == 1) != (self.retry_of is None) or self.retry_of == self.run_id:
            raise ValueError("subsequent attempts require a distinct parent attempt")
        if self.execution_state == "terminal":
            if self.termination_reason is None or self.finished_at is None:
                raise ValueError("terminal attempts require a reason and finish timestamp")
        elif self.termination_reason is not None or self.finished_at is not None or self.audit_state != "pending":
            raise ValueError("nonterminal attempts cannot record terminal or audit outcomes")
        if self.execution_state == "planned" and self.started_at is not None:
            raise ValueError("planned attempts cannot have a start timestamp")
        if self.execution_state == "running" and self.started_at is None:
            raise ValueError("running attempts require a start timestamp")
        timeline = [value for value in (self.created_at, self.started_at, self.finished_at) if value is not None]
        if timeline != sorted(timeline):
            raise ValueError("attempt timestamps must be nondecreasing")
        return self


class RunEvent(VersionedRecord):
    run_id: Identifier
    seq: Count
    elapsed_ns: Count
    event_type: Identifier
    severity: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    stage_execution_id: Identifier | None = None
    payload: dict[str, Json] = Field(default_factory=dict)
