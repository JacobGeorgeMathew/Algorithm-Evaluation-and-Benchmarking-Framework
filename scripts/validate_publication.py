"""Prepare Phase 7 reports from prior local archives and rerun frozen trial selections."""

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from algorithm_benchmark.models.common import Ref
from algorithm_benchmark.replication import verify_snapshots
from algorithm_benchmark.serialization import canonical_json, load_json, sha256_json
from algorithm_benchmark.storage.artifacts import ArtifactStore
from algorithm_benchmark.storage.database import Database
from algorithm_benchmark.storage.repository import Repository
from algorithm_benchmark.metrics import measure_trial

STUDIES = {
    "numerical": ("phase4-verified/bbob.sqlite3", "phase4-verified/bbob-report"),
    "spatial": ("phase4-verified/strip.sqlite3", "phase4-verified/strip-report"),
    "hybrid": ("phase5-results/hybrid.sqlite3", "phase5-results/report"),
    "panel": ("phase6-final/study.sqlite3", "phase6-final/report"),
    "panel-pareto": ("phase6-final/study.sqlite3", "phase6-final/pareto-report"),
}
ROOT = Path(__file__).resolve().parents[1]


def invoke(python: Path, *args, environment: dict) -> dict:
    process = subprocess.run(
        [str(python), "-m", "algorithm_benchmark.cli", *map(str, args)],
        cwd=ROOT, env=environment, capture_output=True, check=False, timeout=300,
    )
    if process.returncode:
        raise RuntimeError(f"{args[0]} failed ({process.returncode}): {process.stderr.decode().strip()}")
    return load_json(process.stdout)


def write(path: Path, content: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json(content) + b"\n")


def archive_dependencies(destination: Path) -> None:
    lock = (ROOT / "uv.lock").read_bytes()
    (destination / "uv.lock").write_bytes(lock)
    packages = {}
    for name in ("alembic", "pydantic", "sqlalchemy", "numpy", "scipy", "ortools", "matplotlib",
                 "psutil", "ioh", "iohinspector", "coco-experiment", "cocopp"):
        package = distribution(name)
        notices = {}
        for file in package.files or ():
            paths = file.parts
            if len(paths) < 2 or not paths[0].endswith(".dist-info"):
                continue
            if paths[1] != "licenses" and not paths[1].lower().startswith(("license", "copying", "notice")):
                continue
            local = Path("third-party", name, *paths[1:])
            data = package.locate_file(file).read_bytes()
            (destination / local).parent.mkdir(parents=True, exist_ok=True)
            (destination / local).write_bytes(data)
            notices[local.as_posix()] = sha256(data).hexdigest()
        packages[name] = {
            "version": package.version, "license_expression": package.metadata.get("License-Expression"),
            "license_classifiers": [entry for entry in package.metadata.get_all("Classifier", []) if entry.startswith("License")],
            "notices": notices,
        }
    write(destination / "dependencies.json", {"lock_sha256": sha256(lock).hexdigest(), "distributions": packages})


def clone_database(source: Path, destination: Path) -> None:
    with sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True) as original, sqlite3.connect(destination) as clone:
        original.backup(clone)
    shutil.copytree(Path(str(source) + ".artifacts"), Path(str(destination) + ".artifacts"))


def selection(name: str, snapshot: dict) -> bool:
    config = snapshot["configuration"]
    if name in ("numerical", "spatial"):
        return True
    case = config["instance_ref"]["id"]
    if name == "hybrid":
        return case == "strip-order-sensitive" and config["replicate_index"] == 0
    return any(tier in case for tier in ("small-congested", "large-congested")) and config["replicate_index"] == 0


def counted_trace(snapshot: dict) -> list[tuple]:
    csm = snapshot["attempts"][0]["csm"]
    digests = {candidate["solution_id"]: candidate["decisions"]["artifact"]["sha256"] for candidate in csm["candidates"]}
    return [(point["cost"], point["value"], digests[point["solution_id"]]) for point in measure_trial(snapshot)["trace"]]


def quality(row: dict) -> object:
    if "pareto_front" in row:
        return [point["objectives"] for point in row["pareto_front"]]
    return row["objective"]


def compare_results(original: list[dict], rerun: list[dict], name: str) -> dict:
    by_id = {item["configuration"]["experiment_id"]: item for item in original}
    if len(by_id) != len(rerun) or {item["configuration"]["experiment_id"] for item in rerun} != by_id.keys():
        raise RuntimeError("Frozen selection differs from the executed selection")
    outcomes = Counter()
    changes = []
    for new in rerun:
        identifier = new["configuration"]["experiment_id"]
        old = by_id[identifier]
        if canonical_json(old["configuration"]) != canonical_json(new["configuration"]):
            raise RuntimeError(f"Reconstructed configuration differs: {identifier}")
        outcomes["same_configurations_and_seeds"] += 1
        a, b = map(measure_trial, (old, new))
        if b["feasibility"] == "feasible":
            outcomes["replay_feasible"] += 1
        for field in ("status", "feasibility", "evaluations"):
            outcomes[f"same_{field}"] += int(a[field] == b[field])
        outcomes["same_quality_or_pareto_vectors"] += int(quality(a) == quality(b))
        if (a["status"], a["feasibility"], quality(a)) != (b["status"], b["feasibility"], quality(b)):
            changes.append({"experiment_id": identifier, "method": b["algorithm"], "instance": b["instance"],
                            "original_status": a["status"], "replay_status": b["status"],
                            "original_feasibility": a["feasibility"], "replay_feasibility": b["feasibility"],
                            "original_quality": quality(a), "replay_quality": quality(b)})
        if name == "numerical":
            same = counted_trace(old) == counted_trace(new) and a["evaluations"] == b["evaluations"]
            outcomes["same_counted_traces_and_decision_hashes"] += int(same)
            if not same:
                raise RuntimeError(f"Locked counted replay diverged: {identifier}")
    return {**dict(sorted(outcomes.items())), "changed_recorded_outcomes": changes}


def validate_study(name, paths, args, environment) -> dict:
    prior_database, prior_report = (args.archive / path for path in paths)
    previous = load_json((prior_report / "analysis.json").read_bytes())["metadata"]
    snapshots = load_json((prior_report / "inputs.json").read_bytes())
    reference = Ref.model_validate(previous["campaign"])
    if previous["input_sha256"] != sha256_json(snapshots):
        raise RuntimeError(f"Prior report digest mismatch: {name}")
    print(f"{name}: checking {len(snapshots)} archived trials", flush=True)
    output = args.output
    database = output / "archive" / f"{name}.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    clone_database(prior_database, database)
    store = ArtifactStore(Path(str(database) + ".artifacts"))
    db = Database(database)
    try:
        db.migrate()
        db.check_integrity()
        canonical = Repository(db, store).campaign_snapshot(reference)
        if canonical_json(snapshots) != canonical_json(canonical):
            raise RuntimeError(f"Canonical SQLite export differs from the archived report: {name}")
    finally:
        db.close()

    profile = output / "profiles" / f"{name}.json"
    write(profile, previous["profile"])
    report = output / "reports" / name
    generated = invoke(Path(sys.executable), "report", f"{reference.id}@{reference.version}",
                       "--database", database, "--analysis", profile, "--output", report, environment=environment)
    frozen = output / "report-replays" / name
    regenerated = invoke(args.replay_python, "report-replay", report, "--output", frozen, "--reaudit", environment=environment)
    if not regenerated["all_files_byte_identical"]:
        raise RuntimeError(f"Locked publication re-render differed: {name}: {regenerated['changed_rendered_files']}")
    selected = [item for item in canonical if selection(name, item)]
    selectors = [value for item in selected for value in ("--experiment", item["configuration"]["experiment_id"])]
    print(f"{name}: replaying {len(selected)} frozen trial configurations", flush=True)
    replay = output / "execution-replays" / name
    replay.mkdir(parents=True, exist_ok=True)
    db_path = replay / "fresh.sqlite3"
    fresh = invoke(args.replay_python, "run", report / "campaign.json", "--database", db_path,
                   "--lockfile", ROOT / "uv.lock", *selectors, environment=environment)["snapshots"]
    fresh_store = ArtifactStore(Path(str(db_path) + ".artifacts"))
    from algorithm_benchmark.catalog import local_catalog
    verify = verify_snapshots(fresh, fresh_store, catalog=local_catalog(fresh_store))
    counts = compare_results(selected, fresh, name)
    write(replay / "snapshots.json", fresh)
    return {
        "source_database": paths[0], "source_report": paths[1], "frozen_input_sha256": previous["input_sha256"],
        "trials": len(canonical), "report_id": generated["report_id"], "report_files": generated["files"],
        "archive_audits_recomputed": regenerated["recomputed_audits"], "byte_identical_report_replay": True,
        "publication_directory": f"reports/{name}", "executed_replay_trials": len(fresh),
        "replay_verification": verify, "replay_comparison": counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / ".benchmark")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--replay-python", type=lambda value: Path(value).absolute(), default=Path(sys.executable))
    args = parser.parse_args()
    args.archive = args.archive.resolve()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    archive_dependencies(args.output)
    environment = {**os.environ, "MPLCONFIGDIR": str(args.output / "matplotlib")}
    results = {}
    for name, paths in STUDIES.items():
        results[name] = validate_study(name, paths, args, environment)
        write(args.output / "inventory.json", {"schema_version": "1.0", "studies": results})
    print(args.output / "inventory.json")


if __name__ == "__main__":
    main()
