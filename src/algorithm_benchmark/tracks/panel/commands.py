"""CLI entry points for portable PanelFlow boundary artifacts."""

from ...errors import BenchmarkError
from ...metrics import measure_trial
from ...models.problem import CPM
from ...serialization import canonical_json, decode_model, read_model
from ...storage.artifacts import ArtifactStore
from ...storage.database import Database
from ...storage.repository import Repository
from .formulation import PDMAdapter
from .pdm import LayoutSource, PanelDecision, PanelInput, PhysicalDesign, RuleProfile
from .study import generate_panel, panel_campaign, synthetic_rules


def panel_command(args) -> dict:
    if args.command == "panel-generate":
        cases = [generate_panel(tier, scenario, args.seed) for tier in ("small", "medium", "large")
                 for scenario in ("open", "congested")]
        args.output.mkdir(parents=True, exist_ok=True)
        entries = {"rules.json": synthetic_rules(), **{f"{pdm.id}.json": pdm for pdm in cases}}
        for name, content in entries.items():
            (args.output / name).write_bytes(canonical_json(content) + b"\n")
        return {"directory": str(args.output), "files": sorted(entries)}
    if args.command == "panel-layout":
        return export_archived_layout(args)
    rules = read_model(RuleProfile, args.rules)
    if args.command == "panel-import":
        data = PanelInput(pdm=read_model(PhysicalDesign, args.pdm), rules=rules)
        return PDMAdapter.to_cpm(data, pareto=args.pareto).model_dump(mode="json")
    campaign = panel_campaign(
        tuple(read_model(PhysicalDesign, source) for source in args.pdms), rules,
        id=args.id, version=args.version, seeds=args.seed, replicates=args.replicates,
        wall_ms=args.wall_ms, pareto=args.pareto,
    )
    from ...catalog import local_catalog
    from ...planning import Planner

    return Planner(local_catalog()).compile(campaign).campaign.model_dump(mode="json")


def export_archived_layout(args) -> dict:
    store = ArtifactStore(args.artifacts or args.database.with_name(args.database.name + ".artifacts"))
    database = Database(args.database, read_only=True)
    try:
        database.open_existing()
        snapshot = Repository(database, store).snapshot(args.experiment_id)
    finally:
        database.close()
    trial = measure_trial(snapshot)
    eligible = [point["solution_id"] for point in trial.get("pareto_front", ())]
    if trial["trace"]:
        eligible.append(trial["trace"][-1]["solution_id"])
    if not eligible:
        raise BenchmarkError("The primary attempt has no exportable audited panel layout")
    if args.solution_id is None and len(eligible) != 1:
        raise BenchmarkError("Specify --solution-id to select an audited Pareto layout")
    solution_id = args.solution_id or eligible[0]
    if solution_id not in eligible:
        raise BenchmarkError("Select an eligible solution from the archived scalar best or Pareto front")
    definitions = snapshot["definitions"]
    cpm = decode_model(CPM, canonical_json({
        "schema_version": "1.0", "problem_class": definitions["problem_class"],
        "problem_definition": definitions["problem_definition"], "instance": definitions["benchmark_instance"],
    }))
    csm = snapshot["attempts"][0]["csm"]
    solution = next(item for item in csm["candidates"] if item["solution_id"] == solution_id)
    assessment = next(item["assessment_id"] for item in csm["audits"] if item["solution_id"] == solution_id
                      and item["result"]["feasibility"] == "feasible")
    payload = solution["decisions"]
    if payload["kind"] == "artifact":
        from ...models.common import ArtifactRef

        content = store.read(ArtifactRef.model_validate(payload["artifact"]))
    else:
        content = canonical_json(payload["value"])
    decision = decode_model(PanelDecision, content)
    source = LayoutSource(experiment_id=args.experiment_id, run_id=csm["run_id"],
                          solution_id=solution_id, assessment_id=assessment)
    return PDMAdapter().export_layout(cpm, decision, source=source).model_dump(mode="json")
