"""Optional IOHexperimenter BBOB provider. Native state stays inside this module."""

from importlib.metadata import version
from math import isfinite
from typing import Annotated, Literal

from pydantic import Field, field_validator

from ..errors import BenchmarkError
from ..models.common import Model
from ..models.problem import CPM
from ..serialization import canonical_json, decode_model

IOH_VERSION = "0.4.2"
BOX = (-5.0, 5.0)
FUNCTIONS = {1: "Sphere", 3: "Rastrigin separable", 8: "Rosenbrock original"}


class BBOBInput(Model):
    provider: Literal["ioh"] = "ioh"
    provider_version: Literal[IOH_VERSION] = IOH_VERSION
    function_id: int
    dimension: int
    instance: Annotated[int, Field(ge=1, le=1)] = 1
    lower: Annotated[float, Field(ge=-5, le=-5)] = -5.0
    upper: Annotated[float, Field(ge=5, le=5)] = 5.0

    @field_validator("function_id")
    @classmethod
    def supported_function(cls, value: int) -> int:
        if value not in FUNCTIONS:
            raise ValueError("Function is outside the Phase 3 BBOB subset")
        return value

    @field_validator("dimension")
    @classmethod
    def supported_dimension(cls, value: int) -> int:
        if value not in (2, 5):
            raise ValueError("Dimension must be 2 or 5")
        return value


class RealVector(Model):
    x: Annotated[tuple[float, ...], Field(min_length=1)]


def bbob_input(cpm: CPM) -> BBOBInput:
    if cpm.instance.input.kind != "inline":
        raise BenchmarkError("BBOB registry entries require an inline provider address")
    return decode_model(BBOBInput, canonical_json(cpm.instance.input.value))


def inside_box(point: tuple[float, ...], data: BBOBInput) -> bool:
    return len(point) == data.dimension and all(data.lower <= value <= data.upper for value in point)


class BBOBOracle:
    def __init__(self, cpm: CPM, *, trace: bool = False):
        try:
            import ioh
        except ImportError as exc:
            raise BenchmarkError("BBOB requires the numerical extra (ioh, NumPy and SciPy)") from exc

        self.data = bbob_input(cpm)
        if version("ioh") != self.data.provider_version:
            raise BenchmarkError(f"BBOB provider requires ioh=={self.data.provider_version}")
        self._problem = ioh.get_problem(
            self.data.function_id, self.data.instance, self.data.dimension, ioh.ProblemClass.BBOB,
        )
        metadata = self._problem.meta_data
        if (
            (metadata.problem_id, metadata.instance, metadata.n_variables)
            != (self.data.function_id, self.data.instance, self.data.dimension)
            or metadata.optimization_type != ioh.OptimizationType.MIN
            or any(value != self.data.lower for value in self._problem.bounds.lb)
            or any(value != self.data.upper for value in self._problem.bounds.ub)
        ):
            raise BenchmarkError("IOH problem metadata disagrees with the canonical BBOB formulation")
        self.logger = None
        if trace:
            # In IOH 0.4.2 Store holds a native reference to each trigger.
            self._trace_trigger = ioh.logger.trigger.Always()
            self.logger = ioh.logger.Store(
                [self._trace_trigger],
                [ioh.logger.property.EVALUATIONS, ioh.logger.property.CURRENTY],
            )
            self._problem.attach_logger(self.logger)

    @property
    def optimal_value(self) -> float:
        return float(self._problem.optimum.y)

    @property
    def function_name(self) -> str:
        return self._problem.meta_data.name

    @property
    def evaluations(self) -> int:
        return self._problem.state.evaluations

    def evaluate(self, decisions: object) -> tuple[float]:
        if not isinstance(decisions, tuple) or not all(type(x) in (int, float) for x in decisions):
            raise BenchmarkError("IOH expects a numeric tuple")
        if not inside_box(decisions, self.data):
            raise BenchmarkError("IOH decision has incorrect dimension or is outside the declared box")
        previous = self.evaluations
        value = float(self._problem(decisions))
        if self.evaluations != previous + 1 or not isfinite(value):
            raise BenchmarkError("IOH evaluation counter or returned value is invalid")
        return (value,)
