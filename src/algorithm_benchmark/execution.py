"""Local stand-alone adapter invocation, shared by the fixture and Phase 3 tracks."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic_ns
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from .errors import BenchmarkError
from .evaluation import audit_attempt
from .models.common import ArtifactPayload, Json, Ref
from .models.experiment import BudgetUsed, EnvironmentManifest, ExperimentConfig
from .models.problem import CPM
from .models.solution import CandidateBatch
from .oracles import CountedOracle
from .ports import AlgorithmAdapter, RunContext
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
    if config.budget.axis == "wall_time_ns" and any(item.elapsed_ns > config.budget.limit for item in positions):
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
    propagate_errors: bool = False,
) -> str:
    config = repository.load_config(experiment_id)
    if config.method.kind != "algorithm":
        raise BenchmarkError("Local invocation requires a stand-alone algorithm")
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
        method = catalog.algorithms.get(Ref(id=config.method.id, version=config.method.version))
        compatibility = catalog.check(cpm, track, method, config.budget)
        if not compatibility.eligible or compatibility.mapping == "surrogate":
            raise BenchmarkError("Incompatible stored method: " + ", ".join(compatibility.reasons or ("surrogate mapping",)))
        binding = catalog.adapters.get(method.adapter_ref)
        parameters = decode_model(catalog.parameter_schemas.get(method.parameter_schema_ref), canonical_json(config.parameters))
        if "reference_values" not in track.allowed_information:
            cpm = cpm.model_copy(update={"instance": cpm.instance.model_copy(update={"references": ()})})
        return _invoke(
            repository, catalog, store, config, cpm, binding.adapter, parameters, environment, owner,
            engine_versions=method.implementation.get("engine_versions"),
            after_checkpoint=after_checkpoint, propagate_errors=propagate_errors,
        )


def _invoke(
    repository: Repository, catalog: Catalog, store: ArtifactStore, config: ExperimentConfig, cpm: CPM,
    adapter: AlgorithmAdapter[Any, Any], parameters: BaseModel, environment: EnvironmentManifest,
    owner: str, *, engine_versions: Json, after_checkpoint: Callable[[], None] | None, propagate_errors: bool,
) -> str:
    run = repository.create_attempt(config.experiment_id, owner, environment)
    repository.start_attempt(run.run_id, owner)
    start = monotonic_ns()

    def elapsed() -> int:
        return monotonic_ns() - start

    oracle = None
    counted = config.budget.axis == "objective_evaluations"
    try:
        if isinstance(engine_versions, dict):
            for distribution, expected in engine_versions.items():
                try:
                    actual = version(distribution)
                except PackageNotFoundError as exc:
                    raise BenchmarkError(f"Missing {distribution}. Install this track's locked optional extra.") from exc
                if actual != expected:
                    raise BenchmarkError(f"Expected {distribution}=={expected}, found {actual}")
        formulation = cpm.problem_definition.ref
        if counted and formulation in catalog.oracles:
            oracle = CountedOracle(catalog.oracles.get(formulation)(cpm), config.budget.limit)
        context = RunContext(run.run_id, config.budget, config.seed.named_streams["algorithm"], elapsed, oracle)
        prepared = adapter.prepare(cpm, parameters, context)
        outcome = adapter.execute(prepared, context)
        result = adapter.normalize(outcome, cpm, context)
        # End the method clock after canonical normalization. Persistence and offline audit follow.
        method_elapsed = elapsed()
        batch = None
        if result.batch is not None:
            batch = _store_batch(store, config, result.batch)
        if after_checkpoint is not None and batch is not None:
            repository.record_checkpoint(run.run_id, owner, batch)
            batch = None
            after_checkpoint()
        reason = result.termination_reason
        diagnostics = result.diagnostics
        measured = BudgetUsed(
            wall_time_ns=method_elapsed, objective_evaluations=(oracle.evaluations if oracle else 0) if counted else None,
            iterations=result.iterations,
        )
        if config.budget.axis == "wall_time_ns":
            overrun = max(0, method_elapsed - config.budget.limit)
            diagnostics = {**diagnostics, "wall_budget_overrun_ns": overrun}
            if overrun and reason not in ("error", "cancelled"):
                reason = "time_limit"
        repository.finish_attempt(
            run.run_id, owner, reason, measured, batch=batch, details=result.details, diagnostics=diagnostics,
        )
    except Exception as exc:
        repository.finish_attempt(
            run.run_id, owner, "error",
            BudgetUsed(wall_time_ns=elapsed(), objective_evaluations=(oracle.evaluations if oracle else 0) if counted else None),
            details=str(exc) or type(exc).__name__, diagnostics={"error_type": type(exc).__name__},
        )
        if propagate_errors:
            raise
    audit_attempt(catalog, repository, store, run.run_id)
    return run.run_id
