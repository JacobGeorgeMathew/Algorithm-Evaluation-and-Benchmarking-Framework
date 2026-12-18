from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import (
    Count, Identifier, Json, Model, NonnegativeNumber, Number, Payload, Ref, ResourcePrefix,
    SolutionRole, Text, VersionedRecord,
)


class Solution(VersionedRecord):
    solution_id: Identifier
    run_id: Identifier
    class_ref: Ref
    definition_ref: Ref
    instance_ref: Ref
    decision_schema_ref: Ref
    decisions: Payload
    available_at: ResourcePrefix
    stage_execution_id: Identifier | None = None
    parent_solution_ids: tuple[Identifier, ...] = ()
    reported_diagnostics: dict[str, Json] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_parents(self) -> Self:
        if self.solution_id in self.parent_solution_ids or len(set(self.parent_solution_ids)) != len(self.parent_solution_ids):
            raise ValueError("solution parent IDs must be distinct and cannot include the solution itself")
        return self


class SolutionSet(VersionedRecord):
    set_id: Identifier
    run_id: Identifier
    role: SolutionRole
    solution_ids: tuple[Identifier, ...]
    checkpoint: ResourcePrefix
    event_seq: Count | None = None
    evaluation_profile_ref: Ref | None = None

    @model_validator(mode="after")
    def validate_members(self) -> Self:
        if len(set(self.solution_ids)) != len(self.solution_ids):
            raise ValueError("solution set members must be unique")
        if self.role == "incumbent" and len(self.solution_ids) != 1:
            raise ValueError("an incumbent set must contain exactly one solution")
        return self


class ObjectiveValue(Model):
    key: Identifier
    value: Number
    unit: Text


class ConstraintResult(Model):
    key: Identifier
    subject: Identifier | None = None
    hardness: Literal["hard", "soft"] = "hard"
    outcome: Literal["satisfied", "violated", "unknown", "not_applicable"]
    violation: NonnegativeNumber | None
    unit: Text
    raw_residual: Number | None = None
    tolerance: NonnegativeNumber = 0
    evidence: Text | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.outcome == "satisfied" and self.violation != 0:
            raise ValueError("satisfied constraints require zero violation")
        if self.outcome == "violated" and (self.violation is None or self.violation == 0):
            raise ValueError("violated constraints require a positive violation")
        if self.outcome in ("unknown", "not_applicable") and (self.violation is not None or self.evidence is None):
            raise ValueError("unknown or inapplicable constraints require evidence and no measured violation")
        return self


Feasibility = Literal["feasible", "infeasible", "unknown"]


class ValidationResult(Model):
    feasibility: Feasibility
    measurements: dict[str, Json] = Field(default_factory=dict, exclude_if=lambda value: not value)
    objectives: tuple[ObjectiveValue, ...] = ()
    constraint_results: tuple[ConstraintResult, ...] = ()
    evidence: Text | None = None

    @model_validator(mode="after")
    def validate_assessment(self) -> Self:
        outcome = {result.outcome for result in self.constraint_results if result.hardness == "hard"}
        expected = "feasible"
        if "violated" in outcome:
            expected = "infeasible"
        elif "unknown" in outcome or (self.feasibility == "unknown" and self.evidence is not None):
            expected = "unknown"
        if self.feasibility != expected:
            raise ValueError("feasibility disagrees with hard constraint results or evidence")
        if len({objective.key for objective in self.objectives}) != len(self.objectives):
            raise ValueError("objective values must be unique by key")
        constraint_subjects = {(result.key, result.subject) for result in self.constraint_results}
        if len(constraint_subjects) != len(self.constraint_results):
            raise ValueError("constraint results must be unique by rule and subject")
        return self


class SolutionAudit(VersionedRecord):
    assessment_id: Identifier
    solution_id: Identifier
    evaluation_profile_ref: Ref
    result: ValidationResult


class CandidateBatch(Model):
    candidates: Annotated[tuple[Solution, ...], Field(min_length=1)]
    sets: Annotated[tuple[SolutionSet, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        candidates = {candidate.solution_id: candidate for candidate in self.candidates}
        if len(candidates) != len(self.candidates) or len({group.set_id for group in self.sets}) != len(self.sets):
            raise ValueError("candidate batch has duplicate IDs")
        run_id = self.candidates[0].run_id
        if any(candidate.run_id != run_id for candidate in self.candidates):
            raise ValueError("candidate batch spans multiple runs")
        for group in self.sets:
            if group.run_id != run_id or not set(group.solution_ids) <= candidates.keys():
                raise ValueError("batch set must reference its own run and candidates")
            if any(not group.checkpoint.covers(candidates[member].available_at) for member in group.solution_ids):
                raise ValueError("set checkpoint precedes one or more of its candidates")
        return self


class CSM(VersionedRecord):
    run_id: Identifier
    candidates: tuple[Solution, ...] = ()
    sets: tuple[SolutionSet, ...] = ()
    audits: tuple[SolutionAudit, ...] = ()

    @model_validator(mode="after")
    def validate_bundle(self) -> Self:
        if any(item.run_id != self.run_id for item in (*self.candidates, *self.sets)):
            raise ValueError("CSM records must belong to their run")
        candidates = {item.solution_id: item for item in self.candidates}
        if len(candidates) != len(self.candidates):
            raise ValueError("CSM candidates must be unique")
        if len({group.set_id for group in self.sets}) != len(self.sets):
            raise ValueError("CSM sets must be unique")
        for group in self.sets:
            if not set(group.solution_ids) <= candidates.keys():
                raise ValueError("CSM set references a missing candidate")
            if any(not group.checkpoint.covers(candidates[member].available_at) for member in group.solution_ids):
                raise ValueError("CSM checkpoint precedes one or more of its candidates")
        if any(not set(candidate.parent_solution_ids) <= candidates.keys() for candidate in self.candidates):
            raise ValueError("CSM lineage references a missing candidate")
        if any(audit.solution_id not in candidates for audit in self.audits):
            raise ValueError("CSM audit references a missing candidate")
        if len({(a.assessment_id, a.solution_id) for a in self.audits}) != len(self.audits):
            raise ValueError("CSM audits must be unique by assessment and solution")
        return self
