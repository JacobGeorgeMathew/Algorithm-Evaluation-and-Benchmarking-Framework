import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from pydantic import ValidationError

from algorithm_benchmark.ablation import generate_ablation, ref, strip_pipelines
from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.cli import _environment
from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.execution import run_local
from algorithm_benchmark.models.common import Budget
from algorithm_benchmark.models.experiment import Campaign, MethodSelection
from algorithm_benchmark.models.method import AlgorithmCapabilities, AlgorithmVersion, MethodRef, PipelineVersion
from algorithm_benchmark.models.pipeline import StageExecution
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.registry import AdapterBinding
from algorithm_benchmark.serialization import canonical_json
from algorithm_benchmark.storage.artifacts import ArtifactStore
from algorithm_benchmark.storage.database import Database
from algorithm_benchmark.storage.repository import Repository
from algorithm_benchmark.tracks.refinement import GeneticParameters
from algorithm_benchmark.tracks.strip import FORMULATION

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "hybrid_campaign.json"


def template():
    original = Campaign.model_validate_json(EXAMPLE.read_bytes())
    return original.model_copy(update={"instance_refs": (ref("strip-order-sensitive"),), "replicates": 1})


def call_cli(*args, check=True):
    return subprocess.run(
        [sys.executable, "-m", "algorithm_benchmark.cli", *map(str, args)],
        capture_output=True, check=check, timeout=60,
    )


def method(id):
    return MethodSelection(method=MethodRef(id=id, version="1", kind="pipeline"))


def custom(template_campaign, pipeline, **updates):
    return Campaign.model_validate({
        **template_campaign.model_dump(), "methods": (method(pipeline.id),),
        "pipelines": (pipeline,), **updates,
    })


def test_ablation_generation_is_frozen_and_equal_budget():
    catalog = local_catalog()
    original = Campaign.model_validate_json(EXAMPLE.read_bytes())
    campaign = generate_ablation(original, "all")
    plan = Planner(catalog).compile(campaign)
    assert len(plan.experiments) == 40
    assert len(campaign.ablations) == 7
    assert all(config.budget == original.budgets[0] for config in plan.experiments)
    for spec in campaign.ablations:
        arms = [
            {(config.instance_ref, config.replicate_index) for config in plan.experiments if config.method == arm}
            for arm in (spec.baseline, spec.variant)
        ]
        assert arms[0] == arms[1] and len(arms[0]) == 4
    planned = next(config for config in plan.experiments if config.method.id == "strip-ga-memetic")
    assert planned.parameters["stages"]["evolve"]["population"] == 12
    assert planned.pipeline.scheduler == "memetic"
    changed = campaign.model_copy(update={"methods": tuple(reversed(campaign.methods))})
    assert [item.experiment_id for item in Planner(catalog).compile(changed).experiments] == [
        item.experiment_id for item in plan.experiments
    ]


def test_pipeline_checks_cycles_unbound_ports_overallocation_and_stage_capability():
    valid = strip_pipelines()[0]
    with pytest.raises(ValidationError, match="topological"):
        PipelineVersion.model_validate({**valid.model_dump(), "stages": tuple(reversed(valid.stages))})
    malformed = valid.model_copy(update={"id": "malformed", "edges": ()})
    with pytest.raises(BenchmarkError, match="unbound input"):
        Planner(local_catalog()).compile(custom(template(), malformed))
    oversized = valid.model_copy(update={"id": "oversized"})
    with pytest.raises(BenchmarkError, match="allocations exceed"):
        Planner(local_catalog()).compile(custom(
            template(), oversized, budgets=(Budget(axis="wall_time_ns", limit=400_000_000),),
        ))
    unrelated = valid.model_copy(update={"id": "wrong-track", "stages": (
        valid.stages[0].model_copy(update={"algorithm_ref": ref("random-search")}), valid.stages[1],
    )})
    with pytest.raises(BenchmarkError, match="Incompatible pipeline stage"):
        Planner(local_catalog()).compile(custom(template(), unrelated))
    wrong_edge = valid.edges[0].model_copy(update={"transform_ref": ref("strip-placement-hint")})
    incompatible = valid.model_copy(update={"id": "wrong-transform", "edges": (wrong_edge,)})
    with pytest.raises(BenchmarkError, match="incompatible port types"):
        Planner(local_catalog()).compile(custom(template(), incompatible))
    selection = method(valid.id).model_copy(update={"parameters": {"stages": {"unknown": {}}}})
    with pytest.raises(BenchmarkError, match="unknown stage"):
        Planner(local_catalog()).compile(template().model_copy(update={"methods": (selection,)}))


def test_failure_preserves_audited_fallback_and_charges_the_failed_stage(tmp_path):
    class Broken:
        def prepare(self, cpm, params, context):
            assert context.inputs["placement_seed"].placements
            raise RuntimeError("deliberate stage failure")

    store = ArtifactStore(tmp_path / "artifacts")
    catalog = local_catalog(store)
    catalog.parameter_schemas.register(ref("test-failure"), GeneticParameters)
    catalog.adapters.register(ref("test-failure"), AdapterBinding(Broken()))
    catalog.algorithms.register(AlgorithmVersion(
        id="test-failure", version="1", family="test", adapter_ref=ref("test-failure"), parameter_schema_ref=ref("test-failure"),
        implementation={"variant": "test"}, capabilities=AlgorithmCapabilities(
            formulation_refs=(FORMULATION,), accepted_input=("canonical_instance", "placement_seed"),
            required_input=("canonical_instance", "placement_seed"), outputs=("final",), objective_modes=("single",),
            constraint_modes=("strip",), budget_axes=("wall_time_ns",), determinism="deterministic",
        ),
    ))
    source = strip_pipelines()[0]
    broken = source.model_copy(update={"id": "pipeline-error", "stages": (
        source.stages[0], source.stages[1].model_copy(update={"algorithm_ref": ref("test-failure")}),
    )})
    planner = Planner(catalog)
    plan = planner.compile(custom(template(), broken))
    database = Database(tmp_path / "study.sqlite3")
    try:
        database.migrate()
        repository = Repository(database, store)
        planner.persist(plan, repository)
        config = plan.experiments[0]
        run_local(repository, catalog, store, config.experiment_id, _environment())
        attempt, = repository.snapshot(config.experiment_id)["attempts"]
        assert attempt["attempt"]["termination_reason"] == "error"
        assert attempt["attempt"]["audit_state"] == "complete"
        construct, failure = attempt["stages"]
        assert construct["status"] == "completed"
        assert failure["status"] == "error" and failure["details"] == "deliberate stage failure"
        assert failure["exclusive_ns"] > 0 and attempt["exchanges"][0]["source_solution_id"] == construct["output_solution_id"]
        final = next(s for s in attempt["csm"]["candidates"] if s["solution_id"].endswith("pipeline-final"))
        parent_id, = final["parent_solution_ids"]
        parent = next(s for s in attempt["csm"]["candidates"] if s["solution_id"] == parent_id)
        assert parent["stage_execution_id"] == construct["execution_id"]
        assert parent["decisions"] == final["decisions"]
        assert any(audit["solution_id"] == final["solution_id"] and audit["result"]["feasibility"] == "feasible"
                   for audit in attempt["csm"]["audits"])
        database.check_integrity()
    finally:
        database.close()


def test_abandoned_stage_is_closed_and_replay_preserves_seeds(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    catalog = local_catalog(store)
    campaign = template().model_copy(update={"methods": (method("strip-bl-sa"),)})
    planner = Planner(catalog)
    plan = planner.compile(campaign)
    config, = plan.experiments
    database = Database(tmp_path / "study.sqlite3")
    try:
        database.migrate()
        repo = Repository(database, store)
        planner.persist(plan, repo)
        owner = "local-owner-lost"
        first = repo.create_attempt(config.experiment_id, owner, _environment())
        repo.start_attempt(first.run_id, owner)
        repo.record_stage_event(first.run_id, owner, StageExecution(
            run_id=first.run_id, execution_id=f"{first.run_id}-stage-1", ordinal=1, stage_id="construct",
            algorithm_ref=ref("bottom-left"), status="running", seed="1", parameters={},
            lease_ns=120_000_000, started_ns=1,
        ))
        second = run_local(repo, catalog, store, config.experiment_id, _environment())
        snapshot = repo.snapshot(config.experiment_id)
        prior, replay = snapshot["attempts"]
        assert prior["attempt"]["termination_reason"] == "worker_lost"
        assert prior["stages"][0]["status"] == "cancelled" and prior["stages"][0]["ended_ns"] is None
        assert replay["attempt"]["retry_of"] == first.run_id and replay["attempt"]["run_id"] == second
        assert replay["attempt"]["audit_state"] == "complete"
        assert snapshot["configuration"]["seed"] == config.seed.model_dump(mode="json")
        assert run_local(repo, catalog, store, config.experiment_id, _environment()) == second
        database.check_integrity()
    finally:
        database.close()


def test_all_schedulers_and_matched_prefix_report(tmp_path, monkeypatch):
    pytest.importorskip("ortools")
    pytest.importorskip("matplotlib")
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    campaign = generate_ablation(template(), "all")
    path = tmp_path / "campaign.json"
    path.write_bytes(canonical_json(campaign))
    database = tmp_path / "study.sqlite3"
    run = json.loads(call_cli("run", path, "--database", database).stdout)
    attempts = {snapshot["configuration"]["method"]["id"]: snapshot["attempts"][0] for snapshot in run["snapshots"]}
    assert len(attempts) == 10
    for name, scheduler in (("strip-bl-sa", "sequential"), ("strip-ga-memetic", "memetic"),
                            ("strip-ga-cp", "solver_assisted"), ("strip-cooperative-sa", "cooperative")):
        record = attempts[name]
        assert record["attempt"]["diagnostics"]["pipeline_scheduler"] == scheduler
        assert record["attempt"]["audit_state"] == "complete"
        stages = record["stages"]
        assert record["exchanges"]
        assert sum(s["exclusive_ns"] for s in stages) <= record["attempt"]["budget_used"]["wall_time_ns"]
        assert all(s["ended_ns"] <= record["attempt"]["budget_used"]["wall_time_ns"] for s in stages)
        final_set = next(group for group in record["csm"]["sets"] if group["role"] == "final")
        assert any(audit["solution_id"] in final_set["solution_ids"] and audit["result"]["feasibility"] == "feasible"
                   for audit in record["csm"]["audits"])
    assert len([s for s in attempts["strip-ga-memetic"]["stages"] if s["parent_id"]]) == 3
    assert attempts["strip-ga-cp"]["stages"][-1]["diagnostics"]["hinted_items"] > 0
    assert [s["stage_id"] for s in attempts["strip-cooperative-sa"]["stages"]] == ["explore", "polish", "explore", "polish"]
    report = tmp_path / "report"
    call_cli("report", "phase5-strip-ablation@1", "--database", database, "--output", report)
    analysis = json.loads((report / "analysis.json").read_text())["analysis"]
    contrast = next(row for row in analysis["ablations"] if row["design"] == "matched_prefix")
    assert contrast["matched_prefixes"] == 1 and contrast["different_prefixes"] == 0
    assert (report / "stages.csv").is_file() and (report / "stage_runtime.svg").is_file()
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_partial_hint_leaves_the_exact_solver_model_unrestricted():
    pytest.importorskip("ortools")
    from algorithm_benchmark.ports import RunContext
    from algorithm_benchmark.tracks.spatial import CPSATAdapter, CPSATParameters
    from algorithm_benchmark.tracks.strip import Placement, StripDecision
    catalog = local_catalog()
    cpm = catalog.resolve(ref("strip-order-sensitive"))
    evaluator = catalog.evaluators.get(cpm.problem_definition.evaluator_ref)
    profile = catalog.evaluation_profiles.get(ref("strip-audit"))
    witness = StripDecision.model_validate_json(canonical_json(cpm.instance.references[0].proof.value["witness"]))
    assert evaluator.validate_and_score(cpm, witness, profile).objectives[0].value == 5
    hint = StripDecision(placements=(Placement(id="0", x=0, y=0), Placement(id="1", x=0, y=0)))
    assert evaluator.validate_and_score(cpm, hint, profile).feasibility == "infeasible"
    context = RunContext("hint-probe", Budget(axis="wall_time_ns", limit=1_000_000_000), "4", lambda: 0,
                         inputs={"placement_hint": hint})
    adapter = CPSATAdapter()
    result = adapter.execute(adapter.prepare(cpm, CPSATParameters(), context), context)
    assert result.diagnostics["hinted_items"] == 2 and result.diagnostics["native_status"] == "OPTIMAL"
    audit = evaluator.validate_and_score(cpm, result.decision, profile)
    assert audit.feasibility == "feasible" and audit.objectives[0].value == 5


def test_deadline_finalization_closes_active_stage_without_inventing_exclusive_usage(tmp_path):
    from algorithm_benchmark.models.experiment import BudgetUsed

    artifacts = ArtifactStore(tmp_path / "artifacts")
    catalog = local_catalog(artifacts)
    trial = template().model_copy(update={"methods": (method("strip-bl-sa"),)})
    planner = Planner(catalog)
    plan = planner.compile(trial)
    config, = plan.experiments
    database = Database(tmp_path / "hard-stop.sqlite3")
    try:
        database.migrate()
        repository = Repository(database, artifacts)
        planner.persist(plan, repository)
        run = repository.create_attempt(config.experiment_id, "local-owner-timeout", _environment())
        repository.start_attempt(run.run_id, run.owner_id)
        repository.record_stage_event(run.run_id, run.owner_id, StageExecution(
            run_id=run.run_id, execution_id=f"{run.run_id}-stage-1", ordinal=1,
            stage_id="construct", algorithm_ref=ref("bottom-left"), status="running", started_ns=5,
            lease_ns=120_000_000, seed="6", parameters={},
        ))
        repository.finish_attempt(run.run_id, run.owner_id, "time_limit", BudgetUsed(wall_time_ns=config.budget.limit))
        snapshot = repository.snapshot(config.experiment_id)["attempts"][0]
        stage, = snapshot["stages"]
        assert stage["status"] == "time_limit" and stage["ended_ns"] == config.budget.limit
        assert stage["exclusive_ns"] is None
        assert [event["event_type"] for event in snapshot["events"]] == ["started", "stage_started", "stage_finished", "finished"]
        database.check_integrity()
    finally:
        database.close()
