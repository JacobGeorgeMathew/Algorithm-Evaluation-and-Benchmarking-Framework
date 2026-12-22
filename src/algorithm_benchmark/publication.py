"""Study context and deterministic vector/PDF publication layout."""

from collections import Counter
import io
from textwrap import wrap


def study_context(snapshots: list[dict], analysis: dict, spec) -> dict:
    first = snapshots[0]["definitions"]
    track = analysis["track"]
    questions = {
        "bbob-counted-box": (
            "How do seeded Random Search and Differential Evolution compare in quality and wall cost under a shared count of objective evaluations?",
            "The restricted BBOB subset contains three functions, two small dimensions and one instance number per function and dimension. Function offsets and scale differ across blocks.",
        ),
        "strip-wall": (
            "How often do the methods deliver independently feasible integer-grid packings and reach the known heights under a shared wall-time limit?",
            "The small fixed-orientation integer-grid anchors favour correctness checks. They give limited information about broader packing scalability.",
        ),
        "panel-wall": (
            "How do constructive placement, CP-SAT and a staged solver hint trade off feasible layouts, terminal distance and full method cost?",
            "Panel component data and clearance rules are synthetic. Terminal Manhattan distance is a placement proxy. Channel routing uses a fixed graph and omits capacities and terminal leads.",
        ),
        "panel-pareto-wall": (
            "Which independently feasible wire-distance and zoning trade-offs are observed under equal wall limits?",
            "Synthetic layouts exercise a bounded formulation. Observed fronts depend on retained candidates. A reference front and physical engineering validation are unavailable.",
        ),
        "panel-channel-wall": (
            "Does feedback from a fixed channel graph improve delivered placement and route outcomes?",
            "Synthetic channels have unlimited capacity and omit terminal leads, bend requirements and shared wire effects. Routing feasibility checks graph reachability.",
        ),
    }
    question, limitation = questions.get(track, (
        "What feasible solutions and resource costs are observed under the registered comparison protocol?",
        "Conclusions depend on the frozen instances, algorithms and resource protocol.",
    ))
    if track == "strip-wall" and analysis["ablations"]:
        question = "What do construction, local search, solver hints and bounded cooperation add to strip-packing quality under one charged wall-time envelope?"
    config = snapshots[0]["configuration"]
    suite = first["suite"]
    campaign = first["campaign"]
    members = { (member["instance_ref"]["id"], member["instance_ref"]["version"]): member for member in suite["members"] }
    cases = {}
    engines = {}
    for record in snapshots:
        definitions = record["definitions"]
        instance = definitions["benchmark_instance"]
        key = instance["id"], instance["version"]
        problem = definitions["problem_definition"]
        cases[key] = {
            "instance": instance["id"], "version": instance["version"], "stratum": members[key]["stratum"],
            "formulation": f'{problem["id"]}@{problem["version"]}',
            "decision_dimensions": instance["complexity"]["decision_variables"],
            "objectives": [f'{entry["key"]} ({entry["sense"]}, {entry["unit"]})' for entry in problem["objectives"]],
            "source": instance["provenance"],
        }
        for attempt in record["attempts"]:
            env = attempt["environment"]
            engines[env["id"]] = env
    budget = config["budget"]
    limit = f'{budget["limit"] / 1e9:g} seconds' if budget["axis"] == "wall_time_ns" else f'{budget["limit"]:,} {budget["axis"].replace("_", " ")}'
    guard = (config.get("controls") or {}).get("runtime_limit_ns")
    if guard is not None:
        limit += f" with a {guard / 1e9:g} s wall guard"
    protocol = (
        f'{len(snapshots)} planned trials, {campaign["replicates"]} repeats per cell, {limit}. '
        f'Split {config["split"]}. Root seed {campaign["root_seed"]}. '
        'Method time covers setup, search, canonical normalization and any work that blocks method progress. '
        'Feasibility and quality use independent audits of timely attempt 1 decisions.'
    )
    statistics = (
        f'Endpoint {spec.endpoint}, {spec.test} procedure, {spec.block_assumption} blocks. '
        f'Run repeats are aggregated within each instance. Intervals use {spec.resamples:,} bootstrap draws '
        f'and {spec.confidence:g} confidence level when estimable. Pair effects use first listed method minus second. '
        'Holm-adjusted p-values are shown when inferential pairwise tests are applicable.'
    )
    return {
        "question": question, "protocol": protocol, "statistics": statistics,
        "suite": f'{suite["id"]}@{suite["version"]}', "benchmark": suite["description"], "instances": list(cases.values()),
        "formulations": sorted({c["formulation"] for c in cases.values()}), "environments": list(engines.values()),
        "metrics": f'Audited objectives and feasibility, elapsed method time, sampled peak RSS and meaningful evaluation counts. '
                   f'Evaluation profile {config["evaluation_profile_ref"]["id"]}@{config["evaluation_profile_ref"]["version"]}.',
        "limitations": [
            limitation, "Runtime and deadline-capped incumbents depend on the host and solver timing.",
            "Quality summaries condition on feasible, timely outputs. Failures and unknown outcomes remain in the feasibility denominator.",
            "Pilot findings have the sampling and dependence limits of their registered instance blocks.",
        ],
    }


def publication_tables(analysis: dict) -> dict[str, list[dict]]:
    methods = [{
        "plot_label": row["plot_label"], "method": row["method"], "planned": row["trials"],
        "feasible": row["feasible"], "unknown": row["unknown"],
        "median_wall_s": row["runtime"]["median"], "median_evaluations": row["evaluations"]["median"],
        "median_peak_rss_bytes": row["memory"]["median"],
    } for row in analysis["methods"]]
    statuses = Counter((r["method"], r["status"]) for r in analysis["rows"])
    return {
        "method_summary": methods, "status_counts": [
            {"method": method, "termination": status, "trials": count} for (method, status), count in sorted(statuses.items())
        ],
        "comparison_effects": analysis["comparisons"]["pairs"],
        **({"omnibus": [analysis["comparisons"]["omnibus"]]} if analysis["comparisons"]["omnibus"] else {}),
        **({"stage_summary": analysis["stage_summary"]} if analysis["stage_summary"] else {}),
    }


def display(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.5g}"
    if isinstance(value, list):
        return ", ".join(map(display, value))
    return str(value)


def publication_pdf(title: str, context: dict, analysis: dict, tables: dict, figures: dict, metadata: dict) -> bytes:
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    target = io.BytesIO()
    paper = (11.69, 8.27)
    ink, muted, accent = "#17252e", "#425765", "#00636b"
    pages = 0
    with matplotlib.rc_context({"pdf.fonttype": 42, "font.family": "DejaVu Sans"}), PdfPages(
        target, metadata={"Title": title, "Creator": "Algorithm Benchmarking", "CreationDate": None, "ModDate": None},
    ) as pdf:
        def page(section):
            nonlocal pages
            pages += 1
            fig = Figure(figsize=paper)
            fig.text(.055, .94, section, size=20, weight="bold", color=ink)
            fig.text(.055, .902, title, size=10, color=accent)
            fig.text(.055, .045, f'Frozen input {metadata["input_sha256"][:16]}', size=8, color=muted)
            fig.text(.94, .045, str(pages), size=8, ha="right", color=muted)
            return fig

        def narrative(section, sections):
            fig = page(section)
            y = .844
            for label, text in sections:
                for line in (label, *wrap(text, width=115, break_on_hyphens=False)):
                    if y < .085:
                        pdf.savefig(fig)
                        fig, y = page(section), .844
                    fig.text(.055, y, line, size=10, weight="bold" if line == label else "normal", color=ink)
                    y -= .027
                y -= .025
            pdf.savefig(fig)

        def table(section, rows, columns):
            if not rows:
                return
            for offset in range(0, len(rows), 16):
                subset = rows[offset:offset + 16]
                fig = page(section)
                axes = fig.add_axes((.052, .11, .896, .735))
                axes.set_axis_off()
                widths = [width for _, _, width in columns]
                cells = [
                    ["\n".join(wrap(display(row.get(key)), width=max(8, int(width * 137)))) for key, _, width in columns]
                    for row in subset
                ]
                body = axes.table(
                    cellText=cells, colLabels=[label for _, label, _ in columns],
                    colWidths=widths, cellLoc="left", colLoc="left", bbox=(0, 1 - .053 * (len(subset) + 1), 1, .053 * (len(subset) + 1)),
                )
                body.auto_set_font_size(False)
                body.set_fontsize(8)
                for (i, _), cell in body.get_celld().items():
                    cell.set_facecolor("#e1f0ef" if i == 0 else "#f2f6f7" if i % 2 == 0 else "white")
                    cell.set_edgecolor("#d4e0e4")
                    cell.set_linewidth(.35)
                    cell.set_text_props(color=ink, weight="bold" if i == 0 else "normal")
                pdf.savefig(fig)

        narrative("Study design", [
            ("Research question", context["question"]), ("Benchmark", f'{context["suite"]}. {context["benchmark"]}'),
            ("Protocol", context["protocol"]), ("Evaluation", context["metrics"]), ("Statistical analysis", context["statistics"]),
            ("Threats to validity", " ".join(context["limitations"])),
        ])
        table("Method outcomes", tables["method_summary"], (
            ("plot_label", "Plot ID", .07), ("method", "Registered method", .34), ("planned", "Planned", .08),
            ("feasible", "Feasible", .08), ("unknown", "Unknown", .10), ("median_wall_s", "Median wall (s)", .14),
            ("median_evaluations", "Median evaluations", .19),
        ))
        narrative("Resolved algorithm configurations", [
            (row["method"], display(row["parameters"])) for row in analysis["methods"]
        ])
        table("Benchmark instances", [
            {**item, "instance": f'{item["instance"]}@{item["version"]}'} for item in context["instances"]
        ], (
            ("instance", "Instance", .33), ("stratum", "Stratum", .17), ("formulation", "Formulation", .24),
            ("objectives", "Objectives", .26),
        ))
        table("Per-instance results", [{
            **row, "median": row["objective"]["median"], "iqr": row["objective"]["iqr"],
            "median_wall_s": row["runtime"]["median"], "median_gap": row["gap"]["median"],
        } for row in analysis["instances"]], (
            ("instance", "Instance", .28), ("method", "Method", .27), ("feasible", "Feasible", .08),
            ("median", "Median", .09), ("iqr", "IQR", .08), ("median_gap", "Gap", .08), ("median_wall_s", "Wall (s)", .12),
        ))
        table("Matched-instance comparison", tables["comparison_effects"], (
            ("methods", "First and second methods", .38), ("blocks", "Blocks", .06), ("effect", "Difference", .10),
            ("interval", "Bootstrap interval", .16), ("status", "Status", .12), ("p_value", "Raw p", .09), ("holm_p_value", "Holm p", .09),
        ))
        if analysis["comparisons"]["omnibus"]:
            narrative("Omnibus result", [(key, display(value)) for key, value in analysis["comparisons"]["omnibus"].items()])
        table("Prespecified hybrid ablations", analysis["ablations"], (
            ("contrast", "Contrast", .27), ("design", "Design", .15), ("matched_instance_blocks", "Blocks", .07),
            ("matched_prefixes", "Prefixes", .08), ("variant_minus_baseline", "Difference", .14),
            ("confidence_interval", "Bootstrap interval", .19),
        ))
        for figure in figures.values():
            pdf.savefig(figure)
    return target.getvalue()
