import json
from pathlib import Path
import subprocess
import sys

import pytest

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.execution import run_local
from algorithm_benchmark.hybrid_reporting import _stage_rows
from algorithm_benchmark.metrics import measure_trial
from algorithm_benchmark.replication import bundle_path
from algorithm_benchmark.reporting import summarize
from algorithm_benchmark.serialization import canonical_json, sha256_json
from algorithm_benchmark.statistics import ComparisonSpec, assumption_diagnostic, summarize_pairs
from test_phase4_analysis import attempt, snapshot

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "fixture_campaign.json"


def cli(*args, check=True):
    result = subprocess.run([sys.executable, "-m", "algorithm_benchmark.cli", *map(str, args)],
                            capture_output=True, timeout=60)
    if check:
        assert result.returncode == 0, result.stderr.decode()
        return json.loads(result.stdout)
    return result


def test_archive_failure_is_persisted_and_auditable(configured_store, environment, monkeypatch):
    _, artifacts, catalog, repository, plan = configured_store
    finish = repository.finish_attempt

    def reject_final_batch(*args, **kwargs):
        if kwargs.get("batch") is not None:
            raise BenchmarkError("Final batch rejected during atomic persistence")
        return finish(*args, **kwargs)

    monkeypatch.setattr(repository, "finish_attempt", reject_final_batch)
    config = plan.experiments[0]
    run_id = run_local(repository, catalog, artifacts, config.experiment_id, environment)
    attempt_state = repository.load_attempt(run_id)
    assert attempt_state.termination_reason == "error"
    assert attempt_state.audit_state == "complete"
    assert attempt_state.diagnostics["archive_error"] == "BenchmarkError"
    assert measure_trial(repository.snapshot(config.experiment_id))["feasibility"] == "unknown"


def test_failure_or_unknown_audit_is_not_reported_as_known_infeasibility_or_target_censoring():
    data = snapshot()
    data["attempts"] = [attempt("a", 5, feasibility="unknown")]
    assert measure_trial(data, target=4)["target_outcome"] == {"status": "missing", "reason": "unknown_candidate"}
    data["attempts"][0]["attempt"]["termination_reason"] = "error"
    data["attempts"][0]["csm"] = {"candidates": [], "audits": []}
    assert measure_trial(data)["feasibility"] == "unknown"


def test_bundle_paths_reject_escape_and_noncanonical_names(tmp_path):
    for path in ("../manifest.json", "/tmp/file", "./incorrect", "name//thing", "name\\thing", ""):
        with pytest.raises(BenchmarkError, match="Invalid bundle path"):
            bundle_path(tmp_path, path)
    assert bundle_path(tmp_path, "artifacts/sha256/example") == tmp_path / "artifacts/sha256/example"


def test_publication_bundle_regenerates_from_portable_data_and_rejects_tampering(tmp_path):
    pytest.importorskip("matplotlib")
    database = tmp_path / "fixture.sqlite3"
    trials = cli("fixture-run", EXAMPLE, "--database", database)["snapshots"]
    reference = trials[0]["configuration"]["campaign_ref"]
    report = tmp_path / "first"
    result = cli("report", f'{reference["id"]}@{reference["version"]}', "--database", database, "--output", report)
    assert {
        "report.pdf", "index.html", "figure_data.json", "campaign.json", "inputs.json",
        "manifest.json", "comparison_effects.csv", "runtime_boxplot.svg", "runtime_boxplot.pdf",
    } <= set(result["files"])
    assert (report / "report.pdf").read_bytes().startswith(b"%PDF")
    assert "Research question" in (report / "index.html").read_text() or "What feasible solutions" in (report / "index.html").read_text()
    document = json.loads((report / "analysis.json").read_bytes())
    assert sha256_json(json.loads((report / "inputs.json").read_bytes())) == document["metadata"]["input_sha256"]
    replay = cli("report-replay", report, "--output", tmp_path / "second", "--reaudit")
    assert replay["report_id"] == result["report_id"]
    assert replay["recomputed_audits"] == 2
    assert replay["all_files_byte_identical"]
    assert canonical_json(json.loads((tmp_path / "second" / "analysis.json").read_bytes())) == canonical_json(document)
    manifest = json.loads((report / "manifest.json").read_bytes())
    blob = report / next(name for name in manifest["files"] if name.startswith("artifacts/"))
    blob.write_bytes(b"tampered")
    error = cli("report-replay", report, "--output", tmp_path / "third", "--reaudit", check=False)
    assert error.returncode == 2 and b"checksum or size mismatch" in error.stderr


def test_selective_replay_keeps_original_frozen_configuration_and_seed(tmp_path):
    db = tmp_path / "study.sqlite3"
    plan = cli("plan", EXAMPLE, "--database", db)["experiments"]
    trial = plan[0]
    data = cli("run", EXAMPLE, "--database", db, "--experiment", trial["experiment_id"])
    snapshot_record, = data["snapshots"]
    assert snapshot_record["configuration"] == trial
    error = cli("run", EXAMPLE, "--database", db, "--experiment", "unknown", check=False)
    assert error.returncode == 2 and b"outside the frozen campaign" in error.stderr


def test_report_rejects_mixed_protocols(configured_store):
    _, _, _, repo, plan = configured_store
    first, second = [repo.snapshot(config.experiment_id) for config in plan.experiments]
    second["configuration"]["track_ref"]["version"] = "other"
    with pytest.raises(BenchmarkError, match="single track and budget"):
        summarize([first, second], ComparisonSpec())


def test_fixed_suite_interval_requires_repeated_observations():
    groups = {"a": {"first": [3], "second": [9]}, "b": {"first": [5], "second": [4]}}
    fixed, = summarize_pairs(groups, ComparisonSpec(resamples=100))["pairs"]
    sampled, = summarize_pairs(groups, ComparisonSpec(resamples=100, block_assumption="independent_instances"))["pairs"]
    assert fixed["effect"] == sampled["effect"] == 1.5
    assert fixed["interval"] is None
    assert sampled["interval"] == [-2, 5]


def test_assumption_diagnostics_are_explicit_and_require_suitable_samples():
    pytest.importorskip("scipy")
    assert assumption_diagnostic("shapiro", [1, 2, 3])["p_value"] == pytest.approx(1)
    assert assumption_diagnostic("levene", [0, 2, 5], [3, 5, 8])["p_value"] == pytest.approx(1)
    with pytest.raises(BenchmarkError, match="Sample shape or variability"):
        assumption_diagnostic("shapiro", [1, 1, 1])


def test_stage_delta_uses_best_incoming_candidate_for_maximization():
    data = snapshot()
    data["definitions"]["problem_definition"]["objectives"][0]["sense"] = "max"
    record = attempt("output", 8)
    for input_id, value in (("earlier", 2), ("better", 6)):
        record["csm"]["audits"].extend(attempt(input_id, value)["csm"]["audits"])
    record["stages"] = [{
        "output_solution_id": "output", "input_solution_ids": ["earlier", "better"], "stage_id": "refine",
        "ordinal": 1, "execution_id": "stage", "parent_id": None, "status": "completed",
        "lease_ns": 10, "started_ns": 0, "ended_ns": 9, "exclusive_ns": 9, "seed": "4",
        "details": None, "diagnostics": {},
    }]
    data["attempts"] = [record]
    stage, = _stage_rows(data, {"method": "m", "instance": "i", "replicate": 0, "run_id": "r"})
    assert stage["input_objective"] == 6 and stage["objective_change"] == 2
