import io
import sqlite3

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.evaluation import audit_attempt
from algorithm_benchmark.fixture import run_fixture
from algorithm_benchmark.models.common import InlinePayload, Ref, ResourcePrefix
from algorithm_benchmark.models.experiment import BudgetUsed
from algorithm_benchmark.models.solution import CandidateBatch, Solution, SolutionSet
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.serialization import canonical_json
from algorithm_benchmark.storage.artifacts import CHUNK_SIZE, ArtifactStore


def test_artifact_dedup_streaming_and_corruption(tmp_path):
    store = ArtifactStore(tmp_path / "objects")
    payload = b"a" * (CHUNK_SIZE + 10)
    reference = store.put(io.BytesIO(payload), "application/octet-stream")
    assert store.put_bytes(payload, "text/plain").sha256 == reference.sha256
    assert reference.size_bytes == len(payload)
    assert store.read(reference) == payload
    assert not list(store.root.glob(".staging-*"))
    store.path_for(reference).write_bytes(b"b" * len(payload))
    with pytest.raises(BenchmarkError, match="checksum"):
        store.read(reference)
    with pytest.raises(BenchmarkError, match="checksum"):
        store.put_bytes(payload, "text/plain")
    assert not list(store.root.glob(".staging-*"))


def test_artifact_missing_and_failed_stream(tmp_path):
    class BrokenStream(io.BytesIO):
        def read(self, size=-1):
            if self.tell() != 0:
                raise OSError("fixture stream fault")
            return super().read(size)

    store = ArtifactStore(tmp_path / "objects")
    with pytest.raises(OSError, match="stream fault"):
        store.put(BrokenStream(b"x"), "text/plain")
    assert not list(store.root.rglob("*"))
    reference = store.put_bytes(b"data", "text/plain")
    store.path_for(reference).unlink()
    with pytest.raises(BenchmarkError, match="missing"):
        store.verify(reference)


def test_migration_integrity_and_repeated_planning(configured_store):
    database, _, catalog, repository, plan = configured_store
    database.migrate()
    Planner(catalog).persist(plan, repository)
    with database.transaction() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0004_panel_measurements"
        assert connection.exec_driver_sql("SELECT count(*) FROM experiment_config").scalar_one() == len(plan.experiments)
        assert connection.exec_driver_sql("SELECT count(*) FROM experiment_definition").scalar_one() >= 20
    for experiment in plan.experiments:
        assert repository.load_config(experiment.experiment_id) == experiment
    database.check_integrity()


def test_definition_versions_are_immutable_in_database(configured_store):
    database, _, catalog, repository, plan = configured_store
    suite = catalog.suites.get(plan.campaign.suite_ref)
    new_body = suite.model_copy(update={"description": "Altered without a version change"})
    with pytest.raises(BenchmarkError, match="Immutable suite"):
        repository.save_plan(plan, (("suite", new_body),))
    with database.transaction() as connection:
        description = connection.exec_driver_sql("SELECT json_extract(body, '$.description') FROM definition WHERE kind = 'suite'").scalar_one()
    assert description == suite.description


def test_database_rejects_cross_run_references(configured_store, environment):
    database, artifacts, catalog, repository, plan = configured_store
    first, second = plan.experiments
    first_run = run_fixture(repository, catalog, artifacts, first.experiment_id, environment)
    second_run = run_fixture(repository, catalog, artifacts, second.experiment_id, environment)
    first_csm = repository.load_csm(first_run)
    second_csm = repository.load_csm(second_run)
    with pytest.raises(IntegrityError), database.transaction(write=True) as connection:
        connection.exec_driver_sql("INSERT INTO set_member VALUES (?, ?, ?, ?)", (
            first_run, first_csm.sets[0].set_id, second_csm.candidates[0].solution_id, 50,
        ))
    with pytest.raises(IntegrityError), database.transaction(write=True) as connection:
        connection.exec_driver_sql("INSERT INTO solution_lineage VALUES (?, ?, ?)", (
            first_run, first_csm.candidates[0].solution_id, second_csm.candidates[0].solution_id,
        ))
    database.check_integrity()


def test_integrity_checker_detects_foreign_key_violations(configured_store):
    database, *_ = configured_store
    with sqlite3.connect(database.path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("INSERT INTO artifact VALUES (?, ?)", ("0" * 64, 1))
        connection.execute("INSERT INTO definition VALUES (?, ?, ?, ?, ?, ?)", (
            "instance", "foreign-artifact", "1", "fake", "{}", "1" * 64,
        ))
    with pytest.raises(BenchmarkError, match="integrity check failed"):
        database.check_integrity()


def test_artifact_reference_and_checkpoint_are_transactional(configured_store, environment):
    database, artifacts, catalog, repository, plan = configured_store
    experiment = plan.experiments[0]
    run = repository.create_attempt(experiment.experiment_id, "owner", environment)
    repository.start_attempt(run.run_id, "owner")
    cpm = catalog.resolve(experiment.instance_ref)
    missing = artifacts.put_bytes(b"missing soon", "application/json")
    artifacts.path_for(missing).unlink()
    candidate = Solution(
        solution_id="c-rollback", run_id=run.run_id, class_ref=cpm.problem_class.ref,
        definition_ref=cpm.problem_definition.ref, instance_ref=cpm.instance.ref,
        decision_schema_ref=cpm.problem_definition.decision_schema_ref,
        decisions={"kind": "artifact", "artifact": missing},
        available_at=ResourcePrefix(elapsed_ns=3),
    )
    group = SolutionSet(
        set_id="rollback-final", run_id=run.run_id, role="final",
        solution_ids=(candidate.solution_id,), checkpoint=candidate.available_at,
    )
    with pytest.raises(BenchmarkError, match="missing"):
        repository.record_checkpoint(run.run_id, "owner", CandidateBatch(candidates=(candidate,), sets=(group,)))
    with database.transaction() as connection:
        assert connection.execute(select(repository.tables["run_event"].c.event_type)).scalars().all() == ["started"]
        assert connection.exec_driver_sql("SELECT count(*) FROM artifact").scalar_one() == 0
    assert repository.load_csm(run.run_id).candidates == ()
    assert repository.load_attempt(run.run_id).candidate_availability == "none"
    database.check_integrity()


def test_unknown_decision_is_audited_and_round_trips(configured_store, environment):
    database, artifacts, catalog, repository, plan = configured_store
    experiment = plan.experiments[0]
    run = repository.create_attempt(experiment.experiment_id, "owner", environment)
    repository.start_attempt(run.run_id, "owner")
    cpm = catalog.resolve(experiment.instance_ref)
    candidate = Solution(
        solution_id="c-invalid-shape", run_id=run.run_id, class_ref=cpm.problem_class.ref,
        definition_ref=cpm.problem_definition.ref, instance_ref=cpm.instance.ref,
        decision_schema_ref=cpm.problem_definition.decision_schema_ref,
        decisions=InlinePayload(value={"x": [1.0], "unit": "wrong"}),
        available_at=ResourcePrefix(elapsed_ns=3),
    )
    group = SolutionSet(
        set_id="invalid-final", run_id=run.run_id, role="final",
        solution_ids=(candidate.solution_id,), checkpoint=candidate.available_at,
    )
    repository.finish_attempt(
        run.run_id, "owner", "completed", BudgetUsed(wall_time_ns=5),
        batch=CandidateBatch(candidates=(candidate,), sets=(group,)),
    )
    audit_attempt(catalog, repository, artifacts, run.run_id)
    csm = repository.load_csm(run.run_id)
    assert csm.audits[0].result.feasibility == "unknown"
    assert csm.audits[0].result.evidence
    assert csm.audits[0].result.objectives == ()
    assert repository.load_attempt(run.run_id).audit_state == "complete"
    database.check_integrity()


def test_attempt_ownership_and_retry_constraints(configured_store, environment):
    database, _, _, repository, plan = configured_store
    config = plan.experiments[0]
    first = repository.create_attempt(config.experiment_id, "first-owner", environment)
    with pytest.raises(BenchmarkError, match="active attempt"):
        repository.create_attempt(config.experiment_id, "another-owner", environment)
    with pytest.raises(BenchmarkError, match="belong"):
        repository.start_attempt(first.run_id, "another-owner")
    assert repository.recover_interrupted(config.experiment_id, "another-owner") == ()
    with pytest.raises(IntegrityError), database.transaction(write=True) as connection:
        connection.exec_driver_sql("UPDATE experiment_run SET state='terminal' WHERE run_id=?", (first.run_id,))
    recovered, = repository.recover_interrupted(config.experiment_id, "first-owner")
    assert recovered.termination_reason == "worker_lost"
    second = repository.create_attempt(config.experiment_id, "second-owner", environment)
    assert (second.attempt, second.retry_of) == (2, first.run_id)
    database.check_integrity()


def test_artifact_checksum_error_is_recorded_and_retry_is_a_new_assessment(configured_store, environment):
    _, artifacts, catalog, repository, plan = configured_store
    experiment = next(config for config in plan.experiments if config.parameters["outcome"] == "feasible")

    def break_artifact():
        run = repository.list_attempts(experiment.experiment_id)[-1]
        candidate = repository.load_csm(run.run_id).candidates[0]
        artifacts.path_for(candidate.decisions.artifact).write_bytes(b"bad")

    with pytest.raises(BenchmarkError, match="checksum"):
        run_fixture(repository, catalog, artifacts, experiment.experiment_id, environment, after_checkpoint=break_artifact)
    failed = repository.list_attempts(experiment.experiment_id)[-1]
    assert failed.audit_state == "error"
    candidate = repository.load_csm(failed.run_id).candidates[0]
    artifacts.path_for(candidate.decisions.artifact).write_bytes(canonical_json({"unit": "dimensionless", "x": [0.0, 0.0]}))
    assert run_fixture(repository, catalog, artifacts, experiment.experiment_id, environment) == failed.run_id
    snapshot = repository.snapshot(experiment.experiment_id)
    assert snapshot["attempts"][0]["attempt"]["audit_state"] == "complete"
    assert {item["state"] for item in snapshot["attempts"][0]["assessments"]} == {"error", "complete"}
