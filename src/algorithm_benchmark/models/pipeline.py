"""Durable stage and exchange records in the root attempt's time coordinate system."""

from typing import Literal, Self

from pydantic import Field, model_validator

from .common import Count, Digest, Identifier, Json, Number, PositiveCount, Ref, SeedDecimal, Text, VersionedRecord


class StageExecution(VersionedRecord):
    run_id: Identifier
    execution_id: Identifier
    stage_id: Identifier
    ordinal: PositiveCount
    parent_id: Identifier | None = None
    algorithm_ref: Ref
    seed: SeedDecimal
    parameters: dict[str, Json]
    status: Literal["running", "completed", "budget_exhausted", "time_limit", "error", "skipped", "cancelled"]
    started_ns: Count
    ended_ns: Count | None = None
    lease_ns: Count
    exclusive_ns: Count | None = None
    input_solution_ids: tuple[Identifier, ...] = ()
    output_solution_id: Identifier | None = None
    feasibility: Literal["feasible", "infeasible", "unknown"] | None = None
    objective: Number | None = None
    diagnostics: dict[str, Json] = Field(default_factory=dict)
    details: Text | None = None

    @model_validator(mode="after")
    def check_times(self) -> Self:
        if self.ended_ns is not None and (self.status == "running" or self.ended_ns < self.started_ns):
            raise ValueError("Stage timestamps disagree with its status")
        if self.exclusive_ns is not None and (
            self.ended_ns is None or self.exclusive_ns > self.ended_ns - self.started_ns
        ):
            raise ValueError("Exclusive stage time must fit inside its execution span")
        return self


class StageExchange(VersionedRecord):
    run_id: Identifier
    exchange_id: Identifier
    source_stage_execution_id: Identifier
    target_stage_execution_id: Identifier
    source_solution_id: Identifier
    transform_ref: Ref
    port: Identifier
    payload: Json
    payload_sha256: Digest
    elapsed_ns: Count
    transform_ns: Count
