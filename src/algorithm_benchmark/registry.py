from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from .errors import BenchmarkError
from .models.common import Budget, Definition, Ref
from .models.experiment import EvaluationProfile, ExecutionProfile, MethodSelection, MetricProfile
from .models.measurement import MetricDefinition
from .models.method import AlgorithmDefinition, AlgorithmVersion, CompatibilityReport, PipelineVersion
from .models.problem import BenchmarkSuite, BenchmarkTrack, CPM, ProblemClass, ProblemDefinition, ProblemInstance
from .ports import AlgorithmAdapter, ArtifactReader, Evaluator, ObjectiveOracle
from .serialization import canonical_json, decode_model, load_json


class Registry[DefinitionT: Definition]:
    """Version-keyed registry with immutable serialization boundaries."""

    def __init__(self, model: type[DefinitionT]):
        self.model = model
        self._records: dict[Ref, bytes] = {}

    def register(self, value: DefinitionT) -> None:
        content = canonical_json(value)
        checked = decode_model(self.model, content)
        if checked.ref in self._records:
            raise BenchmarkError(f"Duplicate {self.model.__name__}: {checked.id}@{checked.version}")
        self._records[checked.ref] = content

    def get(self, reference: Ref) -> DefinitionT:
        try:
            return decode_model(self.model, self._records[reference])
        except KeyError as exc:
            raise BenchmarkError(f"Unknown {self.model.__name__}: {reference.id}@{reference.version}") from exc

    def __contains__(self, reference: Ref) -> bool:
        return reference in self._records


@dataclass(frozen=True)
class AdapterBinding:
    adapter: AlgorithmAdapter[Any, Any]
    check: Callable[[CPM, BenchmarkTrack, Budget], CompatibilityReport] | None = None


@dataclass(frozen=True)
class HandoffBinding:
    source_port: str
    target_port: str
    definition_ref: Ref
    convert: Callable[[CPM, object], BaseModel]
    requires_feasible: bool = False


@dataclass
class _CodeRegistry[BindingT]:
    kind: str

    def __post_init__(self) -> None:
        self._bindings: dict[Ref, BindingT] = {}

    def register(self, ref: Ref, binding: BindingT) -> None:
        if ref in self._bindings:
            raise BenchmarkError(f"Duplicate {self.kind}: {ref.id}@{ref.version}")
        self._bindings[ref] = binding

    def __contains__(self, ref: Ref) -> bool:
        return ref in self._bindings

    def get(self, ref: Ref) -> BindingT:
        try:
            return self._bindings[ref]
        except KeyError as exc:
            raise BenchmarkError(f"Unknown {self.kind}: {ref.id}@{ref.version}") from exc


class Catalog:
    def __init__(self, artifacts: ArtifactReader | None = None):
        self.classes = Registry(ProblemClass)
        self.formulations = Registry(ProblemDefinition)
        self.instances = Registry(ProblemInstance)
        self.suites = Registry(BenchmarkSuite)
        self.tracks = Registry(BenchmarkTrack)
        self.algorithm_definitions = Registry(AlgorithmDefinition)
        self.algorithms = Registry(AlgorithmVersion)
        self.pipelines = Registry(PipelineVersion)
        self.execution_profiles = Registry(ExecutionProfile)
        self.evaluation_profiles = Registry(EvaluationProfile)
        self.metric_profiles = Registry(MetricProfile)
        self.metrics = Registry(MetricDefinition)
        self.instance_schemas = _CodeRegistry[type[BaseModel]]("instance schema")
        self.decision_schemas = _CodeRegistry[type[BaseModel]]("decision schema")
        self.parameter_schemas = _CodeRegistry[type[BaseModel]]("parameter schema")
        self.evaluators = _CodeRegistry[Evaluator]("evaluator")
        self.oracles = _CodeRegistry[Callable[[CPM], ObjectiveOracle]]("objective oracle")
        self.adapters = _CodeRegistry[AdapterBinding]("adapter")
        self.handoffs = _CodeRegistry[HandoffBinding]("stage handoff")
        self.artifacts = artifacts

    def resolve(self, instance_ref: Ref) -> CPM:
        instance = self.instances.get(instance_ref)
        definition = self.formulations.get(instance.definition_ref)
        self.decision_schemas.get(definition.decision_schema_ref)
        self.evaluators.get(definition.evaluator_ref)
        if instance.input.kind == "inline":
            input_value = instance.input.value
        else:
            if self.artifacts is None:
                raise BenchmarkError("An artifact reader is required for this instance")
            input_value = load_json(self.artifacts.read(instance.input.artifact))
        decode_model(self.instance_schemas.get(definition.instance_schema_ref), canonical_json(input_value))
        return CPM(problem_class=self.classes.get(definition.class_ref), problem_definition=definition, instance=instance)

    def resolve_algorithm(self, selection: MethodSelection) -> tuple[AlgorithmVersion, BaseModel]:
        if selection.method.kind != "algorithm":
            raise BenchmarkError("Resolve a pipeline through its stage bindings")
        method_ref = Ref(id=selection.method.id, version=selection.method.version)
        algorithm = self.algorithms.get(method_ref)
        self.adapters.get(algorithm.adapter_ref)
        if algorithm.definition_ref is not None:
            definition = self.algorithm_definitions.get(algorithm.definition_ref)
            if definition.family != algorithm.family:
                raise BenchmarkError("Algorithm version family disagrees with its definition")
        schema = self.parameter_schemas.get(algorithm.parameter_schema_ref)
        try:
            params = decode_model(schema, canonical_json({**algorithm.parameter_defaults, **selection.parameters}))
        except ValidationError as exc:
            raise BenchmarkError(f"Invalid parameters for {algorithm.id}@{algorithm.version}: {exc}") from exc
        return algorithm, params

    def check(
        self, cpm: CPM, track: BenchmarkTrack, method: AlgorithmVersion, budget: Budget, *,
        stage_inputs: tuple[str, ...] = (),
    ) -> CompatibilityReport:
        capabilities = method.capabilities
        definition = cpm.problem_definition
        mode = "single" if len(definition.objectives) == 1 else "multi"
        reasons = []
        if definition.ref not in track.formulation_refs:
            reasons.append("Problem formulation is outside the benchmark track")
        if definition.ref not in capabilities.formulation_refs:
            reasons.append("Method does not support the problem formulation")
        if mode not in capabilities.objective_modes:
            reasons.append(f"Method does not support {mode}-objective problems")
        if definition.constraints and not capabilities.constraint_modes:
            reasons.append("Method declares no constraint handling")
        if budget.axis != track.budget_axis or budget.axis not in capabilities.budget_axes:
            reasons.append("Budget axis is incompatible with the track or method")
        unavailable_inputs = set(capabilities.required_input) - set(track.allowed_information) - set(stage_inputs)
        if unavailable_inputs:
            reasons.append(f"Track cannot supply required inputs: {', '.join(sorted(unavailable_inputs))}")
        binding = self.adapters.get(method.adapter_ref)
        if reasons:
            return CompatibilityReport(eligible=False, reasons=tuple(reasons))
        if binding.check is not None:
            return binding.check(cpm, track, budget)
        return CompatibilityReport(eligible=True)
