"""Reaudit the original numerical and strip reports and reexecute one frozen replicate."""

import argparse
from pathlib import Path
import subprocess
import sys

from algorithm_benchmark.metrics import measure_trial
from algorithm_benchmark.reporting import _page, _table
from algorithm_benchmark.serialization import canonical_json, load_json


def invoke(*arguments):
    output = subprocess.run([sys.executable, "-m", "algorithm_benchmark.cli", *map(str, arguments)],
                            check=True, stdout=subprocess.PIPE, timeout=180)
    return load_json(output.stdout)


def counted_trace(snapshot):
    csm = snapshot["attempts"][0]["csm"]
    digests = {candidate["solution_id"]: candidate["decisions"]["artifact"]["sha256"] for candidate in csm["candidates"]}
    return [(point["cost"], point["value"], digests[point["solution_id"]]) for point in measure_trial(snapshot)["trace"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path(".benchmark/phase7-publication/reports"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    checks = []
    for track in ("numerical", "spatial"):
        source = args.archive / track
        report = args.output / track / "report"
        result = invoke("report-replay", source, "--output", report, "--reaudit")
        originals = {
            item["configuration"]["experiment_id"]: item for item in load_json((source / "inputs.json").read_bytes())
            if item["configuration"]["replicate_index"] == 0
        }
        selections = [entry for id in originals for entry in ("--experiment", id)]
        replay = invoke("run", source / "campaign.json", "--database", args.output / track / "replay.sqlite3", *selections)
        for item in replay["snapshots"]:
            frozen = originals[item["configuration"]["experiment_id"]]
            assert frozen["configuration"] == item["configuration"]
            a, b = map(measure_trial, (frozen, item))
            assert (a["feasibility"], a["objective"], a["evaluations"]) == (b["feasibility"], b["objective"], b["evaluations"])
            if track == "numerical":
                assert counted_trace(frozen) == counted_trace(item)
        assert {item["configuration"]["experiment_id"] for item in replay["snapshots"]} == originals.keys()
        (args.output / track / "replay.json").write_bytes(canonical_json(replay) + b"\n")
        checks.append({
            "track": track, "archived_trials": result["trial_count"], "recomputed_audits": result["recomputed_audits"],
            "replayed_trials": len(originals), "same_configurations_and_quality": True,
            "same_counted_trace_and_decisions": True if track == "numerical" else None,
            "report_replay_byte_identical": result["all_files_byte_identical"],
        })
    (args.output / "validation.json").write_bytes(canonical_json(checks) + b"\n")
    (args.output / "index.html").write_text(_page("PanelFlow framework validation controls",
        "<p>Independently rescored Phase 7 archives and fresh executions of original replicate 0.</p>"
        + _table(checks) + '<p><a href="numerical/report/index.html">Numerical validation</a> · '
        '<a href="spatial/report/index.html">Spatial validation</a> · <a href="validation.json">Verification JSON</a></p>'))
    print(args.output / "index.html")


if __name__ == "__main__":
    main()
