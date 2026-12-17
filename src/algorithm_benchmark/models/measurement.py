from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import (
    BudgetAxis, Count, Definition, Identifier, Json, Model, Number, Ref, Scope, SeedDecimal, Sense,
    Text, VersionedRecord,
)


class MetricDefinition(Definition):
    scope: Scope
    unit: Text
    formula: Text
    sense: Sense | None = None
    applicable_formulations: tuple[Ref, ...] = ()
    requires: tuple[Identifier, ...] = ()


class Censoring(Model):
    kind: Literal["left", "right", "interval"]
    axis: BudgetAxis
    lower: Count | None = None
    upper: Count | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        expected = {
            "left": (False, True), "right": (True, False), "interval": (True, True),
        }
        if (self.lower is not None, self.upper is not None) != expected[self.kind]:
            raise ValueError("censoring bounds do not match censoring kind")
        if self.lower is not None and self.upper is not None and self.lower >= self.upper:
            raise ValueError("the censoring interval must have positive width")
        return self


class MetricValue(VersionedRecord):
    metric_ref: Ref
    assessment_id: Identifier
    scope: Scope
    target_id: Identifier
    protocol_target: Identifier | None = None
    status: Literal["observed", "missing", "not_applicable", "censored"]
    value: Number | None = None
    unit: Text
    reason: Text | None = None
    censoring: Censoring | None = None

    @model_validator(mode="after")
    def validate_measurement(self) -> Self:
        if (self.value is not None) != (self.status == "observed"):
            raise ValueError("only observed metrics carry measured values")
        if (self.censoring is not None) != (self.status == "censored"):
            raise ValueError("censored metrics require censoring bounds")
        if self.status != "observed" and self.reason is None:
            raise ValueError("unobserved metrics require a reason")
        return self


class AnalysisPlan(Definition):
    input_snapshot_id: Identifier
    endpoint: Identifier
    estimand: Text
    analysis_kind: Literal["confirmatory", "exploratory"]
    block_design: Text
    missingness_policy: Text
    method_refs: tuple[Ref, ...]
    metric_refs: tuple[Ref, ...]
    settings: dict[str, Json] = Field(default_factory=dict)


class AnalysisResult(VersionedRecord):
    analysis_id: Identifier
    input_snapshot_id: Identifier
    plan_ref: Ref
    endpoint: Identifier
    method_ids: tuple[Identifier, ...] = ()
    eligible_blocks: Count
    excluded_blocks: Count
    status: Literal["descriptive_only", "complete", "error"]
    inference_reason: Text | None = None
    estimate: dict[str, Json] | None = None
    confidence_interval: tuple[Number, Number] | None = None
    p_value: Annotated[float, Field(ge=0, le=1)] | None = None
    adjusted_p_value: Annotated[float, Field(ge=0, le=1)] | None = None
    rng_seed: SeedDecimal | None = None
    software: dict[str, Text] = Field(default_factory=dict)
