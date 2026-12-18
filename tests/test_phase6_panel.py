import json
import sqlite3
import subprocess
import sys
from itertools import product
from pathlib import Path
from time import monotonic_ns

import pytest
from pydantic import ValidationError

from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.models.common import Budget, Ref
from algorithm_benchmark.models.experiment import MethodSelection
from algorithm_benchmark.models.method import MethodRef
from algorithm_benchmark.models.problem import CPM
from algorithm_benchmark.models.solution import CSM
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.ports import RunContext
from algorithm_benchmark.serialization import canonical_json, decode_model
from algorithm_benchmark.tracks.panel.algorithms import CP_SAT, GREEDY, HYBRID
from algorithm_benchmark.tracks.panel.formulation import PDMAdapter, PanelEvaluator, adjacency, route_net, to_cpm
from algorithm_benchmark.tracks.panel.pdm import (
    Assignment, ChannelLink, ChannelNode, Component, Endpoint, Keepout, Net, PanelDecision, PanelInput,
    PanelLayout, PhysicalDesign, Provenance, Rail, Rect, RoutingGraph, RuleProfile, Slot, Terminal,
)
from algorithm_benchmark.tracks.panel.study import generate_panel, panel_campaign, synthetic_rules


@pytest.fixture
def data():
    rules = synthetic_rules()
    pdm = PhysicalDesign(
        schema_version="panel-pdm/1.0", id="two-devices", revision="1", width=12, height=5,
        unit="mm", frame="bottom_left_xy", rule_profile_ref=rules.ref,
        provenance=Provenance(
            kind="synthetic", source_id="analytical-test", revision="1", tier="small",
            scenario="two-anchor", generator_seed=0, redistribution="approved", evidence="Closed-form placement and route anchor.",
        ),
        rails=(Rail(id="r", x_start=0, x_end=12, y=1),),
        slots=tuple(Slot(id=f"s{x}", x=x, y=1, rail_id="r", outlet_id=f"n{x}") for x in (0, 4, 8)),
        zones=(Rect(id="left", x=0, y=1, width=3, height=2), Rect(id="right", x=7, y=1, width=5, height=4)),
        keepouts=(), components=(
            Component(id="device-a", width=2, height=2, orientation_deg=0, mounting="din", allowed_rails=("r",),
                      required_zones=("left",), functional_group="control", terminals=(Terminal(id="t1", x=1, y=1),)),
            Component(id="device-b", width=2, height=2, orientation_deg=0, mounting="din", allowed_rails=("r",),
                      preferred_zones=("right",), functional_group="control", terminals=(Terminal(id="t2", x=1, y=1),)),
        ),
        nets=(Net(id="wire-1", endpoints=(Endpoint(component_id="device-a", terminal_id="t1"),
                                         Endpoint(component_id="device-b", terminal_id="t2"))),),
        routing=RoutingGraph(
            nodes=tuple(ChannelNode(id=f"n{x}", x=x, y=0) for x in (0, 4, 8)),
            links=(ChannelLink(id="first", start_id="n0", end_id="n4"), ChannelLink(id="second", start_id="n4", end_id="n8")),
        ),
    )
    return PanelInput(pdm=pdm, rules=rules)


def assignment(first="s0", second="s4"):
    return PanelDecision(placements=(Assignment(component_id="device-a", slot_id=first),
                                     Assignment(component_id="device-b", slot_id=second)))


def audit(cpm, decision):
    profile = local_catalog().evaluation_profiles.get(Ref(id="panel-audit", version="1"))
    return PanelEvaluator().validate_and_score(cpm, decision, profile)


def test_pdm_cpm_and_physical_layout_roundtrip(data):
    cpm = PDMAdapter.to_cpm(data)
    assert decode_model(CPM, canonical_json(cpm)) == cpm
    assert cpm.instance.rule_profile_ref == data.rules.ref
    assert cpm.instance.provenance["pdm_ref"] == {"id": "two-devices", "version": "1"}
    layout = PDMAdapter().export_layout(cpm, assignment())
    assert decode_model(PanelLayout, canonical_json(layout)) == layout
    assert [p.component_id for p in layout.placements] == ["device-a", "device-b"]
    assert layout.placements[0].zone_ids == ("left",)
    assert layout.placements[1].rail_id == "r"
    assert (layout.placements[1].terminals[0].id, layout.placements[1].terminals[0].x) == ("t2", 5)
    assert layout.nets == data.pdm.nets
    assert PDMAdapter().to_decision(cpm, layout) == assignment()
    for tampered in (layout.model_copy(update={"pdm_sha256": "0" * 64}), layout.model_copy(update={
        "placements": (layout.placements[0].model_copy(update={"x": 10}), layout.placements[1]),
    })):
        with pytest.raises(BenchmarkError, match="disagrees"):
            PDMAdapter().to_decision(cpm, tampered)
    with pytest.raises(BenchmarkError, match="feasible"):
        PDMAdapter().export_layout(cpm, assignment(second="s0"))


@pytest.mark.parametrize("field, value", [("schema_version", "panel-pdm/2.0"), ("unit", "inch"), ("frame", "top_left_xy")])
def test_pdm_rejects_incompatible_version_unit_and_frame(data, field, value):
    with pytest.raises(ValidationError):
        decode_model(PhysicalDesign, canonical_json({**data.pdm.model_dump(mode="json"), field: value}))


def test_invalid_or_incomplete_engineering_input(data):
    original = data.pdm.model_dump(mode="json")
    edits = (
        lambda p: p.pop("rails"),
        lambda p: p["components"][0].pop("orientation_deg"),
        lambda p: p["components"][0].update(orientation_deg=90),
        lambda p: p["components"][0].update(allowed_rails=[]),
        lambda p: p["components"][0].update(required_zones=["unknown"]),
        lambda p: p["components"][1].update(id="device-a"),
        lambda p: p["nets"][0]["endpoints"][1].update(terminal_id="missing"),
        lambda p: p["slots"][0].update(y=2),
        lambda p: p["slots"][0].update(outlet_id="absent"),
        lambda p: p["routing"]["links"][0].update(end_id="lost"),
    )
    for edit in edits:
        changed = json.loads(json.dumps(original))
        edit(changed)
        with pytest.raises(ValidationError):
            decode_model(PhysicalDesign, canonical_json(changed))
    missing_evidence = data.rules.model_dump(mode="json")
    del missing_evidence["component_clearance"]["source"]
    with pytest.raises(ValidationError):
        decode_model(RuleProfile, canonical_json(missing_evidence))
    with pytest.raises(ValidationError, match="different rule profile"):
        PanelInput(pdm=data.pdm, rules=data.rules.model_copy(update={"version": "2"}))
    project = data.rules.model_dump(mode="json")
    project["classification"] = "reviewed_project"
    with pytest.raises(ValidationError, match="matching"):
        decode_model(RuleProfile, canonical_json(project))
    for rule in ("component_clearance", "keepout_clearance"):
        project[rule]["source"]["kind"] = "reviewed_project"
    with pytest.raises(ValidationError, match="named reviewer"):
        decode_model(RuleProfile, canonical_json(project))
    for rule in ("component_clearance", "keepout_clearance"):
        project[rule]["source"]["reviewed_by"] = "Example source owner"
    profile = decode_model(RuleProfile, canonical_json(project))
    with pytest.raises(ValidationError, match="corresponding"):
        PanelInput(pdm=data.pdm, rules=profile)
    provenance = Provenance(kind="project", source_id="private", revision="1", evidence="Test-only restricted input",
                            redistribution="restricted")
    with pytest.raises(BenchmarkError, match="redistribution approval"):
        panel_campaign(
            (data.pdm.model_copy(update={"provenance": provenance}),), profile, id="private",
            version="1", seeds="1", replicates=1, wall_ms=2300, pareto=False,
        )


def test_independent_metrics_check_hard_and_soft_rules(data):
    cpm = to_cpm(data, pareto=True)
    result = audit(cpm, assignment())
    assert result.feasibility == "feasible"
    assert [obj.value for obj in result.objectives] == [4, 1]
    assert result.measurements["din_rail_occupied_by_id_mm"] == {"r": 4}
    assert result.measurements["din_rail_utilization"] == pytest.approx(1 / 3)
    assert result.measurements["functional_group_mean_distance_mm"] == 4
    assert result.measurements["channel_length_mm"] == 4
    assert result.measurements["routing_turns"] == 0
    assert result.measurements["routes"]["wire-1"]["links"] == ["first"]
    violations = audit(cpm, assignment(first="s4"))
    assert violations.feasibility == "infeasible" and not violations.objectives
    assert {item.key: item.violation for item in violations.constraint_results if item.outcome == "violated"} == {
        "required_zone": 1, "component_clearance": 1, "preferred_zone": 1,
    }
    incomplete = PanelDecision(placements=(assignment().placements[0], assignment().placements[0]))
    assert audit(cpm, incomplete).constraint_results[0].violation == 2
    assert audit(cpm, assignment(second="missing")).constraint_results[2].violation == 1


def test_keepout_and_mounting_are_audited_separately(data):
    modified = data.pdm.model_copy(update={
        "keepouts": (Keepout(id="hard", x=4, y=1, width=1, height=2, blocks_routing=False),),
        "slots": (*data.pdm.slots, Slot(id="plate", x=9, y=4, outlet_id="n8")),
    })
    cpm = to_cpm(PanelInput(pdm=modified, rules=data.rules))
    hard = {result.key: result.violation for result in audit(cpm, assignment()).constraint_results}
    assert hard["keepout"] == 1
    hard = {result.key: result.violation for result in audit(cpm, assignment(second="plate")).constraint_results}
    assert hard["enclosure"] == 1 and hard["mounting"] == 1


def test_channel_routing_tie_break_and_disconnect(data):
    pdm = data.pdm.model_copy(update={"routing": data.pdm.routing.model_copy(update={"links": ()})})
    result = audit(to_cpm(PanelInput(pdm=pdm, rules=data.rules)), assignment())
    assert result.feasibility == "feasible"
    assert result.measurements["unrouted_nets"] == 1
    assert result.measurements["channel_length_mm"] is None
    nodes = tuple(ChannelNode(id=f"n{i}", x=x, y=y) for i, (x, y) in enumerate(((0, 0), (1, 0), (1, 2), (3, 2), (3, 0))))
    graph = RoutingGraph(nodes=nodes, links=tuple(
        ChannelLink(id=f"l{a}{b}", start_id=f"n{a}", end_id=f"n{b}") for a, b in ((0, 1), (1, 2), (2, 3), (1, 4), (4, 3))
    ))
    assert route_net(adjacency(graph), "n0", "n3") == (5, 1, ("l01", "l14", "l43"))
    blocked = Keepout(id="no-wire", x=1, y=0, width=2, height=3, blocks_routing=True)
    nodes = (ChannelNode(id="n0", x=0, y=1), ChannelNode(id="n4", x=4, y=1), ChannelNode(id="n8", x=8, y=1))
    with pytest.raises(ValidationError, match="crosses"):
        PhysicalDesign.model_validate(data.pdm.model_copy(update={
            "keepouts": (blocked,), "routing": data.pdm.routing.model_copy(update={"nodes": nodes}),
        }))


@pytest.mark.parametrize("method", [GREEDY, CP_SAT])
def test_registered_adapters_match_exact_scalar_anchor_and_repeat(data, method):
    if method == CP_SAT:
        pytest.importorskip("ortools")
    cpm = to_cpm(data)
    catalog = local_catalog()
    algorithm, params = catalog.resolve_algorithm(MethodSelection(method=MethodRef(kind="algorithm", id=method, version="1")))
    limit = Budget(axis="wall_time_ns", limit=2_000_000_000)
    track = catalog.tracks.get(Ref(id="panel-wall", version="1"))
    assert catalog.check(cpm, track, algorithm, limit).eligible
    assert not catalog.check(cpm, track, algorithm, Budget(axis="iterations", limit=2)).eligible
    adapter = catalog.adapters.get(algorithm.adapter_ref).adapter
    all_audits = (audit(cpm, assignment(a.id, b.id)) for a, b in product(data.pdm.slots, repeat=2))
    exact = min(result.objectives[0].value for result in all_audits if result.feasibility == "feasible")
    for _ in range(2):
        context = RunContext("panel-test-run", limit, "419", lambda: 0)
        outcome = adapter.normalize(adapter.execute(adapter.prepare(cpm, params, context), context), cpm, context)
        assert outcome.termination_reason == "completed"
        selected = decode_model(PanelDecision, canonical_json(outcome.batch.candidates[0].decisions.value))
        assert selected == assignment()
        assert audit(cpm, selected).objectives[0].value == exact == 4
    expired = RunContext("expired", limit, "419", lambda: limit.limit + 1)
    outcome = adapter.normalize(adapter.execute(adapter.prepare(cpm, params, expired), expired), cpm, expired)
    assert outcome.termination_reason == "time_limit"
    assert not outcome.batch


def test_pareto_anchors_remain_two_separate_objectives(data):
    pytest.importorskip("ortools")
    cpm = to_cpm(data, pareto=True)
    catalog = local_catalog()
    algorithm, params = catalog.resolve_algorithm(MethodSelection(method=MethodRef(kind="algorithm", id=CP_SAT, version="1")))
    adapter = catalog.adapters.get(algorithm.adapter_ref).adapter
    context = RunContext("panel-pareto-run", Budget(axis="wall_time_ns", limit=2_000_000_000), "419", lambda: 0)
    outcome = adapter.normalize(adapter.execute(adapter.prepare(cpm, params, context), context), cpm, context)
    assert outcome.batch.sets[0].role == "pareto_front"
    vectors = []
    for candidate in outcome.batch.candidates:
        result = audit(cpm, decode_model(PanelDecision, canonical_json(candidate.decisions.value)))
        vectors.append(tuple(item.value for item in result.objectives))
    assert sorted(vectors) == [(4, 1), (8, 0)]


def test_final_pareto_checkpoint_follows_all_solver_passes(data):
    pytest.importorskip("ortools")
    parts = tuple(part.model_copy(update={"preferred_zones": ()}) for part in data.pdm.components)
    cpm = to_cpm(PanelInput(pdm=data.pdm.model_copy(update={"components": parts}), rules=data.rules), pareto=True)
    catalog = local_catalog()
    algorithm, params = catalog.resolve_algorithm(MethodSelection(method=MethodRef(kind="algorithm", id=CP_SAT, version="1")))
    adapter = catalog.adapters.get(algorithm.adapter_ref).adapter
    checkpoints = []
    start = monotonic_ns()
    context = RunContext("panel-checkpoint", Budget(axis="wall_time_ns", limit=2_000_000_000), "419",
                         lambda: monotonic_ns() - start, publish=checkpoints.append)
    outcome = adapter.normalize(adapter.execute(adapter.prepare(cpm, params, context), context), cpm, context)
    assert len(outcome.batch.candidates) == 1
    assert any("-panel-1-" in batch.candidates[0].solution_id for batch in checkpoints)
    assert outcome.batch.sets[0].checkpoint.elapsed_ns >= checkpoints[-1].sets[0].checkpoint.elapsed_ns
    assert outcome.batch.candidates[0].available_at.elapsed_ns < checkpoints[-1].sets[0].checkpoint.elapsed_ns


def test_synthetic_variation_reproducibility_and_incompatible_methods():
    cases = tuple(generate_panel(tier, scenario, 6182) for tier in ("small", "medium", "large")
                  for scenario in ("open", "congested"))
    assert [len(pdm.components) for pdm in cases] == [6, 6, 12, 12, 20, 20]
    assert all(pdm == generate_panel(pdm.provenance.tier, pdm.provenance.scenario, 6182) for pdm in cases)
    assert generate_panel("small", "open", 6183).components != cases[0].components
    assert all(len(a.keepouts) < len(b.keepouts) and len(a.nets) < len(b.nets) for a, b in zip(cases[::2], cases[1::2]))
    campaign = panel_campaign(cases, synthetic_rules(), id="panel-test", version="1",
                              seeds="6182", replicates=2, wall_ms=2400, pareto=False)
    plan = Planner(local_catalog()).compile(campaign)
    assert len(plan.experiments) == 36
    assert len({trial.seed.named_streams["algorithm"] for trial in plan.experiments}) == 36
    assert all(trial.budget.limit == 2_400_000_000 for trial in plan.experiments)
    assert Planner(local_catalog()).compile(campaign) == plan
    incompatible = MethodSelection(method=MethodRef(id="bottom-left", kind="algorithm", version="1"))
    with pytest.raises(BenchmarkError, match="does not support"):
        Planner(local_catalog()).compile(campaign.model_copy(update={"methods": (incompatible,), "ablations": ()}))
    with pytest.raises(BenchmarkError, match="Invalid parameters"):
        Planner(local_catalog()).compile(campaign.model_copy(update={
            "methods": (MethodSelection(method=MethodRef(id=GREEDY, kind="algorithm", version="1"), parameters={"order": "random"}),),
            "ablations": (),
        }))
    planner = Planner(local_catalog())
    planner.compile(campaign)
    changed = campaign.local_instances[0].model_copy(update={"unit": "tampered"})
    with pytest.raises(BenchmarkError, match="redefines immutable"):
        planner.compile(campaign.model_copy(update={"local_instances": (changed, *campaign.local_instances[1:])}))


def _cli(*args):
    process = subprocess.run([sys.executable, "-m", "algorithm_benchmark.cli", *map(str, args)],
                             capture_output=True, timeout=60)
    assert process.returncode == 0, process.stderr.decode() or process.stdout.decode()[:1000]
    return json.loads(process.stdout)


def test_panel_cli_import_run_handoff_persistence_export_and_report(tmp_path: Path, data):
    pytest.importorskip("ortools")
    pytest.importorskip("matplotlib")
    pdm, rules, campaign = (tmp_path / name for name in ("pdm.json", "rules.json", "campaign.json"))
    pdm.write_bytes(canonical_json(data.pdm))
    rules.write_bytes(canonical_json(data.rules))
    imported = _cli("panel-import", pdm, "--rules", rules)
    assert imported["instance"]["id"] == data.pdm.id
    campaign.write_bytes(canonical_json(_cli(
        "panel-campaign", pdm, "--rules", rules, "--id", "panel-workflow", "--replicates", 1, "--wall-ms", 2700,
    )))
    assert _cli("validate", campaign)["experiments"] == 3
    db = tmp_path / "panel.sqlite"
    planned = _cli("plan", campaign, "--database", db)
    snapshots = _cli("run", campaign, "--database", db)["snapshots"]
    assert {trial["experiment_id"] for trial in planned["experiments"]} == {s["configuration"]["experiment_id"] for s in snapshots}
    hybrid = next(s for s in snapshots if s["configuration"]["method"]["id"] == HYBRID)
    trial = hybrid["attempts"][0]
    assert trial["attempt"]["audit_state"] == "complete"
    assert len(trial["stages"]) == 2
    assert {stage["stage_id"] for stage in trial["stages"]} == {"construct", "refine"}
    refined = next(stage for stage in trial["stages"] if stage["stage_id"] == "refine")
    assert refined["input_solution_ids"] and refined["diagnostics"]["hinted_components"] == 2
    for snapshot in snapshots:
        csm = decode_model(CSM, canonical_json(snapshot["attempts"][0]["csm"]))
        assert any(item.result.measurements.get("wire_proxy_mm") == 4 for item in csm.audits)
    experiment = hybrid["configuration"]["experiment_id"]
    layout = decode_model(PanelLayout, canonical_json(_cli("panel-layout", experiment, "--database", db)))
    assert layout.source.experiment_id == experiment
    assert layout.source.run_id == trial["attempt"]["run_id"]
    assert PDMAdapter().to_decision(to_cpm(data), layout) == assignment()
    output = tmp_path / "report"
    report = _cli("report", "panel-workflow@1", "--database", db, "--output", output)
    assert {"panel_metrics.csv", "panel_provenance.csv", "ablations.csv", "stages.csv", "index.html"} <= set(report["files"])
    summary = json.loads((output / "analysis.json").read_text())["analysis"]
    assert len(summary["comparisons"]["pairs"]) == 3
    assert all(row["feasible"] == 1 for row in summary["methods"])
    assert all(row["wire_proxy_mm"] == 4 for row in summary["panel_metrics"])
    with sqlite3.connect(db) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
