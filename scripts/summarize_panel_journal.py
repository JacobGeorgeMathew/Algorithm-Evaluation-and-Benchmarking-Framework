"""Extract journal tables from the existing framework's frozen reports."""

import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path
from statistics import mean, median

from algorithm_benchmark.reporting import _page, _table
from algorithm_benchmark.serialization import canonical_json, load_json
from algorithm_benchmark.statistics import holm


def plot_feasibility(root, methods):
    from matplotlib.figure import Figure

    panels = ("main-placement", "main-pareto", "main-routing")
    figure = Figure(figsize=(9, 8), layout="constrained")
    axes = figure.subplots(3, 1, gridspec_kw={"height_ratios": [10, 3, 3]})
    for axis, panel in zip(axes, panels, strict=True):
        records = [row for row in methods if row["campaign"] == panel]
        labels = [row["method"] for row in reversed(records)]
        success = [row["feasible"] / row["trials"] for row in reversed(records)]
        unknown = [row["unknown"] / row["trials"] for row in reversed(records)]
        axis.barh(labels, success, color="#12636b", label="Confirmed feasible")
        if any(unknown):
            axis.barh(labels, unknown, left=success, color="#b37023", label="Unknown")
            axis.legend()
        axis.set_xlim(0, 1)
        axis.set_xlabel("Fraction of planned trials")
        axis.set_title(panel.removeprefix("main-").capitalize())
    figure.savefig(root / "feasibility_by_track.pdf", metadata={"CreationDate": None, "ModDate": None})


def table(path, records):
    columns = tuple(dict.fromkeys(key for record in records for key in record))
    with path.open("w", newline="") as target:
        writer = csv.DictWriter(target, columns)
        writer.writeheader()
        writer.writerows(records)


def summarize(root):
    metrics, inventory = {}, {}
    instance_rows, method_rows = [], []
    for path in sorted(root.glob("*/report/analysis.json")):
        job = path.parent.parent.name
        report = load_json(path.read_bytes())
        snapshots = load_json((path.parent / "inputs.json").read_bytes())
        analysis = report["analysis"]
        rows = analysis["rows"]
        if len(rows) != len(snapshots) or len({row["experiment_id"] for row in rows}) != len(rows):
            raise ValueError(f"Report has incomplete trial identity coverage: {job}")
        metrics[job] = rows
        grouped = defaultdict(list)
        for row in rows:
            grouped[row["algorithm"]].append(row)
        for name, trials in sorted(grouped.items()):
            case_values = defaultdict(list)
            for trial in trials:
                value = trial.get("hypervolume", trial["objective"])
                if value is not None:
                    case_values[trial["instance"]].append(value)
            memory = [trial["peak_rss_bytes"] for trial in trials if trial["peak_rss_bytes"] is not None]
            elapsed = [trial["elapsed_seconds"] for trial in trials if trial["elapsed_seconds"] is not None]
            method_rows.append({
                "campaign": job, "method": name, "trials": len(trials),
                "feasible": sum(trial["feasibility"] == "feasible" for trial in trials),
                "unknown": sum(trial["feasibility"] == "unknown" for trial in trials),
                "eligible_case_count": len(case_values),
                "mean_case_medians": mean(map(median, case_values.values())) if case_values else None,
                "median_elapsed_s": median(elapsed) if elapsed else None,
                "median_peak_rss_mib": median(memory) / 1048576 if memory else None,
                "statuses": canonical_json(dict(Counter(trial["status"] for trial in trials))).decode(),
            })
        instances = {s["definitions"]["benchmark_instance"]["id"]: s["definitions"]["benchmark_instance"] for s in snapshots}
        for instance in instances.values():
            pdm = instance["input"]["value"]["pdm"]
            complexity = instance["complexity"]
            instance_rows.append({
                "campaign": job, "instance": instance["id"], "version": instance["version"],
                "generator_seed": pdm["provenance"]["generator_seed"], "tier": pdm["provenance"]["tier"],
                "scenario": pdm["provenance"]["scenario"], "width_mm": pdm["width"], "height_mm": pdm["height"],
                "components": complexity["objects"], "objectives": complexity["objectives"],
                "hard_rule_families": complexity["hard_constraint_families"], "rails": len(pdm["rails"]),
                "slots": len(pdm["slots"]), "zones": len(pdm["zones"]), "nets": len(pdm["nets"]),
                "keepouts": len(pdm["keepouts"]), "obstacle_area_fraction": complexity["obstacle_density"],
                "routing_nodes": len(pdm["routing"]["nodes"]), "routing_edges": len(pdm["routing"]["links"]),
                "pdm_sha256": instance["provenance"]["pdm_sha256"], **complexity["extra_descriptors"],
            })
        inventory[job] = {
            "trials": len(rows), "instances": len(instances), "methods": len(grouped),
            "statuses": dict(Counter(row["status"] for row in rows)),
            "frozen_inputs_sha256": report["metadata"]["input_sha256"], "omnibus": analysis["comparisons"]["omnibus"],
        }
    stress_rows = []
    for track in ("placement", "routing"):
        base, altered = defaultdict(list), defaultdict(list)
        for row in metrics[f"main-{track}"]:
            base[row["algorithm"], row["instance"]].append(row["objective"])
        for row in metrics[f"stress-{track}"]:
            altered[row["algorithm"], row["instance"].replace("-stress", "")].append(row["objective"])
        for (method, instance), trials in sorted(altered.items()):
            originals = base[method, instance]
            old = [value for value in originals if value is not None]
            new = [value for value in trials if value is not None]
            stress_rows.append({
                "track": track, "method": method, "base_instance": instance, "base_trials": len(originals),
                "stress_trials": len(trials), "base_feasible": len(old), "stress_feasible": len(new),
                "base_median": median(old) if old else None, "stress_median": median(new) if new else None,
                "stress_minus_base": median(new) - median(old) if new and old else None,
            })
    table(root / "method_inventory.csv", method_rows)
    table(root / "instance_characteristics.csv", instance_rows)
    table(root / "robustness_matched_cases.csv", stress_rows)
    omnibus = [{"campaign": name, **value["omnibus"]} for name, value in inventory.items()
               if name.startswith("main-") and value["omnibus"] is not None]
    tested = [row for row in omnibus if row.get("p_value") is not None]
    for row, adjusted in zip(tested, holm([row["p_value"] for row in tested]), strict=True):
        row["holm_across_track_omnibus_sensitivity"] = adjusted
    table(root / "omnibus_by_track.csv", omnibus)
    (root / "journal_inventory.json").write_bytes(canonical_json(inventory) + b"\n")
    plot_feasibility(root, method_rows)
    primary = [row for row in method_rows if row["campaign"].startswith("main-")]
    standalone = [row for row in primary if row["method"] in (
        "panel-bottom-left", "panel-greedy", "panel-sa", "panel-ga", "panel-cp-sat", "panel-milp", "panel-nsga2",
    )]
    hybrids = [row for row in primary if row not in standalone]
    context = (
        "<p>Mean case medians are in millimetres for A/C and normalized hypervolume for B. "
        "Coverage shows the number of instance cells with observed quality. Compare compatible rows within a campaign.</p>"
    )
    for name, title, rows in (("standalone", "Standalone algorithm comparison", standalone),
                              ("hybrids", "Hybrid algorithm comparison", hybrids)):
        (root / f"{name}.html").write_text(_page(title, context + _table(rows) +
            '<p><a href="index.html">Full report inventory</a> · <a href="method_inventory.csv">Source table</a></p>'))
    links = "".join(f'<li><a href="{job}/report/index.html">{job}</a> · '
                    f'<a href="{job}/report/report.pdf">PDF</a></li>' for job in inventory)
    (root / "index.html").write_text(_page("PanelFlow synthetic journal experiments",
        '<p><a href="standalone.html">Standalone results</a> · <a href="hybrids.html">Hybrid results</a> · '
        '<a href="main-placement/report/ablations.html">Placement ablations</a> · '
        '<a href="main-routing/report/ablations.html">Routing ablations</a></p>'
        f'<h2>Frozen comparison reports</h2><ul>{links}</ul>'
        '<h2>Supplemental results</h2><p><a href="framework-controls/index.html">Framework controls</a> · '
        '<a href="feasibility_by_track.pdf">Feasibility figure</a> · '
        '<a href="instance_characteristics.csv">Instance characteristics</a> · '
        '<a href="robustness_matched_cases.csv">Matched stress results</a> · '
        '<a href="omnibus_by_track.csv">Omnibus tests</a> · '
        '<a href="journal_inventory.json">Machine-readable inventory</a></p>'))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    summarize(parser.parse_args().results)
