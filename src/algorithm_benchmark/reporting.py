"""Reproducible comparison reports from frozen, audited trials."""

from collections import defaultdict
import csv
from hashlib import sha256
from html import escape
from importlib.metadata import version
import io
from pathlib import Path
import platform
from statistics import median

from .errors import BenchmarkError
from .hybrid_reporting import hybrid_panels
from .metrics import measure_trial, pareto_indicators
from .models.common import ArtifactRef, Ref
from .publication import publication_pdf, publication_tables, study_context
from .replication import MANIFEST, PublicationManifest, bundle_path, read_bundle, snapshot_artifacts, verify_snapshots
from .serialization import canonical_json, decode_model, load_json, sha256_json
from .statistics import ComparisonSpec, describe, summarize_pairs


def _method(config):
    method = config["method"]
    digest = sha256_json({"kind": method["kind"], "parameters": config["parameters"]})[:12]
    return f'{method["id"]}@{method["version"]}/{digest}'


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
    for snapshot, row in zip(snapshots, rows, strict=True):
        instance = snapshot["definitions"]["benchmark_instance"]
        provenance[row["instance"]] = {
            "instance": row["instance"], "revision": instance["version"], "rule_profile": instance["rule_profile_ref"],
            **instance["provenance"],
        }
    return {"panel_metrics": records, "panel_provenance": list(provenance.values())}


def summarize(snapshots, spec: ComparisonSpec) -> dict:
    protocols = {sha256_json({
        field: snapshot["configuration"][field] for field in
        ("campaign_ref", "suite_ref", "track_ref", "split", "budget", "execution_profile_ref", "evaluation_profile_ref", "metric_profile_ref")
    } | {"controls": snapshot["configuration"].get("controls")}) for snapshot in snapshots}
    if len(protocols) != 1:
        raise BenchmarkError("Select a single track and budget panel for each report")
    config = snapshots[0]["configuration"]
    track, axis, cap = config["track_ref"]["id"], config["budget"]["axis"], config["budget"]["limit"]
    revisions = defaultdict(set)
    for snapshot in snapshots:
        key = snapshot["configuration"]["instance_ref"]
        revisions[key["id"]].add(key["version"])
    rows = []
    for snapshot in snapshots:
        config = snapshot["configuration"]
        key = config["instance_ref"]
        label = key["id"] if len(revisions[key["id"]]) == 1 else f'{key["id"]}@{key["version"]}'
        row = measure_trial(snapshot, spec.targets.get(label))
        row.update(instance=label, method=_method(config))
        if spec.pareto_scales:
            scale = spec.pareto_scales.get(label)
            objectives = row.get("objective_definitions", ())
            if scale is None or len(objectives) != 2 or any(obj["sense"] != "min" for obj in objectives):
                raise BenchmarkError("Pareto scales require both minimization objectives on every selected instance")
            vectors = [
                tuple(point["objectives"][obj["key"]] / bound for obj, bound in zip(objectives, scale, strict=True))
                for point in row["pareto_front"]
            ]
            if any(not 0 <= value < 1 for vector in vectors for value in vector):
                raise BenchmarkError("Observed objective falls outside the prespecified Pareto bounds")
            indicators = pareto_indicators(vectors, (1., 1.)) if row["feasibility"] != "unknown" else {}
            row["hypervolume"] = indicators.get("hypervolume")
            row["pareto_extent"] = indicators.get("extent")
        rows.append(row)
    missing_targets = set(spec.targets) - {row["instance"] for row in rows}
    if missing_targets:
        raise BenchmarkError(f"Targets reference instances outside this panel: {', '.join(sorted(missing_targets))}")
    if spec.pareto_scales and set(spec.pareto_scales) != {row["instance"] for row in rows}:
        raise BenchmarkError("Pareto scales and selected instance identities must match")
    methods = sorted({row["method"] for row in rows})
    instances = sorted({row["instance"] for row in rows})
    if any("pareto_front" in row for row in rows) and (spec.endpoint in ("objective", "gap") or spec.targets):
        raise BenchmarkError("Multi-objective reports require a non-scalar endpoint and no scalar quality targets")
    per_method, per_instance = [], []
    groups = {method: {} for method in methods}
    for ordinal, method in enumerate(methods, 1):
        members = [row for row in rows if row["method"] == method]
        n = len(members)
        feasible = sum(row["feasibility"] == "feasible" for row in members)
        unknown = sum(row["feasibility"] == "unknown" for row in members)
        targets = [row for row in members if row["target_outcome"] is not None]
        hits = sum("first_observed" in row["target_outcome"] for row in targets)
        per_method.append({
            "method": method, "plot_label": f"M{ordinal}", "parameters": members[0]["parameters"], "trials": n,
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
                **({"hypervolume": describe(_cells(block, "hypervolume"))} if spec.pareto_scales else {}),
            })
    panels = hybrid_panels(snapshots, rows, spec)
    return {"track": track, "axis": axis, "budget": cap, "rows": rows, "methods": per_method,
            "instances": per_instance, "comparisons": summarize_pairs(groups, spec), **panels, **_panel_data(snapshots, rows)}


def _flat(data):
    for key, value in data.items():
        if isinstance(value, dict):
            for subkey, subvalue in sorted(value.items()):
                yield f"{key}.{subkey}", canonical_json(subvalue).decode() if isinstance(subvalue, (dict, list)) else subvalue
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
    labels = {method["method"]: method["plot_label"] for method in report["methods"]}
    instances = sorted({row["instance"] for row in rows})
    output = {}

    def figure(name, draw, figsize=(8, 4)):
        fig = Figure(figsize=figsize, layout="constrained")
        draw(fig)
        output[name] = fig

    def duration(fig):
        ax = fig.add_subplot()
        populations = [(method, _cells([r for r in rows if r["method"] == method], "elapsed_seconds")) for method in methods]
        populations = [(m, v) for m, v in populations if v]
        if populations:
            ax.boxplot([v for _, v in populations], tick_labels=[labels[m] for m, _ in populations])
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
            ax.set(title=instance, ylabel=f"Audited quality ({unit})", xticks=range(1, len(methods) + 1),
                   xticklabels=[labels[m] for m in methods])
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
                ax.plot(sorted(by_size), [median(by_size[k]) for k in sorted(by_size)], marker="o", label=labels[method])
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
                        where="post", marker=".", label=f"{labels[method]} replicate {run['replicate']}")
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
                    ax.scatter([p[x] for p in points], [p[y] for p in points], label=labels[method], alpha=.75)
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
    contrasts = [row for row in report["ablations"] if row["variant_minus_baseline"] is not None]
    if contrasts:
        def ablations(fig):
            ax = fig.add_subplot()
            for index, row in enumerate(contrasts):
                effect = row["variant_minus_baseline"]
                ax.plot(effect, index, "o", color="#00636b")
                if interval := row["confidence_interval"]:
                    ax.hlines(index, *interval, color="#00636b")
            ax.axvline(0, color="#546771", linewidth=.8)
            ax.set(xlabel="Variant minus baseline", title="Prespecified hybrid contrasts",
                   yticks=range(len(contrasts)), yticklabels=[row["contrast"] for row in contrasts])
        figure("ablation_effects", ablations, (8, max(3, len(contrasts) * .5)))
    if any("hypervolume" in row for row in rows):
        def hypervolume(fig):
            ax = fig.add_subplot()
            for ordinal, method in enumerate(methods, 1):
                values = _cells([row for row in rows if row["method"] == method], "hypervolume")
                if values:
                    ax.boxplot([values], positions=[ordinal], manage_ticks=False)
            ax.set(title="Feasible normalized hypervolume", ylabel="Hypervolume", ylim=(0, 1),
                   xticks=range(1, len(methods)+1), xticklabels=[labels[method] for method in methods])
        figure("hypervolume", hypervolume)
    return output, matplotlib.__version__

def _render(snapshots, campaign: Ref, spec: ComparisonSpec):
    if not snapshots:
        raise BenchmarkError("No planned runs match the requested comparison panel")
    if any(snapshot["configuration"]["campaign_ref"] != campaign.model_dump() for snapshot in snapshots):
        raise BenchmarkError("Publication snapshots belong to a different campaign")
    if any(
        snapshot["definitions"]["problem_class"]["id"] == "electrical_panel_placement"
        and snapshot["definitions"]["benchmark_instance"]["input"]["value"]["pdm"]["provenance"]["redistribution"] != "approved"
        for snapshot in snapshots
    ):
        raise BenchmarkError("Panel reports include frozen inputs and require PDM redistribution approval")
    analysis = summarize(snapshots, spec)
    context = study_context(snapshots, analysis, spec)
    tables = publication_tables(analysis)
    figures, matplotlib_version = _figures(analysis)
    from matplotlib import rc_context
    metadata = {
        "schema_version": "1.0", "campaign": campaign.model_dump(), "phase": "publication-v1",
        "input_sha256": sha256_json(snapshots), "profile": spec.model_dump(mode="json"),
        "attempt_selection": "attempt 1", "matplotlib_version": matplotlib_version,
        "framework_version": version("algorithm-benchmarking"), "python": platform.python_version(), "trial_count": len(snapshots),
        "track": analysis["track"], "axis": analysis["axis"], "budget": analysis["budget"],
        "figures": {name: {"size_inches": list(map(float, figure.get_size_inches())), "font": "DejaVu Sans",
                           "source": "figure_data.json"} for name, figure in figures.items()},
    }
    title = f"{campaign.id} · {analysis['track']}"
    plots = "".join(
        f'<figure><img src="{name}.svg" alt="{name.replace("_", " ")}"><figcaption>'
        f'{name.replace("_", " ").capitalize()} · <a href="{name}.pdf">Vector PDF</a></figcaption></figure>'
        for name in figures
    )
    method_key = [{"plot_label": row["plot_label"], "method": row["method"]} for row in analysis["methods"]]
    hybrid_html = ""
    if analysis["stages"] or analysis["ablations"]:
        hybrid_html = (
            "<h2>Hybrid stages and ablations</h2><p>Stage objective deltas use independently audited feasible inputs and outputs. "
            "Stage costs use exclusive elapsed time. Matched-prefix comparisons retain identical archived prefix placements.</p>"
            + _table(analysis["stage_summary"]) + _table(analysis["ablations"])
            + '<p><a href="ablations.html">Ablation report</a> · <a href="stages.csv">Stage invocations</a> · '
            '<a href="ablations.csv">Prespecified contrasts</a></p>'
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
    scope = "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in context["limitations"]) + "</ul>"
    html = _page(title, f"""
<p class="intro">{escape(context['question'])}</p>
<p><a href="report.pdf">Download report PDF</a> · <a href="manifest.json">Bundle manifest</a> ·
<a href="campaign.json">Resolved campaign</a></p>
<h2>Experimental setup</h2><p>{escape(context['protocol'])} {escape(context['metrics'])}</p>
<p><strong>{escape(context['suite'])}</strong> · {escape(context['benchmark'])}</p>{_table(context['instances'])}
<h2>Algorithm comparison and feasibility</h2>{_table(tables['method_summary'])}{_table(tables['status_counts'])}
<h3>Resolved settings and descriptive statistics</h3>{_table(analysis['methods'])}
<h2>Per-instance descriptive statistics</h2>{_table(analysis['instances'])}
<h2>Statistical comparison</h2><p>{escape(context['statistics'])}</p>
{_table(analysis['comparisons']['pairs'])}
{_table([analysis['comparisons']['omnibus']]) if analysis['comparisons']['omnibus'] else ''}
{hybrid_html}
{panel_html}
<h2>Figures</h2>{_table(method_key)}{plots}
<h2>Limitations and threats to validity</h2>{scope}
<h2>Data and provenance</h2><p><a href="trials.csv">Trial metrics</a> · <a href="methods.csv">Comparison CSV</a> ·
<a href="instances.csv">Instance CSV</a> · <a href="comparison_effects.csv">Effect estimates</a> ·
<a href="figure_data.json">Figure data</a> · <a href="analysis.json">Analysis and metadata</a> · <a href="inputs.json">Frozen inputs</a></p>
<small>Input SHA-256 {metadata['input_sha256']}</small>""")
    data = {
        "analysis.json": {"metadata": metadata, "context": context, "analysis": analysis},
        "inputs.json": snapshots,
        "campaign.json": snapshots[0]["definitions"]["campaign"],
        "figure_data.json": {
            "input_sha256": metadata["input_sha256"], "method_key": method_key, "stage_summary": analysis["stage_summary"],
            "ablations": analysis["ablations"], "rows": [{
                key: row[key] for key in ("method", "instance", "complexity", "replicate", "elapsed_seconds",
                                          "objective", "objective_unit", "trace", "pareto_front", "objective_definitions",
                                          "hypervolume", "pareto_extent") if key in row
            } for row in analysis["rows"]],
        },
    }
    csv_tables = {
        **tables, "trials": analysis["rows"], "methods": analysis["methods"], "instances": analysis["instances"],
        "benchmark_instances": context["instances"],
    }
    content = {"index.html": (html.encode(), "text/html")}
    if hybrid_html:
        csv_tables.update(stages=analysis["stages"], ablations=analysis["ablations"])
        contrast_plot = '<p><img src="ablation_effects.svg" alt="Ablation effects and bootstrap intervals"></p>' if "ablation_effects" in figures else ""
        detail = _page(f"{title} · Hybrid ablations", f"""
<p class="intro">{escape(context['question'])}</p><p>{escape(context['protocol'])}</p>
<p>{escape(context['statistics'])} Ablations use descriptive variant-minus-baseline differences.
Matched-prefix analyses admit only identical archived prefixes and show unmatched or missing prefixes.</p>
<h2>Prespecified contrasts</h2>{_table(analysis['ablations'])}{contrast_plot}
<h2>Stage cost and decisions</h2>{_table(analysis['stage_summary'])}
<h2>Limitations and threats to validity</h2>{scope}
<p><a href="ablations.csv">Contrast CSV</a> · <a href="stages.csv">Stage CSV</a> ·
<a href="index.html">Full study and provenance</a> · <a href="report.pdf">Report PDF</a></p>""")
        content["ablations.html"] = (detail.encode(), "text/html")
    if panel_html:
        csv_tables.update(panel_metrics=analysis["panel_metrics"], panel_provenance=analysis["panel_provenance"])
    for name, table in csv_tables.items():
        content[f"{name}.csv"] = (_csv(table), "text/csv")
    for name, document in data.items():
        content[name] = (canonical_json(document) + b"\n", "application/json")
    with rc_context({"svg.hashsalt": "algorithm-benchmark-publication-v1", "font.family": "DejaVu Sans", "pdf.fonttype": 42}):
        for name, figure in figures.items():
            for format_name, suffix, media in (("svg", {"Date": None}, "image/svg+xml"),
                                               ("pdf", {"CreationDate": None, "ModDate": None}, "application/pdf")):
                buffer = io.BytesIO()
                figure.savefig(buffer, format=format_name, metadata=suffix)
                content[f"{name}.{format_name}"] = (buffer.getvalue(), media)
        content["report.pdf"] = (publication_pdf(title, context, analysis, tables, figures, metadata), "application/pdf")
    return metadata, content


def _page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>
:root{{color:#17252e;background:#fbfcfc;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:78rem;margin:4rem auto;padding:0 clamp(1rem,4vw,3rem)}}
h1{{font-size:clamp(2rem,4vw,3.1rem);line-height:1.12;overflow-wrap:anywhere}}
h2{{margin-top:2.6rem;border-top:1px solid #c2d4d8;padding-top:.65rem;color:#173b47}}
.intro{{font-size:1.28rem;color:#425765;max-width:55rem}} a{{color:#00636b}}
table{{width:100%;border-collapse:collapse;font-size:.83rem;background:#fff}}
th,td{{padding:.52rem .64rem;border-bottom:1px solid #d8e3e6;text-align:left;vertical-align:top}}
th{{background:#e1f0ef}} tr:nth-child(even){{background:#f4f7f8}}
.scroll{{overflow:auto;margin:1rem 0}} figure{{margin:2rem 0}} img{{max-width:100%;height:auto}}
figcaption,small{{color:#425765;overflow-wrap:anywhere}} figcaption{{font-size:.92rem}}
</style></head><body><main><h1>{escape(title)}</h1>{body}</main></body></html>
"""


def _materialize(destination: Path, content: dict, entries: dict, store, report_id: str) -> dict:
    manifest = PublicationManifest(report_id=report_id, files=entries)
    destination.mkdir(parents=True, exist_ok=True)
    for name, ref in entries.items():
        path = bundle_path(destination, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content[name][0] if name in content else store.read(ref))
    (destination / MANIFEST).write_bytes(canonical_json(manifest) + b"\n")
    return {"report_id": report_id, "directory": str(destination),
            "files": sorted((*content, MANIFEST)), "referenced_blobs": len(entries) - len(content)}


def write_report(repository, store, campaign, destination: Path, spec: ComparisonSpec, limit: int | None = None) -> dict:
    snapshots = repository.campaign_snapshot(campaign)
    if limit is not None:
        snapshots = [item for item in snapshots if item["configuration"]["budget"]["limit"] == limit]
    metadata, content = _render(snapshots, campaign, spec)
    references = {name: store.put_bytes(data, media) for name, (data, media) in content.items()}
    references.update(snapshot_artifacts(snapshots))
    output_id = repository.save_research_output("comparison", metadata, references)
    result = _materialize(destination, content, references, store, output_id)
    return {**result, "trial_count": len(snapshots)}


def replay_report(source: Path, destination: Path, *, reaudit: bool = False) -> dict:
    if destination.resolve() == source.resolve() or destination.resolve().is_relative_to(source.resolve()):
        raise BenchmarkError("Use a separate output directory for report replay")
    original, document, snapshots, store = read_bundle(source)
    catalog = None
    if reaudit:
        from .catalog import local_catalog

        catalog = local_catalog(store)
    verified = verify_snapshots(snapshots, store, catalog=catalog)
    old_metadata = document["metadata"]
    try:
        campaign = Ref.model_validate(old_metadata["campaign"])
        spec = decode_model(ComparisonSpec, canonical_json(old_metadata["profile"]))
    except KeyError as exc:
        raise BenchmarkError("Publication metadata is missing its campaign or analysis policy") from exc
    metadata, content = _render(snapshots, campaign, spec)
    regenerated = load_json(content["analysis.json"][0])
    if canonical_json(regenerated["analysis"]) != canonical_json(document["analysis"]):
        raise BenchmarkError("Regenerated analysis differs from the archived analysis. Check framework and dependency versions.")
    references = {
        name: ArtifactRef(sha256=sha256(data).hexdigest(), size_bytes=len(data), media_type=media)
        for name, (data, media) in content.items()
    } | snapshot_artifacts(snapshots)
    output_id = f"comparison-{sha256_json({
        'document': metadata, 'artifacts': {name: ref.model_dump(mode='json') for name, ref in references.items()},
    })}"
    result = _materialize(destination, content, references, store, output_id)
    return {
        **result, **verified, "trial_count": len(snapshots), "analysis_matches": True,
        "all_files_byte_identical": references == original.files,
        "changed_rendered_files": sorted(name for name, ref in references.items() if original.files.get(name) != ref),
    }
