"""Local adapter invocation, shared by standalone and hybrid methods."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic_ns, process_time_ns
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from .errors import BenchmarkError
from .evaluation import audit_attempt
from .models.common import ArtifactPayload, Json, Ref
from .models.experiment import BudgetUsed, EnvironmentManifest, ExperimentConfig, MethodSelection
from .models.pipeline import StageExchange, StageExecution
from .models.problem import CPM
from .models.solution import CandidateBatch
from .oracles import CountedOracle
from .ports import AdapterResult, AlgorithmAdapter, RunContext
from .pipeline import PipelineAdapter, PipelineParameters, preflight
from .registry import Catalog
from .serialization import canonical_json, decode_model
from .storage.artifacts import ArtifactStore
from .storage.repository import Repository


@contextmanager
def local_ownership(database_path: Path) -> Iterator[None]:
    try:
        import fcntl
    except ImportError as exc:
        raise BenchmarkError("Local adapter invocation requires POSIX file locking") from exc
    # Retain the fixture lock name so Phase 2 and Phase 3 use the same lock.
    lock_path = database_path.with_name(database_path.name + ".fixture.lock")
    with lock_path.open("a+b") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BenchmarkError("Another fixture process owns this database lock for local execution") from exc
        yield


def _store_batch(store: ArtifactStore, config: ExperimentConfig, batch: CandidateBatch) -> CandidateBatch:
    positions = [candidate.available_at for candidate in batch.candidates]
    positions.extend(group.checkpoint for group in batch.sets)
    if config.wall_limit_ns is not None and any(item.elapsed_ns > config.wall_limit_ns for item in positions):
        raise BenchmarkError("Adapter exposed a result after the wall deadline")
    if config.budget.axis == "objective_evaluations" and any(
        item.objective_evaluations is None or item.objective_evaluations > config.budget.limit for item in positions
    ):
        raise BenchmarkError("Adapter exposed a result without an eligible evaluation count")

    stored = []
    for candidate in batch.candidates:
        if candidate.decisions.kind == "inline":
            reference = store.put_bytes(canonical_json(candidate.decisions.value), "application/json")
            candidate = candidate.model_copy(update={"decisions": ArtifactPayload(artifact=reference)})
        stored.append(candidate)
    return CandidateBatch(candidates=tuple(stored), sets=batch.sets)


def run_local(
    repository: Repository, catalog: Catalog, store: ArtifactStore, experiment_id: str,
    environment: EnvironmentManifest, *, after_checkpoint: Callable[[], None] | None = None,
    propagate_errors: bool = False, supervised: bool = False,
) -> str:
    config = repository.load_config(experiment_id)
    owner = f"local-owner-{uuid4().hex}"
    with local_ownership(repository.database.path):
        for attempt in repository.list_attempts(experiment_id):
            if attempt.execution_state != "terminal":
                if not attempt.owner_id.startswith(("local-owner-", "fixture-owner-")):
                    raise BenchmarkError("Active attempt is owned by a different runner")
                repository.recover_interrupted(experiment_id, attempt.owner_id)
        attempts = repository.list_attempts(experiment_id)
        for attempt in attempts:
            if attempt.audit_state != "complete":
                audit_attempt(catalog, repository, store, attempt.run_id)
        if attempts and attempts[-1].termination_reason != "worker_lost":
            return attempts[-1].run_id

        cpm = catalog.resolve(config.instance_ref)
        track = catalog.tracks.get(config.track_ref)
        if config.pipeline is not None:
            preflight(catalog, config.pipeline, cpm, track, config.budget)
        else:
            method = catalog.algorithms.get(Ref(id=config.method.id, version=config.method.version))
            compatibility = catalog.check(cpm, track, method, config.budget)
            if not compatibility.eligible or compatibility.mapping == "surrogate":
                raise BenchmarkError("Incompatible stored method: " + ", ".join(compatibility.reasons or ("surrogate mapping",)))
        adapter, parameters, engine_versions = bind_method(catalog, config)
        if "reference_values" not in track.allowed_information:
            cpm = cpm.model_copy(update={"instance": cpm.instance.model_copy(update={"references": ()})})
        return _invoke(
            repository, catalog, store, config, cpm, adapter, parameters, environment, owner,
            engine_versions=engine_versions,
            after_checkpoint=after_checkpoint, propagate_errors=propagate_errors, supervised=supervised,
        )


@dataclass(frozen=True)
class Receipt:
    result: AdapterResult
    usage: BudgetUsed
    error: Exception | None = None


def bind_method(catalog: Catalog, config: ExperimentConfig) -> tuple[AlgorithmAdapter[Any, Any], BaseModel, Json]:
    if config.method.kind == "pipeline":
        definition = config.pipeline
        if definition is None or (definition.id, definition.version) != (config.method.id, config.method.version):
            raise BenchmarkError("Pipeline trial is missing its frozen definition")
        return (
            PipelineAdapter(catalog, definition, catalog.evaluation_profiles.get(config.evaluation_profile_ref)),
            decode_model(PipelineParameters, canonical_json(config.parameters)), None,
        )
    method, parameters = catalog.resolve_algorithm(MethodSelection(method=config.method, parameters=config.parameters))
    return catalog.adapters.get(method.adapter_ref).adapter, parameters, method.implementation.get("engine_versions")


def execute_adapter(
    adapter: AlgorithmAdapter[Any, Any], cpm: CPM, parameters: BaseModel, context: RunContext, engine_versions: Json,
) -> AdapterResult:
    if isinstance(engine_versions, dict):
        for distribution, expected in engine_versions.items():
            try:
                actual = version(distribution)
            except PackageNotFoundError as exc:
                raise BenchmarkError(f"Missing {distribution}. Install this track's locked optional extra.") from exc
            if actual != expected:
                raise BenchmarkError(f"Expected {distribution}=={expected}, found {actual}")
    prepared = adapter.prepare(cpm, parameters, context)
    outcome = adapter.execute(prepared, context)
    return adapter.normalize(outcome, cpm, context)


def invoke_adapter(
    catalog: Catalog, config: ExperimentConfig, cpm: CPM, adapter: AlgorithmAdapter[Any, Any],
    parameters: BaseModel, run_id: str, start: int, engine_versions: Json,
    *, publish: Callable[[CandidateBatch], None] | None = None, submitted: Callable[[int], None] | None = None,
    stage_event: Callable[[StageExecution | StageExchange], None] | None = None,
) -> Receipt:
    """Execute the same adapter lifecycle in-process or inside a supervised worker."""
    starts_cpu = process_time_ns()

    def elapsed() -> int:
        return monotonic_ns() - start

    oracle = None
    exception = None
    counted = config.budget.axis == "objective_evaluations"
    try:
        formulation = cpm.problem_definition.ref
        if counted and formulation in catalog.oracles:
            oracle = CountedOracle(catalog.oracles.get(formulation)(cpm), config.budget.limit, submitted)
        context = RunContext(
            run_id, config.budget, config.seed.named_streams["algorithm"], elapsed, oracle,
            config.wall_limit_ns, publish, stage_event=stage_event,
        )
        result = execute_adapter(adapter, cpm, parameters, context, engine_versions)
    except Exception as exc:
        exception = exc
        result = AdapterResult(
            termination_reason="error", details=str(exc) or type(exc).__name__,
            diagnostics={"error_type": type(exc).__name__},
        )
    method_elapsed = elapsed()
    diagnostics = {**result.diagnostics, "worker_cpu_ns": process_time_ns() - starts_cpu}
    if "sum_exclusive_stage_ns" in diagnostics:
        diagnostics["pipeline_overhead_ns"] = max(0, method_elapsed - diagnostics["sum_exclusive_stage_ns"])
    reason = result.termination_reason
    if config.wall_limit_ns is not None:
        overrun = max(0, method_elapsed - config.wall_limit_ns)
        diagnostics["wall_budget_overrun_ns"] = overrun
        if overrun and reason not in ("error", "cancelled"):
            reason = "time_limit"
    usage = BudgetUsed(
        wall_time_ns=method_elapsed,
        objective_evaluations=(oracle.evaluations if oracle else 0) if counted else None,
        iterations=result.iterations,
    )
    return Receipt(result.model_copy(update={"termination_reason": reason, "diagnostics": diagnostics}), usage, exception)


def _invoke(
    repository: Repository, catalog: Catalog, store: ArtifactStore, config: ExperimentConfig, cpm: CPM,
    adapter: AlgorithmAdapter[Any, Any], parameters: BaseModel, environment: EnvironmentManifest,
    owner: str, *, engine_versions: Json, after_checkpoint: Callable[[], None] | None, propagate_errors: bool,
    supervised: bool,
) -> str:
    run = repository.create_attempt(config.experiment_id, owner, environment)
    repository.start_attempt(run.run_id, owner)

    def persist_checkpoint(batch: CandidateBatch) -> None:
        repository.record_checkpoint(run.run_id, owner, _store_batch(store, config, batch))

    def persist_stage(event: StageExecution | StageExchange) -> None:
        repository.record_stage_event(run.run_id, owner, event)

    if supervised:
        from .supervisor import supervise

        receipt = supervise(cpm, config, run.run_id, persist_checkpoint, persist_stage)
    else:
        receipt = invoke_adapter(
            catalog, config, cpm, adapter, parameters, run.run_id, monotonic_ns(), engine_versions,
            publish=persist_checkpoint if config.pipeline is not None else None,
            stage_event=persist_stage if config.pipeline is not None else None,
        )
    result = receipt.result
    if result.batch is not None and result.termination_reason == "time_limit" and config.wall_limit_ns is not None:
        positions = [item.available_at for item in result.batch.candidates]
        positions.extend(group.checkpoint for group in result.batch.sets)
        if any(position.elapsed_ns > config.wall_limit_ns for position in positions):
            result = result.model_copy(update={
                "batch": None, "diagnostics": {**result.diagnostics, "discarded_late_final_batch": True},
            })
    archive_started = monotonic_ns()
    try:
        batch = _store_batch(store, config, result.batch) if result.batch is not None else None
        if after_checkpoint is not None and batch is not None:
            repository.record_checkpoint(run.run_id, owner, batch)
            batch = None
            after_checkpoint()
        archive_ns = monotonic_ns() - archive_started
        repository.finish_attempt(
            run.run_id, owner, result.termination_reason, receipt.usage, batch=batch, details=result.details,
            diagnostics={**result.diagnostics, "archive_preparation_ns": archive_ns},
        )
    except Exception as exc:
        repository.finish_attempt(
            run.run_id, owner, "error", receipt.usage, details=str(exc) or type(exc).__name__,
            diagnostics={**result.diagnostics, "archive_error": type(exc).__name__},
        )
        if propagate_errors:
            raise
    else:
        if receipt.error is not None and propagate_errors:
            raise receipt.error
    audit_started = monotonic_ns()
    try:
        audit_attempt(catalog, repository, store, run.run_id)
    except Exception:
        if propagate_errors or not supervised:
            raise
    finally:
        repository.annotate_run(run.run_id, {"offline_audit_ns": monotonic_ns() - audit_started})
    return run.run_id
