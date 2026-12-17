import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic_ns, sleep

import pytest

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.fixture import FixtureAdapter, FixtureParameters
from algorithm_benchmark.models.common import Ref
from algorithm_benchmark.models.experiment import Campaign
from algorithm_benchmark.planning import Planner, dispatch_order
from algorithm_benchmark.ports import RunContext
from algorithm_benchmark.serialization import canonical_json, decode_model
import algorithm_benchmark.supervisor as supervisor

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def invoke(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "algorithm_benchmark.cli", *map(str, args)],
        capture_output=True, timeout=45, check=True, cwd=cwd,
    )


def _slow_worker(channel, parent_pid, cpm, config, run_id):
    os.setsid()
    channel.send(("ready", None))
    start = channel.recv()
    channel.send(("submission", 1))
    channel.recv()
    context = RunContext(run_id, config.budget, "1", lambda: monotonic_ns() - start)
    adapter = FixtureAdapter()
    result = adapter.normalize(adapter.execute(FixtureParameters(), context), cpm, context)
    channel.send(("checkpoint", result.batch))
    channel.recv()
    sleep(20)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group deadlines")
def test_supervisor_kills_worker_and_retains_predeadline_checkpoint(monkeypatch):
    data = json.loads((EXAMPLES / "fixture_campaign.json").read_bytes())
    data["controls"] = {"runtime_limit_ns": 500_000_000, "record_checkpoints": True}
    plan = Planner(local_catalog()).compile(decode_model(Campaign, canonical_json(data)))
    config = plan.experiments[0]
    cpm = local_catalog().resolve(config.instance_ref)
    monkeypatch.setattr(supervisor, "_worker", _slow_worker)
    checkpoints = []
    receipt = supervisor.supervise(cpm, config, "test-hard-stop", checkpoints.append)
    assert receipt.result.termination_reason == "time_limit"
    assert receipt.result.diagnostics["hard_deadline_stop"]
    assert receipt.result.diagnostics["worker_exitcode"] < 0
    assert receipt.usage.objective_evaluations == 1
    assert receipt.usage.wall_time_ns < 2_000_000_000
    assert len(checkpoints) == 1 and checkpoints[0].candidates[0].available_at.elapsed_ns <= config.wall_limit_ns


def test_seeded_dispatch_keeps_replicate_blocks_and_trial_seeds_independent():
    data = json.loads((EXAMPLES / "bbob_repeated.json").read_bytes())
    planner = Planner(local_catalog())
    first = dispatch_order(planner.compile(decode_model(Campaign, canonical_json(data))))
    data["methods"].reverse()
    repeat = dispatch_order(planner.compile(decode_model(Campaign, canonical_json(data))))
    assert [trial.experiment_id for trial in first] == [trial.experiment_id for trial in repeat]
    assert len({trial.seed.named_streams["algorithm"] for trial in first}) == len(first) == 36
    for i in range(0, len(first), 2):
        assert first[i].instance_ref == first[i + 1].instance_ref
        assert first[i].replicate_index == first[i + 1].replicate_index


def test_supervised_campaign_reports_recovery_and_sqlite_integrity(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    data = json.loads((EXAMPLES / "strip_repeated.json").read_bytes())
    data["methods"] = data["methods"][:1]
    data["instance_refs"] = data["instance_refs"][:1]
    data["replicates"] = 2
    path = tmp_path / "campaign.json"
    path.write_bytes(canonical_json(data))
    db = tmp_path / "study.sqlite3"
    planned = json.loads(invoke("plan", path, "--database", db).stdout)
    # Simulate a stopped supervisor with an already allocated attempt by using the repository.
    from algorithm_benchmark.cli import _environment
    from algorithm_benchmark.storage.database import Database
    from algorithm_benchmark.storage.repository import Repository
    database = Database(db)
    database.open_existing()
    repository = Repository(database)
    trial_id = planned["experiments"][0]["experiment_id"]
    prior = repository.create_attempt(trial_id, "local-owner-previous", _environment())
    repository.start_attempt(prior.run_id, prior.owner_id)
    database.close()

    snapshots = json.loads(invoke("run", path, "--database", db).stdout)["snapshots"]
    recovered = next(s for s in snapshots if s["configuration"]["experiment_id"] == trial_id)
    first, retry = recovered["attempts"]
    assert first["attempt"]["termination_reason"] == "worker_lost"
    assert retry["attempt"]["retry_of"] == prior.run_id
    assert retry["attempt"]["audit_state"] == "complete"
    assert any(event["event_type"] == "checkpoint" for event in retry["events"])
    destination = tmp_path / "report"
    receipt = json.loads(invoke("report", "phase4-strip-comparison@1", "--database", db, "--output", destination).stdout)
    assert receipt["trial_count"] == 2
    document = json.loads((destination / "analysis.json").read_bytes())
    assert document["analysis"]["methods"][0]["unknown"] == 1
    assert (destination / "index.html").is_file() and (destination / "runtime_boxplot.svg").is_file()
    with sqlite3.connect(db) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("SELECT kind FROM research_output").fetchall() == [("comparison",)]


def test_ioh_export_round_trips_with_official_companion_reader(tmp_path, monkeypatch):
    pytest.importorskip("ioh")
    pytest.importorskip("iohinspector")
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    data = json.loads((EXAMPLES / "bbob_repeated.json").read_bytes())
    data["methods"] = data["methods"][:1]
    data["instance_refs"] = [{"id": "bbob-f1-d2-i1", "version": "1"}]
    data["replicates"] = 2
    path = tmp_path / "campaign.json"
    path.write_bytes(canonical_json(data))
    db = tmp_path / "study.sqlite3"
    result = json.loads(invoke("run", path, "--database", db).stdout)
    assert all(s["attempts"][0]["attempt"]["budget_used"]["objective_evaluations"] == 61 for s in result["snapshots"])
    replay = json.loads(invoke("run", path, "--database", tmp_path / "replay.sqlite3").stdout)
    for original, reproduced in zip(result["snapshots"], replay["snapshots"], strict=True):
        assert original["configuration"] == reproduced["configuration"]
        assert original["artifact_manifest"] == reproduced["artifact_manifest"]
    output = tmp_path / "ioh"
    result = json.loads(invoke("ioh-export", "phase4-bbob-comparison@1", "--database", db, "--output", output).stdout)
    assert result["runs"] == 2
    verified = json.loads(invoke("ioh-check", output, "--target", 100000).stdout)
    assert verified["runs"] == verified["covered_terminals"] == 2
    assert verified["first_hits"] == [1, 1]
