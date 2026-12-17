import argparse
from hashlib import sha256
import logging
import os
import platform
import sqlite3
import sys
from importlib.metadata import version
from pathlib import Path

from alembic.util.exc import CommandError
from sqlalchemy.exc import SQLAlchemyError

from .fixture import fixture_catalog, run_fixture
from .models.experiment import Campaign, EnvironmentManifest
from .planning import Planner
from .serialization import canonical_json, read_model, sha256_json
from .storage.artifacts import ArtifactStore
from .storage.database import Database
from .storage.repository import Repository

LOGGER = logging.getLogger("algorithm_benchmark")


def _environment() -> EnvironmentManifest:
    package = Path(__file__).resolve().parent
    implementation = {
        path.relative_to(package).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*.py")
    }
    context = {
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(), "machine": platform.machine() or "unknown", "cpu_count": os.cpu_count(),
        "software": {
            name: version(name) for name in ("algorithm-benchmarking", "alembic", "pydantic", "sqlalchemy")
        },
        "implementation_sha256": sha256_json(implementation),
    }
    return EnvironmentManifest(id=f"env-{sha256_json(context)}", version="1", **context)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="algorithm-benchmark")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="WARNING")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Validate a versioned campaign and check compatibility").add_argument("campaign", type=Path)
    for name, help_text in (
        ("plan", "Freeze and persist the experiment plan"),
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
    return parser


def _execute(args: argparse.Namespace) -> dict[str, object]:
    if args.command == "validate":
        campaign = read_model(Campaign, args.campaign)
        plan = Planner(fixture_catalog()).compile(campaign)
        return {"valid": True, "campaign": plan.campaign.ref.model_dump(mode="json"), "experiments": len(plan.experiments)}

    store = ArtifactStore(args.artifacts or args.database.with_name(args.database.name + ".artifacts"))
    catalog = fixture_catalog(store)
    planner = Planner(catalog)
    plan = None
    if args.command != "export":
        plan = planner.compile(read_model(Campaign, args.campaign))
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
        environment = _environment()
        for item in plan.experiments:
            run_id = run_fixture(repository, catalog, store, item.experiment_id, environment)
            LOGGER.info("Audited fixture attempt %s", run_id)
            snapshots.append(repository.snapshot(item.experiment_id))
        database.check_integrity()
        return {"schema_version": "1.0", "snapshots": snapshots}
    finally:
        database.close()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")
    try:
        result = _execute(args)
        sys.stdout.buffer.write(canonical_json(result) + b"\n")
        return 0
    except (ValueError, OSError, SQLAlchemyError, CommandError) as exc:
        LOGGER.error("%s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
