"""Reproducible comparison tables, SVG figures and HTML from frozen audited trials."""

import csv
from html import escape
import io
from pathlib import Path
import platform
from statistics import median

from .errors import BenchmarkError
from .hybrid_reporting import hybrid_panels
from .metrics import measure_trial
from .serialization import canonical_json, sha256_json
from .statistics import ComparisonSpec, describe, summarize_pairs


def _method(row):
    return f'{row["algorithm"]}@{row["algorithm_version"]}/{sha256_json(row["parameters"])[:7]}'


def _cells(rows, subject):
    return [row[subject] for row in rows if row[subject] is not None]


def _panel_data(snapshots, rows):
    if snapshots[0]["definitions"]["problem_class"]["id"] != "electrical_panel_placement":
        return {}
    measurements = (
        "wire_proxy_mm", "preferred_zone_misses", "din_rail_occupied_mm", "din_rail_available_mm",
        "din_rail_utilization", "functional_group_pairs", "functional_group_mean_distance_mm", "routed_nets",
        "unrouted_nets", "channel_length_mm", "routing_turns",
    )
    records = []
    for row in rows:
        options = row.get("pareto_front") if "pareto_front" in row else [{
            "solution_id": row["trace"][-1]["solution_id"] if row["trace"] else None,
            "measurements": row["problem_metrics"],
        }]
        for candidate in options or [{"solution_id": None, "measurements": {}}]:
            records.append({
                "instance": row["instance"], "method": row["method"], "replicate": row["replicate"],
                "feasibility": row["feasibility"], "solution_id": candidate["solution_id"],
                "minimum_observed_clearance_violation_pairs": row["constraint_violations"].get("component_clearance"),
                "minimum_observed_keepout_violation_pairs": row["constraint_violations"].get("keepout"),
                **{key: candidate["measurements"].get(key) for key in measurements},
            })
    provenance = {}
    for snapshot in snapshots:
        instance = snapshot["definitions"]["benchmark_instance"]
        provenance[instance["id"]] = {
            "instance": instance["id"], "revision": instance["version"], "rule_profile": instance["rule_profile_ref"],
            **instance["provenance"],
        }
    return {"panel_metrics": records, "panel_provenance": list(provenance.values())}


def summarize(snapshots, spec: ComparisonSpec) -> dict:
    protocols = {(s["configuration"]["track_ref"]["id"], s["configuration"]["budget"]["axis"],
                  s["configuration"]["budget"]["limit"]) for s in snapshots}
    if len(protocols) != 1:
        raise BenchmarkError("Select a single track and budget panel for each report")
    track, axis, cap = protocols.pop()
    rows = []
    for snapshot in snapshots:
        instance = snapshot["configuration"]["instance_ref"]["id"]
        row = measure_trial(snapshot, spec.targets.get(instance))
        row["method"] = _method(row)
        rows.append(row)
    missing_targets = set(spec.targets) - {row["instance"] for row in rows}
    if missing_targets:
        raise BenchmarkError(f"Targets reference instances outside this panel: {', '.join(sorted(missing_targets))}")
    methods = sorted({row["method"] for row in rows})
    instances = sorted({row["instance"] for row in rows})
    if any("pareto_front" in row for row in rows) and (spec.endpoint in ("objective", "gap") or spec.targets):
        raise BenchmarkError("Multi-objective reports require a non-scalar endpoint and no scalar quality targets")
    per_method, per_instance = [], []
    groups = {method: {} for method in methods}
    for method in methods:
        members = [row for row in rows if row["method"] == method]
        n = len(members)
        feasible = sum(row["feasibility"] == "feasible" for row in members)
        unknown = sum(row["feasibility"] == "unknown" for row in members)
        targets = [row for row in members if row["target_outcome"] is not None]
        hits = sum("first_observed" in row["target_outcome"] for row in targets)
        per_method.append({
            "method": method, "parameters": members[0]["parameters"], "trials": n,
            "feasible": feasible, "unknown": unknown, "confirmed_feasible_rate": feasible / n,
            "possible_feasible_rate": (feasible + unknown) / n,
            "target_trials": len(targets), "confirmed_target_hits": hits,
            "confirmed_target_rate": hits / len(targets) if targets else None,
            "runtime": describe(_cells(members, "elapsed_seconds")),
            "memory": describe(_cells(members, "peak_rss_bytes")), "evaluations": describe(_cells(members, "evaluations")),
        })
        for instance in instances:
            block = [row for row in members if row["instance"] == instance]
            if not block:
                continue
            values = (_cells(block, spec.endpoint) if spec.endpoint != "feasible" else
                      [float(row["feasibility"] == "feasible") for row in block])
            groups[method][instance] = values
            per_instance.append({
                "instance": instance, "method": method, "trials": len(block),
                "feasible": sum(row["feasibility"] == "feasible" for row in block),
                "unknown": sum(row["feasibility"] == "unknown" for row in block),
                "objective_unit": block[0]["objective_unit"],
                "objective": describe(_cells(block, "objective")), "runtime": describe(_cells(block, "elapsed_seconds")),
                "memory": describe(_cells(block, "peak_rss_bytes")), "gap": describe(_cells(block, "gap")),
            })
    panels = hybrid_panels(snapshots, rows, spec)
    return {"track": track, "axis": axis, "budget": cap, "rows": rows, "methods": per_method,
            "instances": per_instance, "comparisons": summarize_pairs(groups, spec), **panels, **_panel_data(snapshots, rows)}


def _flat(data):
    for key, value in data.items():
        if isinstance(value, dict):
            for subkey, subvalue in value.items():
                yield f"{key}.{subkey}", subvalue
        elif isinstance(value, list):
            yield key, canonical_json(value).decode()
        else:
            yield key, value


def _csv(data):
    rows = [dict(_flat(row)) for row in data]
    fields = list(dict.fromkeys(key for row in rows for key in row))
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fields)
    writer.writeheader()
    writer.writerows(rows)
    return target.getvalue().encode()


def _table(records):
    rows = [dict(_flat(row)) for row in records]
    fields = list(dict.fromkeys(key for row in rows for key in row))
    description = "".join(f"<th>{escape(k)}</th>" for k in fields)
    cells = []
    for row in rows:
        values = []
        for field in fields:
            value = row.get(field)
            display = "—" if value is None else f"{value:.5g}" if isinstance(value, float) else str(value)
            values.append(f"<td>{escape(display)}</td>")
        cells.append("<tr>" + "".join(values) + "</tr>")
    return f"<div class='scroll'><table><thead><tr>{description}</tr></thead><tbody>{''.join(cells)}</tbody></table></div>"


def _figures(report):
    try:
        import matplotlib
        from matplotlib.figure import Figure
    except ImportError as exc:
        raise BenchmarkError("Report figures require the analysis extra") from exc
    rows = report["rows"]
    methods = sorted({row["method"] for row in rows})
    instances = sorted({row["instance"] for row in rows})
    output = {}

    def figure(name, draw, figsize=(8, 4)):
        fig = Figure(figsize=figsize, layout="constrained")
        draw(fig)
        buffer = io.BytesIO()
        with matplotlib.rc_context({"svg.hashsalt": "algorithm-benchmark-v1"}):
            fig.savefig(buffer, format="svg", metadata={"Date": None})
        output[name + ".svg"] = buffer.getvalue()

    def duration(fig):
        ax = fig.add_subplot()
        populations = [(method, _cells([r for r in rows if r["method"] == method], "elapsed_seconds")) for method in methods]
        populations = [(m, v) for m, v in populations if v]
        if populations:
            ax.boxplot([v for _, v in populations], tick_labels=[m for m, _ in populations])
        ax.set(ylabel="Method wall time (s)", title="Runtime distribution across the planned suite")
        ax.tick_params(axis="x", labelrotation=12)

    def quality(fig):
        axes = fig.subplots(len(instances), 1, squeeze=False)[:, 0]
        for instance, ax in zip(instances, axes):
            instance_rows = [row for row in rows if row["instance"] == instance]
            populations = [_cells([r for r in instance_rows if r["method"] == method], "objective") for method in methods]
            for index, values in enumerate(populations, 1):
                if values:
                    ax.boxplot([values], positions=[index], manage_ticks=False)
            unit = instance_rows[0]["objective_unit"] or "value"
            ax.set(title=instance, ylabel=f"Audited quality ({unit})", xticks=range(1, len(methods) + 1), xticklabels=methods)
            ax.tick_params(axis="x", labelrotation=12)

    def scaling(fig):
        ax = fig.add_subplot()
        for method in methods:
            by_size = {}
            for row in rows:
                size = row["complexity"]["decision_variables"]
                if row["method"] == method and size is not None and row["elapsed_seconds"] is not None:
                    by_size.setdefault(size, []).append(row["elapsed_seconds"])
            if by_size:
                ax.plot(sorted(by_size), [median(by_size[k]) for k in sorted(by_size)], marker="o", label=method)
        ax.set(xlabel="Canonical decision dimensions", ylabel="Median wall time (s)", title="Runtime by problem size")
        if ax.lines:
            ax.legend()

    def convergence(fig):
        instance = next(r["instance"] for r in rows if len(r["trace"]) > 1)
        ax = fig.add_subplot()
        factor, unit = (1e9, "Elapsed seconds") if report["axis"] == "wall_time_ns" else (1, "Objective evaluations")
        for method in methods:
            runs = sorted((r for r in rows if r["instance"] == instance and r["method"] == method and r["trace"]),
                          key=lambda r: r["replicate"])
            if runs:
                run = runs[0]
                ax.step([p["cost"] / factor for p in run["trace"]], [p["value"] for p in run["trace"]],
                        where="post", marker=".", label=f"{method} replicate {run['replicate']}")
        ax.set(xlabel=unit, ylabel="Best audited feasible objective", title=f"Recorded checkpoints · {instance}")
        ax.legend()

    def stage_runtime(fig):
        ax = fig.add_subplot()
        records = [row for row in report["stage_summary"] if row["exclusive_ms"]["median"] is not None]
        labels = [f'{row["method"].split("/")[0]} · {row["stage"]}' for row in records]
        ax.barh(labels, [row["exclusive_ms"]["median"] for row in records])
        ax.set(xlabel="Median exclusive stage time (ms)", title="Stage cost inside the shared pipeline budget")

    def pareto(fig):
        for instance, ax in zip(instances, fig.subplots(len(instances), 1, squeeze=False)[:, 0]):
            objectives = next(row["objective_definitions"] for row in rows if row["instance"] == instance)
            x, y = [objective["key"] for objective in objectives]
            for method in methods:
                points = [p["objectives"] for row in rows if row["instance"] == instance and row["method"] == method
                          for p in row.get("pareto_front", ())]
                if points:
                    ax.scatter([p[x] for p in points], [p[y] for p in points], label=method, alpha=.75)
            ax.set(title=instance, xlabel=x, ylabel=y)
            if ax.collections:
                ax.legend()

    figure("runtime_boxplot", duration)
    if all("pareto_front" not in row for row in rows):
        figure("objective_by_instance", quality, (8, max(3, len(instances) * 2.2)))
    elif all(len(row.get("objective_definitions", ())) == 2 for row in rows):
        figure("pareto_by_instance", pareto, (8, max(3, len(instances) * 2.8)))
    figure("scalability", scaling)
    if any(len(row["trace"]) > 1 for row in rows):
        figure("convergence", convergence)
    if report["stage_summary"]:
        figure("stage_runtime", stage_runtime, (9, max(4, len(report["stage_summary"]) * .35)))
    return output, matplotlib.__version__


def write_report(repository, store, campaign, destination: Path, spec: ComparisonSpec, limit: int | None = None) -> dict:
    snapshots = repository.campaign_snapshot(campaign)
    if limit is not None:
        snapshots = [item for item in snapshots if item["configuration"]["budget"]["limit"] == limit]
    if not snapshots:
        raise BenchmarkError("No planned runs match the requested comparison panel")
    if any(
        snapshot["definitions"]["problem_class"]["id"] == "electrical_panel_placement"
        and snapshot["definitions"]["benchmark_instance"]["input"]["value"]["pdm"]["provenance"]["redistribution"] != "approved"
        for snapshot in snapshots
    ):
        raise BenchmarkError("Panel reports include frozen inputs and require PDM redistribution approval")
    analysis = summarize(snapshots, spec)
    figures, matplotlib_version = _figures(analysis)
    metadata = {
        "schema_version": "1.0", "campaign": campaign.model_dump(), "phase": "comparison-v1",
        "input_sha256": sha256_json(snapshots), "profile": spec.model_dump(mode="json"),
        "attempt_selection": "attempt 1", "matplotlib_version": matplotlib_version,
        "python": platform.python_version(), "trial_count": len(snapshots),
        "track": analysis["track"], "axis": analysis["axis"], "budget": analysis["budget"],
    }
    title = f"{campaign.id} · {analysis['track']}"
    plots = "".join(f'<figure><img src="{name}" alt="{name.replace("_", " ")}"></figure>' for name in figures)
    hybrid_html = ""
    if analysis["stages"] or analysis["ablations"]:
        hybrid_html = (
            "<h2>Hybrid stages and ablations</h2><p>Stage objective deltas use independently audited feasible inputs and outputs. "
            "Stage costs use exclusive elapsed time. Matched-prefix comparisons retain identical archived prefix placements.</p>"
            + _table(analysis["stage_summary"]) + _table(analysis["ablations"])
            + '<p><a href="stages.csv">Stage invocations</a> · <a href="ablations.csv">Prespecified contrasts</a></p>'
        )
    panel_html = ""
    if "panel_metrics" in analysis:
        panel_html = (
            "<h2>Panel measurements</h2><p>Placement feasibility uses the declared hard rules. "
            "Wire proxy measures terminal Manhattan distance. Channel lengths and turns cover routed nets only. "
            "Missing values are shown as dashes. Thermal, accessibility and maintainability measurements require additional input evidence.</p>"
            '<p><a href="panel_metrics.csv">Per-layout measurements</a> · <a href="panel_provenance.csv">Source and rule digests</a></p>'
            + _table(analysis["panel_metrics"])
        )
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(title)}</title>
<style>body{{font:16px system-ui;margin:2rem;color:#13212a;max-width:78rem}} table{{border-collapse:collapse;text-align:right;font-size:.83rem}} th,td{{padding:.5rem;border-bottom:1px solid #dde4e8}} th{{background:#e6f0f4}} .scroll{{overflow:auto}} figure{{margin:1.5rem 0}} img{{max-width:100%;height:auto}} small{{display:block;overflow-wrap:anywhere}}</style>
<h1>{escape(title)}</h1>
<p>{len(snapshots)} planned trials at {analysis['budget']} {escape(analysis['axis'])}. The primary selection is attempt 1.
Objective summaries are conditional on a feasible audited outcome. Unknown feasibility and planned failures remain in the denominator.</p>
<h2>Algorithm comparison and feasibility</h2>{_table(analysis['methods'])}
<h2>Per-instance descriptive statistics</h2>{_table(analysis['instances'])}
<h2>Statistical comparison</h2><p>Effect direction is first method minus second. Replicates are aggregated inside each instance.
Percentile intervals resample runs inside each instance and resample instances only under the declared independent-block policy.
The prespecified procedure is {escape(spec.test)}. Practical thresholds and block coverage are included in the source tables.</p>
{_table(analysis['comparisons']['pairs'])}
{_table([analysis['comparisons']['omnibus']]) if analysis['comparisons']['omnibus'] else ''}
{hybrid_html}
{panel_html}
<h2>Figures</h2>{plots}
<h2>Data and provenance</h2><p><a href="trials.csv">Trial metrics</a> · <a href="methods.csv">Comparison CSV</a> ·
<a href="instances.csv">Instance CSV</a> · <a href="analysis.json">Analysis and metadata</a> · <a href="inputs.json">Frozen inputs</a></p>
<small>Input SHA-256 {metadata['input_sha256']}</small></html>"""
    content = {
        "index.html": (html.encode(), "text/html"),
        "analysis.json": (canonical_json({"metadata": metadata, "analysis": analysis}) + b"\n", "application/json"),
        "inputs.json": (canonical_json(snapshots) + b"\n", "application/json"),
        "trials.csv": (_csv(analysis["rows"]), "text/csv"),
        "methods.csv": (_csv(analysis["methods"]), "text/csv"),
        "instances.csv": (_csv(analysis["instances"]), "text/csv"),
        **{name: (data, "image/svg+xml") for name, data in figures.items()},
    }
    if hybrid_html:
        content["stages.csv"] = (_csv(analysis["stages"]), "text/csv")
        content["ablations.csv"] = (_csv(analysis["ablations"]), "text/csv")
    if panel_html:
        content["panel_metrics.csv"] = (_csv(analysis["panel_metrics"]), "text/csv")
        content["panel_provenance.csv"] = (_csv(analysis["panel_provenance"]), "text/csv")
    references = {name: store.put_bytes(data, media) for name, (data, media) in content.items()}
    output_id = repository.save_research_output("comparison", metadata, references)
    destination.mkdir(parents=True, exist_ok=True)
    for name, reference in references.items():
        (destination / name).write_bytes(store.read(reference))
    return {"report_id": output_id, "trial_count": len(snapshots), "directory": str(destination), "files": sorted(content)}
