from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator, BeforeValidator, BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator,
)

from ..serialization import validate_json_value

Json = Annotated[JsonValue, BeforeValidator(validate_json_value)]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]*$")]
Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0, le=2**63 - 1)]
PositiveCount = Annotated[int, Field(gt=0, le=2**63 - 1)]
Number = int | float
NonnegativeNumber = Annotated[Number, Field(ge=0)]
BudgetAxis = Literal["wall_time_ns", "objective_evaluations", "iterations", "native_limit"]
SolutionRole = Literal["final", "incumbent", "population", "pareto_front"]
Split = Literal["tuning", "validation", "test"]
Sense = Literal["min", "max"]
Scope = Literal["run", "stage", "solution", "set", "suite"]
MAX_SEED = 2**128 - 1


def _seed_bound(value: str) -> str:
    if int(value) > MAX_SEED:
        raise ValueError("seed must fit in 128 bits")
    return value


SeedDecimal = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,38})$"), AfterValidator(_seed_bound)]


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("timestamp must be in UTC")
    return value.astimezone(UTC)


UtcTimestamp = Annotated[datetime, AfterValidator(_utc)]


class Model(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False,
        revalidate_instances="always", validate_default=True,
    )


class VersionedRecord(Model):
    schema_version: Literal["1.0"] = "1.0"


class Ref(Model):
    id: Identifier
    version: Identifier


class Definition(VersionedRecord):
    id: Identifier
    version: Identifier

    @property
    def ref(self) -> Ref:
        return Ref(id=self.id, version=self.version)


class ArtifactRef(Model):
    sha256: Digest
    size_bytes: Count
    media_type: Text


class InlinePayload(Model):
    kind: Literal["inline"] = "inline"
    value: Json


class ArtifactPayload(Model):
    kind: Literal["artifact"] = "artifact"
    artifact: ArtifactRef


Payload = Annotated[InlinePayload | ArtifactPayload, Field(discriminator="kind")]


class ResourcePrefix(Model):
    elapsed_ns: Count
    objective_evaluations: Count | None = None
    iterations: Count | None = None

    def covers(self, earlier: "ResourcePrefix") -> bool:
        if earlier.elapsed_ns > self.elapsed_ns:
            return False
        for counter in ("objective_evaluations", "iterations"):
            cutoff, measurement = getattr(self, counter), getattr(earlier, counter)
            if cutoff is not None and measurement is not None and measurement > cutoff:
                return False
        return True


class Budget(Model):
    axis: BudgetAxis
    limit: PositiveCount
    native_limit_name: Identifier | None = None

    @model_validator(mode="after")
    def validate_native_limit(self) -> Self:
        if (self.axis == "native_limit") != (self.native_limit_name is not None):
            raise ValueError("native_limit_name is required only for a native limit")
        return self
