"""Offline stage attribution and paired ablation panels from canonical snapshots."""

from collections import defaultdict

from .errors import BenchmarkError
from .statistics import ComparisonSpec, describe, summarize_pairs


def _audited(record):
    return {audit["solution_id"]: audit["result"] for audit in record["csm"]["audits"]}


def _stage_rows(snapshot, row):
    if not snapshot["attempts"]:
        return []
    record = snapshot["attempts"][0]
    audits = _audited(record) if record["attempt"]["audit_state"] == "complete" else {}
    solutions = {candidate["solution_id"]: candidate for candidate in record["csm"]["candidates"]}
    sense = snapshot["definitions"]["problem_definition"]["objectives"][0]["sense"]
    exchanges = defaultdict(list)
    for handoff in record.get("exchanges", []):
        exchanges[handoff["target_stage_execution_id"]].append(handoff)

    def value(audit):
        return audit["objectives"][0]["value"] if audit.get("feasibility") == "feasible" and audit["objectives"] else None

    values = []
    for stage in record.get("stages", []):
        output_id = stage["output_solution_id"]
        issued = audits.get(output_id, {})
        received = [audits[id] for id in stage["input_solution_ids"] if id in audits]
        before = [v for a in received if (v := value(a)) is not None]
        after = value(issued)
        before_best = (min if sense == "min" else max)(before) if before else None
        output = solutions.get(output_id, {}).get("decisions")
        timing = stage["ended_ns"]
        values.append({
            "method": row["method"], "instance": row["instance"], "replicate": row["replicate"],
            "run_id": row["run_id"], "stage": stage["stage_id"], "ordinal": stage["ordinal"],
            "execution_id": stage["execution_id"], "parent_id": stage["parent_id"], "status": stage["status"],
            "lease_ns": stage["lease_ns"], "start_ns": stage["started_ns"], "end_ns": timing,
            "inclusive_ns": None if timing is None else timing - stage["started_ns"],
            "exclusive_ns": stage["exclusive_ns"],
            "handoff_ns": sum(handoff["transform_ns"] for handoff in exchanges[stage["execution_id"]]),
            "seed": stage["seed"], "input_feasibility": [a["feasibility"] for a in received],
            "input_objective": before_best, "output_feasibility": issued.get("feasibility"), "output_objective": after,
            "objective_change": None if before_best is None or after is None else after - before_best,
            "output_sha256": output["artifact"]["sha256"] if output and output["kind"] == "artifact" else None,
            "details": stage["details"], "diagnostics": stage["diagnostics"],
        })
    return values


def hybrid_panels(snapshots, rows, spec: ComparisonSpec) -> dict:
    contrasts = snapshots[0]["definitions"]["campaign"].get("ablations", [])
    by_arm = defaultdict(dict)
    by_prefix = {}
    stages = []
    def variant_key(reference):
        return reference["kind"], reference["id"], reference["version"]

    for snapshot, row in zip(snapshots, rows, strict=True):
        method = snapshot["configuration"]["method"]
        arm = variant_key(method)
        block = (row["instance"], row["replicate"])
        by_arm[arm].setdefault(block, []).append(row)
        trial_stages = _stage_rows(snapshot, row)
        stages.extend(trial_stages)
        for stage in trial_stages:
            by_prefix.setdefault((row["experiment_id"], stage["stage"]), []).append(stage)

    def endpoint(row):
        return float(row["feasibility"] == "feasible") if spec.endpoint == "feasible" else row[spec.endpoint]

    contrasts_report = []
    for contrast in contrasts:
        base = by_arm[variant_key(contrast["baseline"])]
        variant = by_arm[variant_key(contrast["variant"])]
        groups: dict[str, dict[str, list[float]]] = {"0-variant": {}, "1-baseline": {}}
        matched = different = unavailable = 0
        for block in sorted(base.keys() | variant.keys()):
            a, b = base.get(block, []), variant.get(block, [])
            if len(a) > 1 or len(b) > 1:
                raise BenchmarkError("Ablation arms must select one resolved parameter profile per method")
            ai = endpoint(a[0]) if a else None
            bi = endpoint(b[0]) if b else None
            instance = block[0]
            left = groups["1-baseline"].setdefault(instance, [])
            right = groups["0-variant"].setdefault(instance, [])
            if contrast["design"] == "matched_prefix":
                if a and b:
                    prefix = contrast["prefix_stage"]
                    p, q = [by_prefix.get((row["experiment_id"], prefix), []) for row in (a[0], b[0])]
                    if len(p) == len(q) == 1 and p[0]["output_sha256"] and q[0]["output_sha256"]:
                        if p[0]["output_sha256"] != q[0]["output_sha256"]:
                            different += 1
                            continue
                        matched += 1
                    else:
                        unavailable += 1
                        continue
                else:
                    unavailable += 1
                    continue
                if ai is not None and bi is not None:
                    right.append(bi - ai)
                    left.append(0.0)
            else:
                if ai is not None:
                    left.append(ai)
                if bi is not None:
                    right.append(bi)
        # The ordinary report controls its own multiplicity family. Ablations are
        # prespecified descriptive contrasts, including paired-prefix resampling.
        policy = spec.model_copy(update={"test": "descriptive"})
        comparison, = summarize_pairs(groups, policy)["pairs"]
        contrasts_report.append({
            "contrast": contrast["name"], "design": contrast["design"], "baseline": contrast["baseline"]["id"],
            "variant": contrast["variant"]["id"], "matched_prefixes": matched,
            "different_prefixes": different, "unavailable_prefixes": unavailable,
            "status": comparison["status"], "matched_instance_blocks": comparison["blocks"], "excluded": comparison["excluded"],
            "variant_minus_baseline": comparison.get("effect"), "confidence_interval": comparison.get("interval"),
        })
    stage_groups = defaultdict(list)
    for row in stages:
        stage_groups[row["method"], row["stage"]].append(row)
    summary = [{
        "method": method, "stage": stage, "invocations": len(values),
        "completed": sum(v["status"] == "completed" for v in values),
        "output_feasible": sum(v["output_feasibility"] == "feasible" for v in values),
        "exclusive_ms": describe([v["exclusive_ns"] / 1e6 for v in values if v["exclusive_ns"] is not None]),
        "after_minus_before": describe([v["objective_change"] for v in values if v["objective_change"] is not None]),
    } for (method, stage), values in sorted(stage_groups.items())]
    return {"stages": stages, "stage_summary": summary, "ablations": contrasts_report}
