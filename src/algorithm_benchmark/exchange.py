"""Separate scalar IOH Analyzer and COCO/BBOB exchange contracts."""

from collections import defaultdict
from importlib.metadata import version
from math import isfinite
from pathlib import Path
import re
import shutil
import subprocess

from .errors import BenchmarkError
from .metrics import measure_trial
from .models.common import Ref
from .models.problem import CPM
from .serialization import canonical_json, sha256_json
from .tracks.ioh_provider import BBOBOracle


def _write(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)


def export_ioh(snapshots: list[dict], destination: Path) -> dict:
    """Project audited, improvement-only boxed BBOB traces to the native Analyzer v2 layout."""
    groups = defaultdict(list)
    skipped = []
    for snapshot in snapshots:
        config = snapshot["configuration"]
        definitions = snapshot["definitions"]
        if definitions["problem_definition"]["id"] != "bbob-boxed" or config["budget"]["axis"] != "objective_evaluations":
            raise BenchmarkError("IOH scalar export requires the boxed BBOB evaluation track")
        row = measure_trial(snapshot)
        controls = config.get("controls") or {}
        if not controls.get("record_checkpoints") or not row["trace"] or row["status"] not in ("completed", "budget_exhausted"):
            skipped.append({"experiment_id": row["experiment_id"], "reason": "no complete logged scalar run"})
            continue
        cpm = CPM.model_validate_json(canonical_json({
            key: definitions[key] for key in ("problem_class", "problem_definition")
        } | {"instance": definitions["benchmark_instance"]}))
        backend = BBOBOracle(cpm)
        method = {"method": config["method"], "parameters": config["parameters"], "budget": config["budget"]}
        method_key = sha256_json(method)[:12]
        groups[method_key, backend.data.function_id].append((backend, method, row))
    if not groups:
        raise BenchmarkError("No eligible IOH runs. Enable checkpoint logging and run a boxed BBOB campaign.")
    mapping = []
    for (method_key, function), rows in sorted(groups.items()):
        directory = destination / f"method-{method_key}"
        scenarios = defaultdict(list)
        for backend, method, row in rows:
            points = [{"evaluation": point["cost"], "raw_y": point["value"] - backend.optimal_value} for point in row["trace"]]
            scenarios[backend.data.dimension].append((backend.data.instance, row, points))
        metadata = {
            "version": "0.4.2", "suite": "BBOB", "function_id": function, "function_name": rows[0][0].function_name,
            "maximization": False, "algorithm": {"name": method["method"]["id"] + "-" + method_key, "info": "canonical-audited"},
            "attributes": ["evaluations", "raw_y"], "scenarios": [],
        }
        for dimension, runs in sorted(scenarios.items()):
            relative = f"data_f{function}/IOHprofiler_f{function}_DIM{dimension}.dat"
            scenario = {"dimension": dimension, "path": relative, "runs": []}
            lines = []
            for ordinal, (instance, row, points) in enumerate(runs):
                lines.append("evaluations raw_y")
                lines.extend(f'{point["evaluation"]} {point["raw_y"]:.17g}' for point in points)
                last = points[-1]
                if last["evaluation"] < row["evaluations"]:
                    lines.append(f'{row["evaluations"]} {last["raw_y"]:.17g}')
                scenario["runs"].append({
                    "instance": instance, "evals": row["evaluations"],
                    "best": {"evals": last["evaluation"], "y": last["raw_y"]},
                })
                mapping.append({"method_group": method_key, "function": function, "dimension": dimension,
                                "instance": instance, "ordinal": ordinal,
                                "experiment_id": row["experiment_id"], "run_id": row["run_id"]})
            metadata["scenarios"].append(scenario)
            _write(directory / relative, ("\n".join(lines) + "\n").encode())
        _write(directory / f"IOHprofiler_f{function}.json", canonical_json(metadata) + b"\n")
    sidecar = {"format": "ioh-analyzer-v2-scalar-projection", "unit": "raw BBOB gap", "runs": mapping,
               "skipped": skipped, "coverage": "audited improvements only; selected attempt 1"}
    _write(destination / "canonical-mapping.json", canonical_json(sidecar) + b"\n")
    return {"directory": str(destination), "runs": len(mapping), "skipped": len(skipped)}


_KEY_VALUE = re.compile(r"""(\w+)\s*=\s*(?:'([^']*)'|"([^"]*)"|([^,]+))""")
_RUN = re.compile(r"\s*(\d+):(\d+)\|([^,\s]+)\s*")


def _safe_path(root: Path, data: Path) -> Path:
    resolved = data.resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise BenchmarkError(f"Invalid or missing external trace file {data.name}")
    return resolved


def _number(text: str) -> float:
    try:
        result = float(text)
    except ValueError as exc:
        raise BenchmarkError(f"Invalid external number: {text}") from exc
    if not isfinite(result):
        raise BenchmarkError("Nonfinite external values are unsupported")
    return result


def _segments(path: Path, format_name: str, dimension: int) -> list[list[dict]]:
    runs = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("%"):
            runs.append([])
            continue
        if not runs:
            raise BenchmarkError("COCO data require a comment header before each run")
        columns = line.split()
        if len(columns) < 3 or not columns[0].isdigit():
            raise BenchmarkError(f"Unsupported COCO data row in {path.name}")
        evaluation = int(columns[0])
        gap = _number(columns[2])
        if format_name == "bbob-new2" and (len(columns) not in (5, 5 + dimension) or columns[1] != "0"):
            raise BenchmarkError("Expected unconstrained bbob-new2 columns")
        if not evaluation or (runs[-1] and (
            evaluation <= runs[-1][-1]["evaluation"] or gap > runs[-1][-1]["gap"]
        )):
            raise BenchmarkError("COCO best-so-far trace is nonmonotonic")
        runs[-1].append({"evaluation": evaluation, "gap": gap})
    return runs


def read_coco(root: Path) -> tuple[list[dict], list[Path]]:
    """Read standalone COCO scalar BBOB .info/.dat trees with strict format checks."""
    root = root.resolve()
    rows, files = [], set()
    for found in sorted(root.rglob("*.info")):
        info = _safe_path(root, found)
        files.add(info)
        entries = [line.strip() for line in info.read_text().splitlines() if line.strip()]
        if len(entries) % 3:
            raise BenchmarkError("COCO metadata must use three-line records")
        for header, comment, record in zip(entries[::3], entries[1::3], entries[2::3], strict=True):
            meta = {match[0]: next(part for part in match[1:] if part is not None).strip()
                    for match in (m.groups() for m in _KEY_VALUE.finditer(header))}
            format_name = meta.get("data_format", "bbob-old")
            if (
                meta.get("suite", "bbob") != "bbob" or format_name not in ("bbob-new2", "bbob-old", "bbob")
                or not comment.startswith("%")
            ):
                raise BenchmarkError("Only standalone scalar unconstrained COCO/BBOB formats are supported")
            if not {"algId", "funcId", "DIM"} <= meta.keys():
                raise BenchmarkError("COCO metadata lack an algorithm, function or dimension")
            parts = record.split(",")
            relative = Path(parts[0].strip())
            if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".dat":
                raise BenchmarkError("Invalid relative COCO data path")
            data = _safe_path(root, info.parent / relative)
            files.add(data)
            dimension = int(meta["DIM"])
            function = int(meta["funcId"])
            precision = _number(meta.get("Precision", "1e-8"))
            if dimension <= 0 or not 1 <= function <= 24 or precision <= 0:
                raise BenchmarkError("Invalid scalar BBOB function, dimension or precision")
            segments = _segments(data, format_name, dimension)
            if len(parts) != len(segments) + 1:
                raise BenchmarkError("COCO metadata and data contain different run counts")
            for ordinal, (entry, trace) in enumerate(zip(parts[1:], segments, strict=True)):
                run = _RUN.fullmatch(entry)
                if run is None or not trace:
                    raise BenchmarkError("Incomplete COCO run record")
                instance, cap, final = int(run[1]), int(run[2]), _number(run[3])
                if cap < trace[-1]["evaluation"] or instance < 1:
                    raise BenchmarkError("COCO final budget precedes an observation or instance is invalid")
                rows.append({
                    "algorithm": meta["algId"], "function": function, "dimension": dimension, "instance": instance,
                    "source_info": info.relative_to(root).as_posix(), "run_ordinal": ordinal,
                    "format": format_name, "coco_version": meta.get("coco_version"), "precision": precision,
                    "observed_evaluations": cap, "final_gap_metadata": final, "trace": trace,
                    "seed": None, "feasibility": None, "termination_reason": None,
                })
    if not rows:
        raise BenchmarkError("No supported COCO .info records found")
    return rows, sorted(files)


def coco_target_summary(observations: list[dict], target: float) -> dict:
    if not observations or not isfinite(target) or any(row["precision"] > target for row in observations):
        raise BenchmarkError("COCO target requires runs and a target at or above each logger precision")
    if len({(row["algorithm"], row["function"], row["dimension"]) for row in observations}) != 1:
        raise BenchmarkError("Choose one COCO algorithm, function and dimension for the target summary")
    hits = [next((p["evaluation"] for p in row["trace"] if p["gap"] <= target), None) for row in observations]
    successes = sum(hit is not None for hit in hits)
    cost = sum(hit if hit is not None else row["observed_evaluations"] for hit, row in zip(hits, observations))
    return {"target": target, "first_hits": hits, "successes": successes, "restart_ert": cost / successes if successes else None}


def import_coco(repository, store, source: Path) -> dict:
    observations, files = read_coco(source)
    root = source.resolve()
    document = {"format": "coco-bbob-scalar-v1", "records": observations}
    artifacts = {}
    for path in files:
        with path.open("rb") as stream:
            artifacts[path.relative_to(root).as_posix()] = store.put(stream, "text/plain")
    output_id = repository.save_research_output("external_trace", document, artifacts)
    return {"import_id": output_id, **document}


def check_iohanalyzer(directory: Path, format_name: str) -> dict:
    executable = shutil.which("Rscript")
    if executable is None:
        raise BenchmarkError("Rscript and the optional R package IOHanalyzer are required for this check")
    script = """
args <- commandArgs(trailingOnly = TRUE)
if (!requireNamespace("IOHanalyzer", quietly = TRUE)) stop("IOHanalyzer is not installed")
ds <- IOHanalyzer::DataSetList(args[[1]], format=args[[2]], verbose=FALSE, full_aggregation=FALSE)
if (!length(ds)) stop("No compatible datasets found")
cat("\\nBENCHMARK_RESULT ", as.character(utils::packageVersion("IOHanalyzer")), " ", length(ds), "\\n", sep="")
"""
    completed = subprocess.run(
        [executable, "--vanilla", "-e", script, str(directory.resolve()), format_name],
        capture_output=True, text=True, timeout=60,
    )
    match = re.search(r"BENCHMARK_RESULT (\S+) (\d+)", completed.stdout)
    if completed.returncode or match is None:
        raise BenchmarkError(f"IOHanalyzer check failed: {completed.stderr.strip()}")
    return {"version": match[1], "datasets": int(match[2]), "format": format_name}


def check_iohinspector(directory: Path, target: float | None = None) -> dict:
    try:
        from iohinspector import DataManager
    except ImportError as exc:
        raise BenchmarkError("IOH reader verification requires the exchange extra") from exc
    folders = sorted({p.parent for p in directory.rglob("IOHprofiler_*.json")})
    if not folders:
        raise BenchmarkError("No IOH Analyzer metadata found")
    manager = DataManager()
    manager.add_folders(folders)
    frame = manager.load(monotonic=False, include_meta_data=True)
    if frame.is_empty():
        raise BenchmarkError("IOHinspector loaded no observations")
    rows = frame.select("run_id", "evals_used", "evaluations", "raw_y").iter_rows(named=True)
    runs: dict[int, dict] = {}
    for row in rows:
        run = runs.setdefault(row["run_id"], {"last_evaluation": 0, "budget": row["evals_used"], "first_hit": None})
        run["last_evaluation"] = max(run["last_evaluation"], row["evaluations"])
        if target is not None and row["raw_y"] <= target:
            previous = run["first_hit"]
            run["first_hit"] = row["evaluations"] if previous is None else min(previous, row["evaluations"])
    return {"version": version("iohinspector"), "runs": len(runs), "rows": frame.height, "target": target,
            "covered_terminals": sum(r["last_evaluation"] == r["budget"] for r in runs.values()),
            "first_hits": sorted((r["first_hit"] for r in runs.values() if r["first_hit"] is not None))}
