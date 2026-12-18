"""Wall-budgeted hybrid adapter and versioned stage binding."""

from dataclasses import dataclass, replace

from pydantic import BaseModel, Field

from .errors import BenchmarkError
from .models.common import Budget, Json, Model, Ref, ResourcePrefix
from .models.experiment import EvaluationProfile, MethodSelection
from .models.method import MethodRef, PipelineStage, PipelineVersion
from .models.pipeline import StageExchange, StageExecution
from .models.problem import BenchmarkTrack, CPM
from .models.solution import CandidateBatch, Solution, SolutionSet, ValidationResult
from .ports import AdapterResult, RunContext
from .registry import Catalog
from .serialization import canonical_json, decode_model, sha256_json

SELECTION = Ref(id="best-feasible-objective", version="1")
RETENTION = Ref(id="stage-boundaries", version="1")


class PipelineParameters(Model):
    stages: dict[str, dict[str, Json]] = Field(default_factory=dict)


def resolve_parameters(catalog: Catalog, pipeline: PipelineVersion, supplied: dict[str, Json]) -> PipelineParameters:
    params = decode_model(PipelineParameters, canonical_json(supplied))
    if set(params.stages) - {stage.id for stage in pipeline.stages}:
        raise BenchmarkError("Pipeline parameters reference an unknown stage")
    resolved = {}
    for stage in pipeline.stages:
        _, values = catalog.resolve_algorithm(MethodSelection(
            method=MethodRef(kind="algorithm", **stage.algorithm_ref.model_dump()),
            parameters={**stage.parameters, **params.stages.get(stage.id, {})},
        ))
        resolved[stage.id] = values.model_dump(mode="json")
    return PipelineParameters(stages=resolved)


def preflight(catalog: Catalog, pipeline: PipelineVersion, cpm: CPM, track: BenchmarkTrack, budget: Budget) -> None:
    if budget.axis != "wall_time_ns":
        raise BenchmarkError("Phase 5 pipelines require a common wall-time budget")
    if pipeline.selection_policy_ref != SELECTION or pipeline.retention_policy_ref != RETENTION:
        raise BenchmarkError("Unregistered pipeline selection or retention policy")
    if pipeline.failure_policy not in ("stop", "retain_last_eligible_checkpoint"):
        raise BenchmarkError("Unregistered pipeline failure policy")
    if len(cpm.problem_definition.objectives) != 1:
        raise BenchmarkError("The current pipeline selection policy requires one objective")
    if pipeline.allocation.finalization_reserve_ns >= budget.limit:
        raise BenchmarkError("Finalization reserve leaves no pipeline stage time")

    stages = {stage.id: stage for stage in pipeline.stages}
    nested = pipeline.memetic
    top = [stage for stage in pipeline.stages if not nested or stage.id != nested.local_stage]
    turn_caps = [stage.wall_cap_ns or 0 for stage in top]
    planned = sum(turn_caps)
    if pipeline.scheduler == "cooperative":
        rounds, remainder = divmod(pipeline.max_invocations, len(top))
        planned = rounds * planned + sum(turn_caps[:remainder])
    if planned + pipeline.allocation.finalization_reserve_ns > budget.limit:
        raise BenchmarkError("Configured stage allocations exceed the pipeline budget")

    for stage in pipeline.stages:
        algorithm = catalog.algorithms.get(stage.algorithm_ref)
        inputs = tuple(edge.to_port for edge in pipeline.edges if edge.to_stage == stage.id)
        if set(stage.inputs) - set(inputs) - {"canonical_instance"}:
            raise BenchmarkError(f"Stage {stage.id} declares an unbound input port")
        if set(inputs) - set(algorithm.capabilities.accepted_input):
            raise BenchmarkError(f"Stage {stage.id} cannot accept its configured handoff")
        if set(stage.outputs) - {"candidate", *algorithm.capabilities.handoff_outputs}:
            raise BenchmarkError(f"Stage {stage.id} declares an unsupported output")
        report = catalog.check(cpm, track, algorithm, budget, stage_inputs=inputs)
        if not report.eligible or report.mapping == "surrogate":
            raise BenchmarkError(f"Incompatible pipeline stage {stage.id}: " + ", ".join(report.reasons or ("surrogate mapping",)))
        if pipeline.scheduler == "cooperative" and (
            stage.required_handoffs or not set(algorithm.capabilities.required_input) <= {"canonical_instance"}
        ):
            raise BenchmarkError("Cooperative agents must support an unseeded first turn")

    for edge in pipeline.edges:
        binding = catalog.handoffs.get(edge.transform_ref)
        if (binding.source_port, binding.target_port, binding.definition_ref) != (
            edge.from_port, edge.to_port, cpm.problem_definition.ref,
        ):
            raise BenchmarkError("Pipeline transform has incompatible port types or formulation")
        if nested and edge.from_stage == nested.local_stage:
            raise BenchmarkError("Nested search returns its result through the memetic callback")
    if nested:
        parent = catalog.algorithms.get(stages[nested.parent_stage].algorithm_ref)
        edges = [edge for edge in pipeline.edges if edge.to_stage == nested.local_stage]
        if not parent.capabilities.supports_memetic_callback or len(edges) != 1 or edges[0].from_stage != nested.parent_stage:
            raise BenchmarkError("Memetic scheduling requires one callback-capable parent and a typed child handoff")
    if pipeline.scheduler == "solver_assisted" and not any(
        catalog.algorithms.get(stages[edge.to_stage].algorithm_ref).family == "constraint-programming"
        for edge in pipeline.edges
    ):
        raise BenchmarkError("A solver-assisted pipeline must feed a registered constraint solver")


@dataclass(frozen=True)
class Incumbent:
    solution: Solution
    audit: ValidationResult
    handoffs: dict[str, Json]


@dataclass(frozen=True)
class StageOutcome:
    output: Incumbent | None
    failed: bool


class PipelineAdapter:
    def __init__(self, catalog: Catalog, pipeline: PipelineVersion, profile: EvaluationProfile):
        self.catalog = catalog
        self.pipeline = pipeline
        self.profile = profile

    def prepare(self, cpm: CPM, parameters: BaseModel, context: RunContext) -> "PipelineRun":
        return PipelineRun(self.catalog, self.pipeline, self.profile, cpm, PipelineParameters.model_validate(parameters), context)

    def execute(self, prepared: "PipelineRun", context: RunContext) -> AdapterResult:
        return prepared.execute()

    def normalize(self, outcome: AdapterResult, cpm: CPM, context: RunContext) -> AdapterResult:
        return outcome


class PipelineRun:
    def __init__(
        self, catalog: Catalog, pipeline: PipelineVersion, profile: EvaluationProfile, cpm: CPM,
        parameters: PipelineParameters, context: RunContext,
    ):
        if context.budget.axis != "wall_time_ns" or context.stage_event is None or context.publish is None:
            raise BenchmarkError("Hybrid execution requires wall-time and durable stage/checkpoint sinks")
        self.catalog, self.pipeline, self.profile = catalog, pipeline, profile
        self.cpm, self.parameters, self.context = cpm, parameters, context
        self.deadline = context.wall_limit_ns if context.wall_limit_ns is not None else context.budget.limit
        self.stage_cutoff = self.deadline - pipeline.allocation.finalization_reserve_ns
        self.stages = {stage.id: stage for stage in pipeline.stages}
        self.output: dict[str, Incumbent] = {}
        self.best: Incumbent | None = None
        self.ordinal = 0
        self.local_calls = 0
        self.credit = 0
        self.transfer_ns = 0
        self.exclusive_ns = 0
        self.failed = False

    def _priority(self, candidate: Incumbent) -> tuple:
        feasibility = candidate.audit.feasibility
        values = candidate.audit.objectives
        if feasibility != "feasible" or not values:
            return (1, sum(rule.outcome == "violated" for rule in candidate.audit.constraint_results))
        value = values[0].value
        return (0, value if self.cpm.problem_definition.objectives[0].sense == "min" else -value)

    def _consider(self, incumbent: Incumbent) -> None:
        if self.best is None or self._priority(incumbent) < self._priority(self.best):
            self.best = incumbent

    def _audit(self, solution: Solution) -> ValidationResult:
        if solution.decisions.kind != "inline":
            raise BenchmarkError("Stage adapters must expose inline decisions for the charged online audit")
        schema = self.catalog.decision_schemas.get(self.cpm.problem_definition.decision_schema_ref)
        decision = decode_model(schema, canonical_json(solution.decisions.value))
        profile = self.profile.model_copy(update={"settings": {**self.profile.settings, "audit_mode": "online"}})
        return self.catalog.evaluators.get(profile.evaluator_ref).validate_and_score(self.cpm, decision, profile)

    def _stage_batch(
        self, batch: CandidateBatch, execution_id: str, parents: tuple[str, ...], *, stamp: bool = False,
    ) -> CandidateBatch:
        def scoped(original: str) -> str:
            return f"{execution_id}-{sha256_json(original)[:20]}"

        def lineage(solution: Solution) -> tuple[str, ...]:
            return tuple(dict.fromkeys((*parents, *(scoped(parent) for parent in solution.parent_solution_ids))))

        position = ResourcePrefix(elapsed_ns=self.context.elapsed_ns()) if stamp else None
        candidates = tuple(solution.model_copy(update={
            "solution_id": scoped(solution.solution_id), "stage_execution_id": execution_id,
            "parent_solution_ids": lineage(solution), **({"available_at": position} if position else {}),
        }) for solution in batch.candidates)
        sets = tuple(group.model_copy(update={
            "set_id": scoped(group.set_id), "role": "incumbent" if len(group.solution_ids) == 1 else group.role,
            "solution_ids": tuple(scoped(id) for id in group.solution_ids),
            **({"checkpoint": position} if position else {}),
        }) for group in batch.sets)
        return CandidateBatch(candidates=candidates, sets=sets)

    def _transfers(
        self, record: StageExecution, sources: dict[str, Incumbent],
    ) -> tuple[dict[str, BaseModel], tuple[str, ...]]:
        inputs = {}
        parents = []
        for edge in self.pipeline.edges:
            if edge.to_stage != record.stage_id or edge.from_stage not in sources:
                continue
            binding = self.catalog.handoffs.get(edge.transform_ref)
            source = sources[edge.from_stage]
            if binding.requires_feasible and source.audit.feasibility != "feasible":
                continue
            started = self.context.elapsed_ns()
            value = source.solution.decisions.value if edge.from_port == "candidate" else source.handoffs.get(edge.from_port)
            if value is None:
                continue
            inputs[edge.to_port] = binding.convert(self.cpm, value)
            parents.append(source.solution.solution_id)
            payload = inputs[edge.to_port].model_dump(mode="json")
            occurred = self.context.elapsed_ns()
            duration = occurred - started
            self.transfer_ns += duration
            self.context.stage_event(StageExchange(
                run_id=record.run_id, exchange_id=f"{record.execution_id}-input-{len(inputs)}",
                source_stage_execution_id=source.solution.stage_execution_id, target_stage_execution_id=record.execution_id,
                source_solution_id=source.solution.solution_id, transform_ref=edge.transform_ref, port=edge.to_port,
                payload=payload, payload_sha256=sha256_json(payload), elapsed_ns=occurred, transform_ns=duration,
            ))
        return inputs, tuple(dict.fromkeys(parents))

    def _run_stage(
        self, stage: PipelineStage, sources: dict[str, Incumbent], cap: int, parent: StageExecution | None = None,
    ) -> StageOutcome:
        from .execution import execute_adapter
        from .planning import derive_seed

        start = self.context.elapsed_ns()
        self.ordinal += 1
        ordinal = self.ordinal
        allocated = min(stage.wall_cap_ns or cap, cap)
        if parent is None and self.pipeline.allocation.transfer_unused and stage.wall_cap_ns is not None:
            allocated = stage.wall_cap_ns + self.credit
        lease = max(0, min(allocated, cap, self.stage_cutoff - start))
        record = StageExecution(
            run_id=self.context.run_id, execution_id=f"{self.context.run_id}-stage-{ordinal}", stage_id=stage.id,
            ordinal=ordinal, parent_id=parent.execution_id if parent else None, algorithm_ref=stage.algorithm_ref,
            seed=derive_seed(self.context.seed_decimal, {"stage": stage.id, "ordinal": ordinal}, "pipeline-stage"),
            parameters=self.parameters.stages[stage.id], status="running", started_ns=start, lease_ns=lease,
        )
        self.context.stage_event(record)
        expires = start + lease
        children_ns = 0
        parents: tuple[str, ...] = ()
        output = None
        checkpoint_output = None
        diagnostics: dict[str, Json] = {}
        details = None
        failed = False

        def publish(batch: CandidateBatch) -> None:
            nonlocal checkpoint_output
            if self.context.elapsed_ns() <= expires:
                scoped = self._stage_batch(batch, record.execution_id, parents)
                self.context.publish(scoped)
                if self.context.elapsed_ns() <= expires:
                    best = min(
                        (Incumbent(solution, self._audit(solution), {}) for solution in scoped.candidates),
                        key=self._priority,
                    )
                    if self.context.elapsed_ns() <= expires and (
                        checkpoint_output is None or self._priority(best) < self._priority(checkpoint_output)
                    ):
                        checkpoint_output = best
                        self._consider(best)

        def local_refine(value: Json, batch: CandidateBatch) -> Json | None:
            nonlocal children_ns
            nested = self.pipeline.memetic
            if self.local_calls >= self.pipeline.max_invocations or self.context.elapsed_ns() >= expires:
                return None
            scoped = self._stage_batch(batch, record.execution_id, parents, stamp=True)
            self.context.publish(scoped)
            source = Incumbent(scoped.candidates[0], self._audit(scoped.candidates[0]), {"genome": value})
            self._consider(source)
            remaining = max(0, expires - self.context.elapsed_ns())
            if not remaining:
                return None
            self.local_calls += 1
            child_start = self.context.elapsed_ns()
            child = self._run_stage(self.stages[nested.local_stage], {stage.id: source}, remaining, record)
            children_ns += self.context.elapsed_ns() - child_start
            self.failed |= child.failed
            if child.failed and self.pipeline.failure_policy == "stop":
                raise BenchmarkError("A required local-search invocation failed")
            return child.output.handoffs.get("genome") if child.output else None

        try:
            if lease == 0:
                status, details = "skipped", "Stage has no remaining lease"
            else:
                inputs, parents = self._transfers(record, sources)
                algorithm, parameters = self.catalog.resolve_algorithm(MethodSelection(
                    method=MethodRef(kind="algorithm", **stage.algorithm_ref.model_dump()),
                    parameters=record.parameters,
                ))
                required = (set(algorithm.capabilities.required_input) - {"canonical_instance"}) | set(stage.required_handoffs)
                nested = self.pipeline.memetic
                if not required <= inputs.keys():
                    status, details, failed = "skipped", "Required handoff input unavailable", True
                elif self.context.elapsed_ns() >= expires:
                    status, details = "time_limit", "Stage lease elapsed during preparation"
                else:
                    staged = replace(
                        self.context, seed_decimal=record.seed, wall_limit_ns=expires, inputs=inputs, publish=publish,
                        refine=local_refine if nested and nested.parent_stage == stage.id else None,
                        refine_every=nested.every_generations if nested else 1,
                    )
                    result = execute_adapter(self.catalog.adapters.get(algorithm.adapter_ref).adapter, self.cpm,
                                             parameters, staged, algorithm.implementation.get("engine_versions"))
                    status, diagnostics, details = result.termination_reason, result.diagnostics, result.details
                    failed = status in ("error", "cancelled", "worker_lost")
                    if result.batch and not failed and self.context.elapsed_ns() <= expires:
                        batch = self._stage_batch(result.batch, record.execution_id, parents, stamp=True)
                        audited = [Incumbent(solution, self._audit(solution), result.handoffs) for solution in batch.candidates]
                        if self.context.elapsed_ns() <= expires:
                            output = min(audited, key=self._priority)
                            self.context.publish(batch)
                            self._consider(output)
                    if self.context.elapsed_ns() > expires and not failed:
                        status = "time_limit"
        except Exception as exc:
            status, details, failed = "error", str(exc) or type(exc).__name__, True
        if checkpoint_output is not None and (
            output is None or self._priority(checkpoint_output) < self._priority(output)
        ):
            output = checkpoint_output
        end = self.context.elapsed_ns()
        spent = end - start
        exclusive = max(0, spent - children_ns)
        self.exclusive_ns += exclusive
        if parent is None and self.pipeline.allocation.transfer_unused and stage.wall_cap_ns is not None:
            self.credit = max(0, min(lease, allocated) - spent)
        if status == "worker_lost":
            status = "error"
        self.context.stage_event(StageExecution.model_validate({
            **record.model_dump(), "status": status, "ended_ns": end, "exclusive_ns": exclusive,
            "input_solution_ids": parents, "output_solution_id": output.solution.solution_id if output else None,
            "feasibility": output.audit.feasibility if output else None,
            "objective": output.audit.objectives[0].value if output and output.audit.objectives else None,
            "diagnostics": {**diagnostics, "lease_overrun_ns": max(0, spent - lease)}, "details": details,
        }))
        return StageOutcome(output, failed)

    def execute(self) -> AdapterResult:
        nested = self.pipeline.memetic
        scheduled = [stage for stage in self.pipeline.stages if not nested or stage.id != nested.local_stage]
        turns = self.pipeline.max_invocations if self.pipeline.scheduler == "cooperative" else len(scheduled)
        dispatched = 0
        for index in range(turns):
            stage = scheduled[index % len(scheduled)]
            available = self.stage_cutoff - self.context.elapsed_ns()
            outcome = self._run_stage(stage, self.output, available)
            dispatched += 1
            self.failed |= outcome.failed
            if outcome.output is not None:
                prior = self.output.get(stage.id)
                if prior is None or self._priority(outcome.output) < self._priority(prior):
                    self.output[stage.id] = outcome.output
            if available <= 0 or (self.failed and self.pipeline.failure_policy == "stop"):
                break
        diagnostics = {
            "pipeline_scheduler": self.pipeline.scheduler, "stage_invocations": self.ordinal,
            "local_search_invocations": self.local_calls, "handoff_ns": self.transfer_ns,
            "sum_exclusive_stage_ns": self.exclusive_ns,
            "unscheduled_turns": turns - dispatched,
            "selected_stage_execution_id": self.best.solution.stage_execution_id if self.best else None,
        }
        position = ResourcePrefix(elapsed_ns=self.context.elapsed_ns())
        reason = "error" if self.failed else "time_limit" if position.elapsed_ns >= self.stage_cutoff else "completed"
        batch = None
        if self.best and position.elapsed_ns <= self.deadline:
            source = self.best.solution
            final = source.model_copy(update={
                "solution_id": f"{self.context.run_id}-pipeline-final", "parent_solution_ids": (source.solution_id,),
                "available_at": position, "stage_execution_id": None,
            })
            group = SolutionSet(
                set_id=f"{self.context.run_id}-pipeline-result", run_id=self.context.run_id,
                role="final" if self.best.audit.feasibility == "feasible" else "incumbent",
                solution_ids=(final.solution_id,), checkpoint=position,
            )
            batch = CandidateBatch(candidates=(final,), sets=(group,))
        return AdapterResult(
            termination_reason=reason, batch=batch, diagnostics=diagnostics,
            details="At least one required stage failed" if self.failed else None,
        )
