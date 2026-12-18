from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Connection, select

from ..errors import BenchmarkError
from ..models.common import ArtifactRef, Definition, Json, Ref
from ..models.experiment import Attempt, BudgetUsed, EnvironmentManifest, ExperimentConfig, MetricProfile, Plan, RunEvent, TerminationReason
from ..models.method import AlgorithmVersion
from ..models.pipeline import StageExchange, StageExecution
from ..models.problem import ProblemDefinition, ProblemInstance
from ..models.solution import (
    CSM, CandidateBatch, ConstraintResult, ObjectiveValue, Solution, SolutionAudit, SolutionSet, ValidationResult,
)
from ..serialization import canonical_json, decode_model, load_json, sha256_json
from .artifacts import ArtifactStore
from .database import Database


def _json(value: object) -> str:
    return canonical_json(value).decode("utf-8")


def _now() -> datetime:
    return datetime.now(UTC)


class Repository:
    def __init__(self, database: Database, artifacts: ArtifactStore | None = None):
        self.database = database
        self.artifacts = artifacts
        self.tables = database.metadata.tables

    def _artifact(self, connection: Connection, reference: ArtifactRef) -> str:
        if self.artifacts is None:
            raise BenchmarkError("An artifact store is required")
        self.artifacts.verify(reference)
        table = self.tables["artifact"]
        size = connection.execute(select(table.c.size_bytes).where(table.c.sha256 == reference.sha256)).scalar_one_or_none()
        if size is None:
            connection.execute(table.insert().values(sha256=reference.sha256, size_bytes=reference.size_bytes))
        elif size != reference.size_bytes:
            raise BenchmarkError("Artifact size disagrees with the registered content")
        return reference.sha256

    def _definition_body(self, connection: Connection, kind: str, reference: Ref) -> str:
        table = self.tables["definition"]
        row = connection.execute(select(table.c.body, table.c.content_sha256).filter_by(
            kind=kind, stable_id=reference.id, version=reference.version,
        )).one_or_none()
        if row is None:
            raise BenchmarkError(f"Unknown stored {kind}: {reference.id}@{reference.version}")
        if sha256_json(load_json(row.body)) != row.content_sha256:
            raise BenchmarkError(f"Definition checksum mismatch: {reference.id}@{reference.version}")
        return row.body

    def _save_definition(self, connection: Connection, kind: str, definition: Definition) -> None:
        table = self.tables["definition"]
        keys = {"kind": kind, "stable_id": definition.id, "version": definition.version}
        body = _json(definition)
        previous = connection.execute(select(table.c.body).filter_by(**keys)).scalar_one_or_none()
        if previous is not None:
            if previous != body:
                raise BenchmarkError(f"Immutable {kind} version changed: {definition.id}@{definition.version}")
            return
        artifact = None
        if isinstance(definition, ProblemInstance) and definition.input.kind == "artifact":
            artifact = self._artifact(connection, definition.input.artifact)
        connection.execute(table.insert().values(
            **keys, content_sha256=sha256_json(definition), body=body, artifact_sha256=artifact,
        ))

    def save_plan(self, plan: Plan, definitions: tuple[tuple[str, Definition], ...]) -> None:
        configs = self.tables["experiment_config"]
        links = self.tables["experiment_definition"]
        with self.database.transaction(write=True) as connection:
            for kind, record in definitions:
                self._save_definition(connection, kind, record)
            for experiment in plan.experiments:
                body = _json(experiment)
                digest = experiment.config_sha256
                if experiment.campaign_ref != plan.campaign.ref or experiment.experiment_id != f"exp-{digest}":
                    raise BenchmarkError("Experiment does not match its campaign or configuration digest")
                if "algorithm" not in experiment.seed.named_streams:
                    raise BenchmarkError("A resolved experiment needs an algorithm seed stream")
                if experiment.method.kind == "pipeline":
                    expected = Ref(id=experiment.method.id, version=experiment.method.version)
                    if experiment.pipeline is None or experiment.pipeline.ref != expected or (
                        self._definition_body(connection, "pipeline", expected) != _json(experiment.pipeline)
                    ):
                        raise BenchmarkError("Pipeline trial is missing its exact frozen definition")
                elif experiment.pipeline is not None:
                    raise BenchmarkError("Standalone trial cannot carry a pipeline definition")
                existing = connection.execute(select(configs.c.config_json).where(
                    configs.c.experiment_id == experiment.experiment_id,
                )).scalar_one_or_none()
                if existing is not None:
                    if existing != body:
                        raise BenchmarkError("Immutable experiment configuration changed")
                    continue
                refs = self._config_references(connection, experiment)
                connection.execute(configs.insert().values(
                    experiment_id=experiment.experiment_id, config_sha256=digest, config_json=body,
                ))
                connection.execute(links.insert(), [
                    {"experiment_id": experiment.experiment_id, "kind": kind, "stable_id": ref.id, "version": ref.version}
                    for kind, ref in refs.items()
                ])

    def _config_references(self, connection: Connection, experiment: ExperimentConfig) -> dict[str, Ref]:
        instance = decode_model(ProblemInstance, self._definition_body(connection, "benchmark_instance", experiment.instance_ref))
        formulation = decode_model(ProblemDefinition, self._definition_body(connection, "problem_definition", instance.definition_ref))
        method_ref = Ref(id=experiment.method.id, version=experiment.method.version)
        refs = {
            "campaign": experiment.campaign_ref, "suite": experiment.suite_ref, "track": experiment.track_ref,
            "problem_class": formulation.class_ref, "problem_definition": formulation.ref,
            "benchmark_instance": instance.ref, "execution_profile": experiment.execution_profile_ref,
            "evaluation_profile": experiment.evaluation_profile_ref, "metric_profile": experiment.metric_profile_ref,
            experiment.method.kind: method_ref,
        }
        if experiment.method.kind == "algorithm":
            algorithm = decode_model(AlgorithmVersion, self._definition_body(connection, "algorithm", method_ref))
            if algorithm.definition_ref is not None:
                refs["algorithm_definition"] = algorithm.definition_ref
        return refs

    def _config(self, connection: Connection, experiment_id: str) -> ExperimentConfig:
        table = self.tables["experiment_config"]
        row = connection.execute(select(table.c.config_json, table.c.config_sha256).filter_by(
            experiment_id=experiment_id,
        )).one_or_none()
        if row is None:
            raise BenchmarkError(f"Unknown experiment: {experiment_id}")
        config = decode_model(ExperimentConfig, row.config_json)
        if config.config_sha256 != row.config_sha256 or config.experiment_id != experiment_id:
            raise BenchmarkError("Stored experiment configuration checksum mismatch")
        return config

    def load_config(self, experiment_id: str) -> ExperimentConfig:
        with self.database.transaction() as connection:
            return self._config(connection, experiment_id)

    def _attempt(self, connection: Connection, run_id: str) -> Attempt:
        table = self.tables["experiment_run"]
        body = connection.execute(select(table.c.body).filter_by(run_id=run_id)).scalar_one_or_none()
        if body is None:
            raise BenchmarkError(f"Unknown attempt: {run_id}")
        return decode_model(Attempt, body)

    def load_attempt(self, run_id: str) -> Attempt:
        with self.database.transaction() as connection:
            return self._attempt(connection, run_id)

    def _attempts(self, connection: Connection, experiment_id: str) -> tuple[Attempt, ...]:
        table = self.tables["experiment_run"]
        rows = connection.execute(select(table.c.body).filter_by(experiment_id=experiment_id).order_by(table.c.attempt))
        return tuple(decode_model(Attempt, row.body) for row in rows)

    def list_attempts(self, experiment_id: str) -> tuple[Attempt, ...]:
        with self.database.transaction() as connection:
            self._config(connection, experiment_id)
            return self._attempts(connection, experiment_id)

    def create_attempt(self, experiment_id: str, owner_id: str, environment: EnvironmentManifest) -> Attempt:
        table = self.tables["experiment_run"]
        with self.database.transaction(write=True) as connection:
            self._config(connection, experiment_id)
            previous = self._attempts(connection, experiment_id)
            parent = previous[-1] if previous else None
            if parent is not None and parent.execution_state != "terminal":
                raise BenchmarkError("Experiment already has an active attempt")
            self._save_definition(connection, "environment", environment)
            run = Attempt(
                run_id=f"run-{uuid4().hex}", experiment_id=experiment_id,
                attempt=1 if parent is None else parent.attempt + 1,
                retry_of=None if parent is None else parent.run_id, owner_id=owner_id,
                execution_state="planned", created_at=_now(), environment_manifest_ref=environment.ref,
            )
            connection.execute(table.insert().values(
                run_id=run.run_id, experiment_id=experiment_id, attempt=run.attempt, retry_of=run.retry_of,
                owner_id=owner_id, state=run.execution_state, environment_id=environment.id,
                environment_version=environment.version, body=_json(run),
            ))
            return run

    def _update_attempt(self, connection: Connection, run: Attempt, **changes: object) -> Attempt:
        changed = Attempt.model_validate({**run.model_dump(), **changes})
        table = self.tables["experiment_run"]
        result = connection.execute(table.update().where(
            table.c.run_id == run.run_id, table.c.state == run.execution_state, table.c.owner_id == run.owner_id,
        ).values(state=changed.execution_state, termination_reason=changed.termination_reason, body=_json(changed)))
        if result.rowcount != 1:
            raise BenchmarkError("Attempt changed during the state transition")
        return changed

    @staticmethod
    def _check_owner(run: Attempt, owner_id: str, expected: str) -> None:
        if run.owner_id != owner_id or run.execution_state != expected:
            raise BenchmarkError(f"Attempt must be {expected} and belong to the current owner")

    def _last_event(self, connection: Connection, run_id: str) -> RunEvent | None:
        table = self.tables["run_event"]
        body = connection.execute(select(table.c.body).filter_by(run_id=run_id).order_by(
            table.c.seq.desc(),
        ).limit(1)).scalar_one_or_none()
        return None if body is None else decode_model(RunEvent, body)

    def _event(
        self, connection: Connection, run_id: str, event_type: str, elapsed_ns: int, **fields: object,
    ) -> RunEvent:
        previous = self._last_event(connection, run_id)
        if previous is not None and elapsed_ns < previous.elapsed_ns:
            raise BenchmarkError("Event time cannot move backwards")
        event = RunEvent(
            run_id=run_id, seq=0 if previous is None else previous.seq + 1, event_type=event_type,
            elapsed_ns=elapsed_ns, **fields,
        )
        table = self.tables["run_event"]
        connection.execute(table.insert().values(
            run_id=event.run_id, seq=event.seq, elapsed_ns=elapsed_ns, event_type=event_type, body=_json(event),
        ))
        return event

    def start_attempt(self, run_id: str, owner_id: str) -> Attempt:
        with self.database.transaction(write=True) as connection:
            run = self._attempt(connection, run_id)
            self._check_owner(run, owner_id, "planned")
            self._event(connection, run_id, "started", 0)
            return self._update_attempt(connection, run, execution_state="running", started_at=_now())

    def _record_batch(self, connection: Connection, run: Attempt, batch: CandidateBatch) -> None:
        experiment = self._config(connection, run.experiment_id)
        refs = self._config_references(connection, experiment)
        definition = decode_model(ProblemDefinition, self._definition_body(connection, "problem_definition", refs["problem_definition"]))
        elapsed_ns = max(group.checkpoint.elapsed_ns for group in batch.sets)
        stages = {solution.stage_execution_id for solution in batch.candidates}
        checkpoint = self._event(
            connection, run.run_id, "checkpoint", elapsed_ns,
            payload={"solution_ids": [solution.solution_id for solution in batch.candidates]},
            stage_execution_id=next(iter(stages)) if len(stages) == 1 else None,
        )
        candidates = self.tables["solution"]
        lineage = self.tables["solution_lineage"]
        sets = self.tables["solution_set"]
        members = self.tables["set_member"]
        available_parents = set(connection.execute(select(candidates.c.solution_id).filter_by(run_id=run.run_id)).scalars())
        for solution in batch.candidates:
            if (
                solution.run_id != run.run_id or solution.instance_ref != experiment.instance_ref
                or solution.class_ref != definition.class_ref or solution.definition_ref != definition.ref
                or solution.decision_schema_ref != definition.decision_schema_ref
            ):
                raise BenchmarkError("Solution does not match the attempt's problem and decision schema")
            if not set(solution.parent_solution_ids) <= available_parents:
                raise BenchmarkError("Solution parents must already be available in the same run")
            if solution.available_at.elapsed_ns > elapsed_ns:
                raise BenchmarkError("Solution timestamp exceeds the recorded checkpoint")
            artifact = None
            if solution.decisions.kind == "artifact":
                artifact = self._artifact(connection, solution.decisions.artifact)
            connection.execute(candidates.insert().values(
                run_id=run.run_id, solution_id=solution.solution_id, artifact_sha256=artifact, body=_json(solution),
            ))
            if solution.stage_execution_id is not None:
                connection.execute(self.tables["stage_candidate"].insert().values(
                    run_id=run.run_id, solution_id=solution.solution_id, execution_id=solution.stage_execution_id,
                ))
            for parent_id in solution.parent_solution_ids:
                connection.execute(lineage.insert().values(
                    run_id=run.run_id, solution_id=solution.solution_id, parent_solution_id=parent_id,
                ))
            available_parents.add(solution.solution_id)
        for group in batch.sets:
            if group.event_seq not in (None, checkpoint.seq):
                raise BenchmarkError("Solution set references a different checkpoint event")
            stored_group = group.model_copy(update={"event_seq": checkpoint.seq})
            connection.execute(sets.insert().values(
                set_id=group.set_id, run_id=run.run_id, event_seq=checkpoint.seq,
                role=group.role, body=_json(stored_group),
            ))
            for ordinal, member in enumerate(group.solution_ids):
                connection.execute(members.insert().values(
                    run_id=run.run_id, set_id=group.set_id, solution_id=member, ordinal=ordinal,
                ))

    def record_checkpoint(self, run_id: str, owner_id: str, batch: CandidateBatch) -> None:
        with self.database.transaction(write=True) as connection:
            run = self._attempt(connection, run_id)
            self._check_owner(run, owner_id, "running")
            self._record_batch(connection, run, batch)
            self._update_attempt(connection, run, candidate_availability="partial")

    def record_stage_event(self, run_id: str, owner_id: str, event: StageExecution | StageExchange) -> None:
        table = self.tables["stage_execution"]
        with self.database.transaction(write=True) as connection:
            run = self._attempt(connection, run_id)
            self._check_owner(run, owner_id, "running")
            config = self._config(connection, run.experiment_id)
            if event.run_id != run_id or config.pipeline is None:
                raise BenchmarkError("Stage event does not belong to the current pipeline attempt")
            if isinstance(event, StageExchange):
                if sha256_json(event.payload) != event.payload_sha256:
                    raise BenchmarkError("Stage exchange payload checksum mismatch")
                connection.execute(self.tables["stage_exchange"].insert().values(
                    run_id=run_id, exchange_id=event.exchange_id, source_execution_id=event.source_stage_execution_id,
                    target_execution_id=event.target_stage_execution_id, source_solution_id=event.source_solution_id,
                    elapsed_ns=event.elapsed_ns, body=_json(event),
                ))
                self._event(connection, run_id, "stage_handoff", event.elapsed_ns,
                            stage_execution_id=event.target_stage_execution_id, payload={"exchange_id": event.exchange_id})
                return
            if not any(stage.id == event.stage_id and stage.algorithm_ref == event.algorithm_ref for stage in config.pipeline.stages):
                raise BenchmarkError("Stage event disagrees with the frozen pipeline")
            keys = {"run_id": run_id, "execution_id": event.execution_id}
            if event.status == "running":
                connection.execute(table.insert().values(
                    **keys, ordinal=event.ordinal, parent_id=event.parent_id, status=event.status, body=_json(event),
                ))
                self._event(connection, run_id, "stage_started", event.started_ns, stage_execution_id=event.execution_id,
                            payload={"stage_id": event.stage_id, "lease_ns": event.lease_ns})
                return
            existing = connection.execute(select(table.c.body).filter_by(**keys, status="running")).scalar_one_or_none()
            if existing is None or event.ended_ns is None:
                raise BenchmarkError("A stage must be running before it can finish")
            previous = decode_model(StageExecution, existing)
            immutable = ("ordinal", "stage_id", "parent_id", "algorithm_ref", "parameters", "seed", "started_ns", "lease_ns")
            if any(getattr(event, key) != getattr(previous, key) for key in immutable):
                raise BenchmarkError("Stage finish changed the allocated execution")
            if event.output_solution_id is not None:
                candidates = self.tables["stage_candidate"]
                if connection.execute(select(candidates.c.solution_id).filter_by(
                    **keys, solution_id=event.output_solution_id,
                )).scalar_one_or_none() is None:
                    raise BenchmarkError("Stage output is not a durable candidate for this execution")
            self._close_stage(connection, event, event.ended_ns)

    def _close_stage(self, connection: Connection, stage: StageExecution, timestamp: int) -> None:
        table = self.tables["stage_execution"]
        connection.execute(table.update().where(
            table.c.run_id == stage.run_id, table.c.execution_id == stage.execution_id,
        ).values(status=stage.status, body=_json(stage)))
        self._event(connection, stage.run_id, "stage_finished", timestamp, stage_execution_id=stage.execution_id,
                    payload={"status": stage.status, "output_solution_id": stage.output_solution_id})

    def _finish(
        self, connection: Connection, run: Attempt, reason: TerminationReason,
        budget: BudgetUsed, details: str | None, diagnostics: dict[str, Json] | None = None,
    ) -> Attempt:
        last = self._last_event(connection, run.run_id)
        last_elapsed = 0 if last is None else last.elapsed_ns
        elapsed = last_elapsed if budget.wall_time_ns is None else budget.wall_time_ns
        stage_table = self.tables["stage_execution"]
        active = connection.execute(select(stage_table.c.body).filter_by(
            run_id=run.run_id, status="running",
        ).order_by(stage_table.c.ordinal.desc())).scalars().all()
        for body in active:
            stage = decode_model(StageExecution, body)
            terminal = StageExecution.model_validate({
                **stage.model_dump(), "status": "time_limit" if reason == "time_limit" else "cancelled",
                "ended_ns": budget.wall_time_ns, "details": "Root attempt ended before a stage terminal message",
            })
            self._close_stage(connection, terminal, elapsed)
        table = self.tables["solution"]
        has_candidates = connection.execute(select(table.c.solution_id).filter_by(run_id=run.run_id).limit(1)).first() is not None
        availability = "none"
        if has_candidates:
            final_set = self.tables["solution_set"]
            delivered = connection.execute(select(final_set.c.set_id).where(
                final_set.c.run_id == run.run_id, final_set.c.role.in_(("final", "pareto_front")),
            ).limit(1)).first() is not None
            availability = "present" if delivered and reason in ("completed", "budget_exhausted") else "partial"
        self._event(
            connection, run.run_id, "finished", elapsed,
            severity="INFO" if reason == "completed" else "WARNING", payload={"reason": reason},
        )
        return self._update_attempt(
            connection, run, execution_state="terminal", termination_reason=reason, finished_at=_now(),
            budget_used=budget, details=details, diagnostics=diagnostics or {},
            candidate_availability=availability,
        )

    def finish_attempt(
        self, run_id: str, owner_id: str, reason: TerminationReason, budget: BudgetUsed,
        *, batch: CandidateBatch | None = None, details: str | None = None, diagnostics: dict[str, Json] | None = None,
    ) -> Attempt:
        with self.database.transaction(write=True) as connection:
            run = self._attempt(connection, run_id)
            self._check_owner(run, owner_id, "running")
            if batch is not None:
                self._record_batch(connection, run, batch)
            return self._finish(connection, run, reason, budget, details, diagnostics)

    def recover_interrupted(self, experiment_id: str, stale_owner_id: str) -> tuple[Attempt, ...]:
        """Close attempts for an owner the caller has proved cannot still be running."""
        with self.database.transaction(write=True) as connection:
            recovery = []
            for run in self._attempts(connection, experiment_id):
                if run.execution_state != "terminal" and run.owner_id == stale_owner_id:
                    recovery.append(self._finish(
                        connection, run, "worker_lost", BudgetUsed(), "Previous local owner exited",
                    ))
            return tuple(recovery)

    def annotate_run(self, run_id: str, diagnostics: dict[str, Json]) -> None:
        with self.database.transaction(write=True) as connection:
            attempt = self._attempt(connection, run_id)
            if attempt.execution_state != "terminal":
                raise BenchmarkError("Post-run diagnostics require a terminal attempt")
            self._update_attempt(connection, attempt, diagnostics={**attempt.diagnostics, **diagnostics})

    def _solutions(self, connection: Connection, run_id: str) -> tuple[Solution, ...]:
        table = self.tables["solution"]
        rows = connection.execute(select(table.c.body).filter_by(run_id=run_id).order_by(table.c.solution_id))
        return tuple(decode_model(Solution, row.body) for row in rows)

    def _result_values(
        self, connection: Connection, table_name: str, assessment_id: str, solution_id: str,
    ) -> list[str]:
        table = self.tables[table_name]
        return list(connection.execute(select(table.c.body).filter_by(
            assessment_id=assessment_id, solution_id=solution_id,
        ).order_by(table.c.ordinal)).scalars())

    def _csm(self, connection: Connection, run_id: str) -> CSM:
        run_assessment = self.tables["run_assessment"]
        audit_table = self.tables["solution_audit"]
        sets = self.tables["solution_set"]
        rows = connection.execute(select(
            audit_table, run_assessment.c.profile_id, run_assessment.c.profile_version,
        ).join(run_assessment, audit_table.c.assessment_id == run_assessment.c.assessment_id).where(
            audit_table.c.run_id == run_id,
        ).order_by(audit_table.c.assessment_id, audit_table.c.solution_id)).all()
        audits = []
        for row in rows:
            objectives = self._result_values(connection, "objective_value", row.assessment_id, row.solution_id)
            constraints = self._result_values(connection, "constraint_result", row.assessment_id, row.solution_id)
            audits.append(SolutionAudit(
                assessment_id=row.assessment_id, solution_id=row.solution_id,
                evaluation_profile_ref=Ref(id=row.profile_id, version=row.profile_version),
                result=ValidationResult(
                    feasibility=row.feasibility, evidence=row.evidence, measurements=load_json(row.measurements),
                    objectives=tuple(decode_model(ObjectiveValue, value) for value in objectives),
                    constraint_results=tuple(decode_model(ConstraintResult, value) for value in constraints),
                ),
            ))
        groups = tuple(
            decode_model(SolutionSet, body)
            for body in connection.execute(select(sets.c.body).filter_by(run_id=run_id).order_by(
                sets.c.event_seq, sets.c.set_id,
            )).scalars()
        )
        member_table = self.tables["set_member"]
        members = defaultdict(list)
        for set_id, solution_id in connection.execute(select(
            member_table.c.set_id, member_table.c.solution_id,
        ).filter_by(run_id=run_id).order_by(member_table.c.set_id, member_table.c.ordinal)):
            members[set_id].append(solution_id)
        if any(group.solution_ids != tuple(members[group.set_id]) for group in groups):
            raise BenchmarkError("Stored solution-set membership disagrees with its canonical record")
        return CSM(
            run_id=run_id, candidates=self._solutions(connection, run_id),
            sets=groups, audits=tuple(audits),
        )

    def load_csm(self, run_id: str) -> CSM:
        with self.database.transaction() as connection:
            self._attempt(connection, run_id)
            return self._csm(connection, run_id)

    def save_assessment(
        self, run_id: str, assessment_id: str, profile: Ref,
        audits: tuple[SolutionAudit, ...] = (), *, error: str | None = None,
    ) -> None:
        with self.database.transaction(write=True) as connection:
            run = self._attempt(connection, run_id)
            if run.execution_state != "terminal":
                raise BenchmarkError("Only terminal attempts can be audited")
            config = self._config(connection, run.experiment_id)
            if config.evaluation_profile_ref != profile:
                raise BenchmarkError("Evaluation profile does not match the frozen configuration")
            state = "complete" if error is None else "error"
            records = self.tables["run_assessment"]
            previous = connection.execute(select(records).filter_by(assessment_id=assessment_id)).one_or_none()
            if previous is not None:
                csm = self._csm(connection, run_id)
                stored = {item.solution_id: item for item in csm.audits if item.assessment_id == assessment_id}
                if previous.run_id == run_id and previous.error == error and stored == {item.solution_id: item for item in audits}:
                    return
                raise BenchmarkError("Immutable assessment already exists")
            candidates = self._solutions(connection, run_id)
            requested = {audit.solution_id for audit in audits}
            if error is not None and audits:
                raise BenchmarkError("A failed assessment cannot publish solution audits")
            if error is None and (len(requested) != len(audits) or requested != {solution.solution_id for solution in candidates}):
                raise BenchmarkError("A completed assessment must audit every retained candidate exactly once")
            refs = self._config_references(connection, config)
            definition = decode_model(ProblemDefinition, self._definition_body(connection, "problem_definition", refs["problem_definition"]))
            connection.execute(records.insert().values(
                assessment_id=assessment_id, run_id=run_id, profile_id=profile.id,
                profile_version=profile.version, state=state, error=error,
            ))
            for audit in audits:
                if audit.assessment_id != assessment_id or audit.evaluation_profile_ref != profile:
                    raise BenchmarkError("Solution audit descriptor does not match the assessment")
                self._save_solution_audit(connection, run_id, definition, audit)
            if run.audit_state != "complete":
                self._update_attempt(connection, run, audit_state=state)

    def _save_solution_audit(
        self, connection: Connection, run_id: str, definition: ProblemDefinition, audit: SolutionAudit,
    ) -> None:
        objective_specs = {item.key: item for item in definition.objectives}
        constraint_specs = {item.key: item for item in definition.constraints}
        keys = {"assessment_id": audit.assessment_id, "solution_id": audit.solution_id}
        result = audit.result
        if result.feasibility == "feasible":
            reported_rules = {item.key for item in result.constraint_results}
            if any(rule.hardness == "hard" and rule.key not in reported_rules for rule in definition.constraints):
                raise BenchmarkError("Feasible solution audit is missing a hard constraint")
            if {item.key for item in result.objectives} != objective_specs.keys():
                raise BenchmarkError("Feasible solution audit is missing an objective value")
        connection.execute(self.tables["solution_audit"].insert().values(
            **keys, run_id=run_id, feasibility=result.feasibility, evidence=result.evidence, measurements=_json(result.measurements),
        ))
        for ordinal, value in enumerate(result.objectives):
            spec = objective_specs.get(value.key)
            if spec is None or spec.unit != value.unit:
                raise BenchmarkError("Audit objective disagrees with its formulation")
            connection.execute(self.tables["objective_value"].insert().values(
                **keys, result_key=value.key, ordinal=ordinal, body=_json(value),
            ))
        for ordinal, value in enumerate(result.constraint_results):
            spec = constraint_specs.get(value.key)
            if spec is None or (spec.unit, spec.hardness) != (value.unit, value.hardness):
                raise BenchmarkError("Audit constraint disagrees with its formulation")
            connection.execute(self.tables["constraint_result"].insert().values(
                **keys, result_key=value.key, subject=value.subject or "", ordinal=ordinal, body=_json(value),
            ))

    def snapshot(self, experiment_id: str) -> dict[str, object]:
        with self.database.transaction() as connection:
            return self._snapshot(connection, experiment_id)

    def campaign_snapshot(self, campaign: Ref) -> list[dict[str, object]]:
        links = self.tables["experiment_definition"]
        with self.database.transaction() as connection:
            ids = connection.execute(select(links.c.experiment_id).filter_by(
                kind="campaign", stable_id=campaign.id, version=campaign.version,
            ).order_by(links.c.experiment_id)).scalars().all()
            if not ids:
                raise BenchmarkError(f"No planned trials for {campaign.id}@{campaign.version}")
            return [self._snapshot(connection, experiment_id) for experiment_id in ids]

    def save_research_output(
        self, kind: str, document: dict[str, object], artifacts: dict[str, ArtifactRef],
    ) -> str:
        table = self.tables["research_output"]
        links = self.tables["research_artifact"]
        manifest = {name: ref.model_dump(mode="json") for name, ref in artifacts.items()}
        body = {"document": document, "artifacts": manifest}
        output_id = f"{kind}-{sha256_json(body)}"
        with self.database.transaction(write=True) as connection:
            existing = connection.execute(select(table.c.output_id).filter_by(output_id=output_id)).scalar_one_or_none()
            if existing is None:
                connection.execute(table.insert().values(output_id=output_id, kind=kind, body=_json(body)))
            for name, artifact in artifacts.items():
                digest = self._artifact(connection, artifact)
                if existing is None:
                    connection.execute(links.insert().values(
                        output_id=output_id, name=name, sha256=digest, media_type=artifact.media_type,
                    ))
        return output_id

    def _snapshot(self, connection: Connection, experiment_id: str) -> dict[str, object]:
        config = self._config(connection, experiment_id)
        attempts = self._attempts(connection, experiment_id)
        refs = self._config_references(connection, config)
        definitions = {
            kind: load_json(self._definition_body(connection, kind, ref)) for kind, ref in refs.items()
        }
        profile = decode_model(
            MetricProfile, self._definition_body(connection, "metric_profile", config.metric_profile_ref),
        )
        definitions["metrics"] = [
            load_json(self._definition_body(connection, "metric", ref)) for ref in profile.metric_refs
        ]
        instance = decode_model(
            ProblemInstance, self._definition_body(connection, "benchmark_instance", config.instance_ref),
        )
        references = set()
        if instance.input.kind == "artifact":
            references.add(instance.input.artifact)
        events = self.tables["run_event"]
        assessments = self.tables["run_assessment"]
        bundles = []
        for run in attempts:
            event_bodies = connection.execute(select(events.c.body).filter_by(run_id=run.run_id).order_by(events.c.seq)).scalars()
            csm = self._csm(connection, run.run_id)
            references.update(
                solution.decisions.artifact for solution in csm.candidates if solution.decisions.kind == "artifact"
            )
            assessment_rows = connection.execute(select(assessments).filter_by(run_id=run.run_id).order_by(
                assessments.c.assessment_id,
            )).mappings()
            bundles.append({
                "attempt": run.model_dump(mode="json"),
                "environment": load_json(self._definition_body(connection, "environment", run.environment_manifest_ref)),
                "events": [load_json(body) for body in event_bodies], "csm": csm.model_dump(mode="json"),
                "assessments": [dict(row) for row in assessment_rows],
            })
            if config.pipeline is not None:
                for field, name, order in (("stages", "stage_execution", "ordinal"), ("exchanges", "stage_exchange", "elapsed_ns")):
                    table = self.tables[name]
                    values = connection.execute(select(table.c.body).filter_by(run_id=run.run_id).order_by(table.c[order])).scalars()
                    bundles[-1][field] = [load_json(body) for body in values]
        artifact_manifest = []
        for reference in sorted(references, key=lambda item: (item.sha256, item.media_type)):
            if self.artifacts is None:
                raise BenchmarkError("An artifact store is required to export referenced blobs")
            self.artifacts.verify(reference)
            artifact_manifest.append({
                **reference.model_dump(mode="json"),
                "path": self.artifacts.relative_path(reference).as_posix(),
            })
        content = {
            "schema_version": "1.0", "hashing_profile": config.hashing_profile,
            "config_sha256": config.config_sha256, "configuration": config.model_dump(mode="json"),
            "definitions": definitions, "attempts": bundles, "artifact_manifest": artifact_manifest,
        }
        if config.pipeline is not None:
            stage_algorithms = dict.fromkeys(stage.algorithm_ref for stage in config.pipeline.stages)
            definitions["stage_algorithms"] = [
                load_json(self._definition_body(connection, "algorithm", ref)) for ref in stage_algorithms
            ]
        return {**content, "snapshot_sha256": sha256_json(content)}
