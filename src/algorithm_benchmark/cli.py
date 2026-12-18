import argparse
from hashlib import sha256
import logging
import os
import platform
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from alembic.util.exc import CommandError
from sqlalchemy.exc import SQLAlchemyError

from .catalog import local_catalog
from .errors import BenchmarkError
from .execution import run_local
from .fixture import run_fixture
from .models.common import Ref
from .models.experiment import Campaign, EnvironmentManifest
from .planning import Planner, dispatch_order
from .serialization import canonical_json, read_model, sha256_json
from .storage.artifacts import ArtifactStore
from .storage.database import Database
from .storage.repository import Repository

LOGGER = logging.getLogger("algorithm_benchmark")


def _environment(lockfile: Path | None = None) -> EnvironmentManifest:
    package = Path(__file__).resolve().parent
    implementation = {
        path.relative_to(package).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*.py")
    }
    software = {
        name: version(name) for name in ("algorithm-benchmarking", "alembic", "pydantic", "sqlalchemy")
    }
    for name in ("ioh", "numpy", "scipy", "ortools", "psutil", "matplotlib", "coco-experiment", "cocopp"):
        try:
            software[name] = version(name)
        except PackageNotFoundError:
            pass
    context = {
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(), "machine": platform.machine() or "unknown", "cpu_count": os.cpu_count(),
        "software": software,
        "implementation_sha256": sha256_json(implementation),
    }
    repository_lock = package.parents[1] / "uv.lock"
    lock = lockfile or (repository_lock if repository_lock.is_file() else None)
    if lock is not None:
        context["lock_sha256"] = sha256(lock.read_bytes()).hexdigest()
    return EnvironmentManifest(id=f"env-{sha256_json(context)}", version="1", **context)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="algorithm-benchmark")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="WARNING")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Validate a versioned campaign and check compatibility").add_argument("campaign", type=Path)
    ablation = commands.add_parser("ablation", help="Generate a checked strip-hybrid comparison campaign")
    ablation.add_argument("campaign", type=Path)
    ablation.add_argument("--family", choices=("all", "sequential", "genetic", "cooperative"), default="all")
    for name, help_text in (
        ("plan", "Freeze and persist the experiment plan"),
        ("run", "Run registered methods and pipelines and export independently audited results"),
        ("fixture-run", "Run or recover the Phase 2 fixture and export audited results"),
        ("export", "Read a persisted experiment snapshot as canonical JSON"),
    ):
        command = commands.add_parser(name, help=help_text)
        if name != "export":
            command.add_argument("campaign", type=Path)
        else:
            command.add_argument("experiment_id")
        command.add_argument("--database", type=Path, required=True)
        command.add_argument("--artifacts", type=Path, help="Defaults to a sibling directory named <database>.artifacts")
        if name in ("run", "fixture-run"):
            command.add_argument("--lockfile", type=Path, help="Record the dependency lockfile checksum")
        if name == "run":
            command.add_argument("--experiment", action="append", help="Run only this frozen experiment ID. Repeat to select several.")
    for name, help_text in (
        ("report", "Generate an independently audited comparison report"),
        ("ioh-export", "Export an IOHanalyzer-style scalar trace bundle"),
        ("coco-import", "Import standalone scalar COCO/BBOB observations"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--database", type=Path, required=True)
        command.add_argument("--artifacts", type=Path)
        if name == "coco-import":
            command.add_argument("source", type=Path)
        else:
            command.add_argument("campaign_ref", help="Campaign ID and version, separated by @")
            command.add_argument("--output", type=Path, required=True)
            if name == "report":
                command.add_argument("--analysis", type=Path)
                command.add_argument("--budget", type=int)
    check = commands.add_parser("iohanalyzer-check", help="Verify an exchange directory using optional R IOHanalyzer")
    check.add_argument("source", type=Path)
    check.add_argument("--format", choices=("IOHProfiler", "COCO"), default="IOHProfiler")
    inspector = commands.add_parser("ioh-check", help="Verify an IOH exchange directory using optional IOHinspector")
    inspector.add_argument("source", type=Path)
    inspector.add_argument("--target", type=float)
    replay = commands.add_parser("report-replay", help="Verify and regenerate a portable publication bundle without SQLite")
    replay.add_argument("source", type=Path)
    replay.add_argument("--output", type=Path, required=True)
    replay.add_argument("--reaudit", action="store_true", help="Independently rescore every archived candidate with its registered evaluator")
    generate = commands.add_parser("panel-generate", help="Write the six seeded synthetic PDMs and their rule profile")
    generate.add_argument("--output", type=Path, required=True)
    generate.add_argument("--seed", type=int, required=True)
    imported = commands.add_parser("panel-import", help="Convert a versioned PDM and rule profile to canonical CPM JSON")
    imported.add_argument("pdm", type=Path)
    imported.add_argument("--rules", type=Path, required=True)
    imported.add_argument("--pareto", action="store_true")
    panel = commands.add_parser("panel-campaign", help="Build a portable panel comparison campaign")
    panel.add_argument("pdms", type=Path, nargs="+")
    panel.add_argument("--rules", type=Path, required=True)
    panel.add_argument("--id", required=True)
    panel.add_argument("--version", default="1")
    panel.add_argument("--seed", default="6182")
    panel.add_argument("--replicates", type=int, default=2)
    panel.add_argument("--wall-ms", type=int, default=2200)
    panel.add_argument("--pareto", action="store_true")
    layout = commands.add_parser("panel-layout", help="Export an independently validated physical layout")
    layout.add_argument("experiment_id")
    layout.add_argument("--database", type=Path, required=True)
    layout.add_argument("--artifacts", type=Path)
    layout.add_argument("--solution-id")
    return parser


def _execute(args: argparse.Namespace) -> dict[str, object]:
    if args.command == "report-replay":
        from .reporting import replay_report

        return replay_report(args.source, args.output, reaudit=args.reaudit)
    if args.command.startswith("panel-"):
        from .tracks.panel.commands import panel_command

        return panel_command(args)
    if args.command == "ablation":
        from .ablation import generate_ablation

        campaign = generate_ablation(read_model(Campaign, args.campaign), args.family)
        Planner(local_catalog()).compile(campaign)
        return campaign.model_dump(mode="json")
    if args.command == "validate":
        campaign = read_model(Campaign, args.campaign)
        plan = Planner(local_catalog()).compile(campaign)
        return {"valid": True, "campaign": plan.campaign.ref.model_dump(mode="json"), "experiments": len(plan.experiments)}
    if args.command == "iohanalyzer-check":
        from .exchange import check_iohanalyzer

        return check_iohanalyzer(args.source, args.format)
    if args.command == "ioh-check":
        from .exchange import check_iohinspector

        return check_iohinspector(args.source, args.target)

    store = ArtifactStore(args.artifacts or args.database.with_name(args.database.name + ".artifacts"))
    if args.command in ("report", "ioh-export", "coco-import"):
        return _research_command(args, store)
    catalog = local_catalog(store)
    planner = Planner(catalog)
    plan = None
    if args.command != "export":
        plan = planner.compile(read_model(Campaign, args.campaign))
    selected = set(getattr(args, "experiment", None) or ())
    if selected and not selected <= {item.experiment_id for item in plan.experiments}:
        raise BenchmarkError("Selected experiment is outside the frozen campaign")
    database = Database(args.database, read_only=plan is None)
    try:
        if plan is None:
            database.open_existing()
            return Repository(database, store).snapshot(args.experiment_id)
        database.migrate()
        repository = Repository(database, store)
        planner.persist(plan, repository)
        LOGGER.info("Persisted %d planned experiments", len(plan.experiments))
        if args.command == "plan":
            return {
                **plan.model_dump(mode="json"),
                "config_sha256": {item.experiment_id: item.config_sha256 for item in plan.experiments},
            }

        snapshots = []
        environment = _environment(args.lockfile)
        fixtures = args.command == "fixture-run"
        for item in (plan.experiments if fixtures else dispatch_order(plan)):
            if selected and item.experiment_id not in selected:
                continue
            if fixtures:
                run_id = run_fixture(repository, catalog, store, item.experiment_id, environment)
            else:
                run_id = run_local(repository, catalog, store, item.experiment_id, environment, supervised=True)
            LOGGER.info("Audited %sattempt %s", "fixture " if args.command == "fixture-run" else "", run_id)
            snapshots.append(repository.snapshot(item.experiment_id))
        database.check_integrity()
        return {"schema_version": "1.0", "snapshots": snapshots}
    finally:
        database.close()


def _research_command(args: argparse.Namespace, store: ArtifactStore) -> dict:
    database = Database(args.database, read_only=args.command == "ioh-export")
    try:
        if args.command == "coco-import":
            from .exchange import import_coco

            database.migrate()
            return import_coco(Repository(database, store), store, args.source)
        stable_id, separator, revision = args.campaign_ref.rpartition("@")
        if not separator:
            raise BenchmarkError("Campaign references use ID@VERSION")
        campaign = Ref(id=stable_id, version=revision)
        if args.command == "ioh-export":
            from .exchange import export_ioh

            database.open_existing()
            return export_ioh(Repository(database, store).campaign_snapshot(campaign), args.output)
        from .reporting import write_report
        from .statistics import ComparisonSpec

        if not database.path.is_file():
            raise BenchmarkError("Report database does not exist")
        database.migrate()
        spec = read_model(ComparisonSpec, args.analysis) if args.analysis else ComparisonSpec()
        return write_report(Repository(database, store), store, campaign, args.output, spec, args.budget)
    finally:
        database.close()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")
    try:
        result = _execute(args)
        sys.stdout.buffer.write(canonical_json(result) + b"\n")
        if args.command == "run" and any(
            snapshot["attempts"][-1]["attempt"]["termination_reason"] == "error"
            or snapshot["attempts"][-1]["attempt"]["audit_state"] == "error"
            for snapshot in result["snapshots"]
        ):
            return 1
        return 0
    except (ValueError, OSError, SQLAlchemyError, CommandError) as exc:
        LOGGER.error("%s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
