import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from algorithm_benchmark.fixture import fixture_ownership
from algorithm_benchmark.serialization import canonical_json, sha256_json

CAMPAIGN = Path(__file__).resolve().parents[1] / "examples" / "fixture_campaign.json"


def invoke(*arguments, check=True, hash_seed="1"):
    return subprocess.run(
        [sys.executable, "-m", "algorithm_benchmark.cli", *map(str, arguments)],
        check=check, capture_output=True, env={**os.environ, "PYTHONHASHSEED": hash_seed}, timeout=20,
    )


def test_cli_plan_audit_export_and_stable_hash(tmp_path):
    validation = invoke("validate", CAMPAIGN)
    assert json.loads(validation.stdout)["experiments"] == 2

    reordered = json.loads(CAMPAIGN.read_bytes())
    reordered["methods"].reverse()
    second_campaign = tmp_path / "reordered.json"
    second_campaign.write_text(json.dumps(reordered))
    database = tmp_path / "study.sqlite3"
    plan = invoke("plan", CAMPAIGN, "--database", database)
    same_plan = invoke("plan", second_campaign, "--database", database, hash_seed="987")
    assert same_plan.stdout == plan.stdout

    run = invoke("--log-level", "INFO", "fixture-run", CAMPAIGN, "--database", database)
    assert b"Audited fixture attempt" in run.stderr
    snapshots = json.loads(run.stdout)["snapshots"]
    assert len(snapshots) == 2
    results = {}
    for snapshot in snapshots:
        experiment = snapshot["configuration"]
        attempt, = snapshot["attempts"]
        assert attempt["attempt"]["termination_reason"] == "completed"
        assert attempt["attempt"]["audit_state"] == "complete"
        solution, = attempt["csm"]["candidates"]
        assert solution["reported_diagnostics"]["claimed_objective"] == -999.0
        assert solution["decisions"]["kind"] == "artifact"
        blob, = snapshot["artifact_manifest"]
        assert blob["sha256"] == solution["decisions"]["artifact"]["sha256"]
        assert (database.with_name(database.name + ".artifacts") / blob["path"]).is_file()
        assert [event["event_type"] for event in attempt["events"]] == ["started", "checkpoint", "finished"]
        audit, = attempt["csm"]["audits"]
        results[experiment["parameters"]["outcome"]] = audit["result"]
        exported = invoke("export", experiment["experiment_id"], "--database", database)
        assert exported.stdout == canonical_json(snapshot) + b"\n"
        body = {key: value for key, value in snapshot.items() if key != "snapshot_sha256"}
        assert snapshot["snapshot_sha256"] == sha256_json(body)
    assert results["feasible"]["feasibility"] == "feasible"
    assert results["feasible"]["objectives"][0]["value"] == 0.0
    assert results["infeasible"]["feasibility"] == "infeasible"
    assert results["infeasible"]["objectives"][0]["value"] == 4.0
    assert results["infeasible"]["constraint_results"][0]["violation"] == 1.0
    assert invoke("fixture-run", CAMPAIGN, "--database", database).stdout == run.stdout


@pytest.mark.skipif(os.name != "posix", reason="requires the local fixture ownership lock")
def test_real_process_exit_preserves_checkpoint_and_retries(configured_store):
    database, artifacts, _, repository, plan = configured_store
    experiment = next(config for config in plan.experiments if config.parameters["outcome"] == "feasible")
    child_code = """
import os
import sys
from pathlib import Path
from algorithm_benchmark.cli import _environment
from algorithm_benchmark.fixture import fixture_catalog, run_fixture
from algorithm_benchmark.storage.artifacts import ArtifactStore
from algorithm_benchmark.storage.database import Database
from algorithm_benchmark.storage.repository import Repository

database = Database(Path(sys.argv[1]))
database.migrate()
artifacts = ArtifactStore(Path(sys.argv[2]))
repository = Repository(database, artifacts)
run_fixture(repository, fixture_catalog(artifacts), artifacts, sys.argv[3], _environment(),
            after_checkpoint=lambda: os._exit(73))
"""
    crashed = subprocess.run(
        [sys.executable, "-c", child_code, str(database.path), str(artifacts.root), experiment.experiment_id],
        capture_output=True, timeout=20, check=False,
    )
    assert crashed.returncode == 73, crashed.stderr.decode()
    interrupted, = repository.list_attempts(experiment.experiment_id)
    assert interrupted.execution_state == "running"
    assert interrupted.candidate_availability == "partial"
    checkpoint = repository.load_csm(interrupted.run_id)
    assert len(checkpoint.candidates) == 1 and checkpoint.sets[0].event_seq == 1

    result = invoke("fixture-run", CAMPAIGN, "--database", database.path, "--artifacts", artifacts.root)
    snapshot = next(item for item in json.loads(result.stdout)["snapshots"] if item["configuration"]["parameters"]["outcome"] == "feasible")
    lost, recovered = snapshot["attempts"]
    assert lost["attempt"]["termination_reason"] == "worker_lost"
    assert lost["attempt"]["budget_used"]["wall_time_ns"] is None
    assert lost["attempt"]["attempt"] == 1 and lost["attempt"]["audit_state"] == "complete"
    assert lost["csm"]["candidates"] == [checkpoint.candidates[0].model_dump(mode="json")]
    assert recovered["attempt"]["attempt"] == 2
    assert recovered["attempt"]["retry_of"] == interrupted.run_id
    assert recovered["attempt"]["termination_reason"] == "completed"
    assert snapshot["configuration"]["seed"] == experiment.seed.model_dump(mode="json")
    database.check_integrity()


@pytest.mark.skipif(os.name != "posix", reason="requires the local fixture ownership lock")
def test_live_fixture_cannot_be_recovered_by_second_process(tmp_path):
    database = tmp_path / "study.sqlite3"
    with fixture_ownership(database):
        concurrent = invoke("fixture-run", CAMPAIGN, "--database", database, check=False)
        assert concurrent.returncode == 2
        assert b"Another fixture process owns this database" in concurrent.stderr


def test_invalid_cli_input_never_creates_database(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema_version":"1.0","schema_version":"1.0"}')
    database = tmp_path / "absent.sqlite3"
    result = invoke("plan", bad, "--database", database, check=False)
    assert result.returncode == 2
    assert not result.stdout
    assert b"Duplicate JSON key" in result.stderr
    assert not database.exists()


def test_export_unknown_database_is_read_only(tmp_path):
    database = tmp_path / "with space #1.sqlite3"
    missing = invoke("export", "missing", "--database", database, check=False)
    assert missing.returncode == 2
    assert not database.exists()
    results = invoke("fixture-run", CAMPAIGN, "--database", database)
    snapshot = json.loads(results.stdout)["snapshots"][0]
    exported = invoke("export", snapshot["configuration"]["experiment_id"], "--database", database)
    assert exported.stdout == canonical_json(snapshot) + b"\n"
