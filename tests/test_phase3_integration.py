import json
from pathlib import Path
import subprocess
import sys

import pytest

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.cli import _environment
from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.execution import run_local
from algorithm_benchmark.models.common import Ref
from algorithm_benchmark.models.experiment import Campaign
from algorithm_benchmark.models.solution import CSM
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.serialization import canonical_json, decode_model, read_model
from algorithm_benchmark.storage.artifacts import ArtifactStore
from algorithm_benchmark.storage.database import Database
from algorithm_benchmark.storage.repository import Repository

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def cli(*args, check=True):
    return subprocess.run(
        [sys.executable, "-m", "algorithm_benchmark.cli", *map(str, args)],
        capture_output=True, timeout=30, check=check,
    )


def read_campaign(name):
    return read_model(Campaign, EXAMPLES / f"{name}_campaign.json")


def rebuild(campaign, **updates):
    return decode_model(Campaign, canonical_json(campaign.model_dump(mode="json") | updates))


def method(id):
    return {"method": {"kind": "algorithm", "id": id, "version": "1"}}


def test_registration_and_capability_checks_reject_incompatible_comparisons():
    catalog = local_catalog()
    planner = Planner(catalog)
    numerical = read_campaign("bbob")
    spatial = read_campaign("strip")
    for campaign, ids, expected_count in (
        (numerical, {"random-search", "differential-evolution"}, 12),
        (spatial, {"bottom-left", "cp-sat-strip"}, 4),
    ):
        plan = planner.compile(campaign)
        assert len(plan.experiments) == expected_count
        assert {experiment.method.id for experiment in plan.experiments} == ids
        for id in ids:
            definition = catalog.algorithms.get(Ref(id=id, version="1"))
            assert definition.capabilities.formulation_refs
            assert definition.capabilities.constraint_modes
            assert definition.capabilities.optional_diagnostics
            assert catalog.adapters.get(definition.adapter_ref)
    with pytest.raises(BenchmarkError, match="does not support the problem formulation"):
        planner.compile(rebuild(spatial, methods=[method("random-search")]))
    with pytest.raises(BenchmarkError, match="Budget axis"):
        planner.compile(rebuild(numerical, budgets=[{"axis": "wall_time_ns", "limit": 100}]))
    with pytest.raises(BenchmarkError, match="Invalid parameters"):
        planner.compile(rebuild(spatial, methods=[method("cp-sat-strip") | {"parameters": {"workers": True}}]))


@pytest.mark.parametrize(("name", "dependencies"), [("bbob", ("ioh", "scipy")), ("strip", ("ortools",))])
def test_all_adapters_use_common_cli_repository_and_audit(tmp_path, name, dependencies):
    for dependency in dependencies:
        pytest.importorskip(dependency)
    file = EXAMPLES / f"{name}_campaign.json"
    database = tmp_path / "study.sqlite3"
    planned = json.loads(cli("plan", file, "--database", database).stdout)
    completed = json.loads(cli("run", file, "--database", database).stdout)
    assert {item["experiment_id"] for item in planned["experiments"]} == {
        item["configuration"]["experiment_id"] for item in completed["snapshots"]
    }
    for snapshot in completed["snapshots"]:
        config = snapshot["configuration"]
        recorded, = snapshot["attempts"]
        attempt = recorded["attempt"]
        assert attempt["audit_state"] == "complete"
        assert attempt["candidate_availability"] == "present"
        assert all(dependency in recorded["environment"]["software"] for dependency in dependencies)
        model = decode_model(CSM, canonical_json(recorded["csm"]))
        assert model.audits[0].result.feasibility == "feasible"
        assert model.candidates[0].decisions.artifact.sha256 == snapshot["artifact_manifest"][0]["sha256"]
        if name == "bbob":
            assert attempt["termination_reason"] == "budget_exhausted"
            assert attempt["budget_used"]["objective_evaluations"] == 61
            assert attempt["diagnostics"]["provider_evaluations"] == 61
        else:
            assert attempt["termination_reason"] == "completed"
            assert attempt["budget_used"]["objective_evaluations"] is None
            assert attempt["diagnostics"]["wall_budget_overrun_ns"] == 0
            assert model.audits[0].result.objectives[0].value == 3
        exported = cli("export", config["experiment_id"], "--database", database)
        assert exported.stdout == canonical_json(snapshot) + b"\n"


def test_native_status_preserved_when_solver_returns_no_solution(tmp_path):
    pytest.importorskip("ortools")
    campaign = rebuild(
        read_campaign("strip"), id="overfull-probe", methods=[method("cp-sat-strip")],
        instance_refs=[{"id": "strip-overfull", "version": "1"}],
    )
    config_path = tmp_path / "overfull.json"
    config_path.write_bytes(canonical_json(campaign))
    database = tmp_path / "study.sqlite3"
    snapshot, = json.loads(cli("run", config_path, "--database", database).stdout)["snapshots"]
    recorded, = snapshot["attempts"]
    attempt = recorded["attempt"]
    assert attempt["termination_reason"] == "completed"
    assert attempt["diagnostics"]["native_status"] == "INFEASIBLE"
    assert attempt["candidate_availability"] == "none" and attempt["audit_state"] == "complete"
    assert recorded["csm"]["candidates"] == recorded["csm"]["audits"] == []


def test_no_post_deadline_candidate_is_persisted(tmp_path):
    pytest.importorskip("ortools")
    campaign = rebuild(
        read_campaign("strip"), id="deadline-probe", budgets=[{"axis": "wall_time_ns", "limit": 1}],
    )
    config_path = tmp_path / "deadline.json"
    config_path.write_bytes(canonical_json(campaign))
    output = json.loads(cli("run", config_path, "--database", tmp_path / "study.sqlite3").stdout)
    for snapshot in output["snapshots"]:
        recorded, = snapshot["attempts"]
        attempt = recorded["attempt"]
        assert attempt["termination_reason"] == "time_limit"
        assert attempt["diagnostics"]["wall_budget_overrun_ns"] > 0
        assert not recorded["csm"]["candidates"]


def test_counted_adapter_failure_is_persisted_and_audited(tmp_path):
    pytest.importorskip("ioh")
    pytest.importorskip("scipy")

    class FailingOracle:
        def __init__(self, _):
            pass

        def evaluate(self, _):
            raise RuntimeError("injected objective failure")

    store = ArtifactStore(tmp_path / "artifacts")
    catalog = local_catalog(store)
    catalog.oracles = type(catalog.oracles)("objective oracle")
    catalog.oracles.register(Ref(id="bbob-boxed", version="1"), FailingOracle)
    campaign = rebuild(
        read_campaign("bbob"), id="failed-probe", methods=[method("random-search")],
        instance_refs=[{"id": "bbob-f1-d2-i1", "version": "1"}],
    )
    planner = Planner(catalog)
    plan = planner.compile(campaign)
    trial, = plan.experiments
    database = Database(tmp_path / "study.sqlite3")
    try:
        database.migrate()
        repository = Repository(database, store)
        planner.persist(plan, repository)
        run_id = run_local(repository, catalog, store, trial.experiment_id, _environment())
        attempt = repository.load_attempt(run_id)
        assert attempt.termination_reason == "error"
        assert attempt.budget_used.objective_evaluations == 1
        assert attempt.details == "injected objective failure"
        assert attempt.diagnostics["error_type"] == "RuntimeError"
        assert attempt.audit_state == "complete"
        assert not repository.load_csm(run_id).candidates
        database.check_integrity()
    finally:
        database.close()
