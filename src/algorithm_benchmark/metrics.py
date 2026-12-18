"""Independent fixed-budget metrics over immutable configuration and audited CSM data."""

from collections import defaultdict
from math import dist, isfinite
from statistics import mean
from typing import Iterable

from .errors import BenchmarkError


def _prefix(record, axis):
    return record.get("elapsed_ns" if axis == "wall_time_ns" else axis)


def _audited_front(feasible, specification):
    keys = [objective["key"] for objective in specification]
    senses = [1 if objective["sense"] == "min" else -1 for objective in specification]
    vectors = {}
    for _, _, result, solution_id in sorted(feasible, key=lambda item: (item[0], item[1], item[3])):
        values = {value["key"]: value["value"] for value in result["objectives"]}
        if values.keys() == set(keys):
            vector = tuple(values[key] * sense for key, sense in zip(keys, senses))
            vectors.setdefault(vector, {
                "solution_id": solution_id, "objectives": values, "measurements": result.get("measurements", {}),
            })
    return [vectors[point] for point in sorted(vectors) if not any(
        other != point and all(a <= b for a, b in zip(other, point)) for other in vectors
    )]


def measure_trial(snapshot: dict, target: float | None = None) -> dict:
    config = snapshot["configuration"]
    instance = snapshot["definitions"]["benchmark_instance"]
    definition = snapshot["definitions"]["problem_definition"]
    specification = definition["objectives"]
    objective = specification[0] if len(specification) == 1 else None
    axis, limit = config["budget"]["axis"], config["budget"]["limit"]
    wall_guard = (config.get("controls") or {}).get("runtime_limit_ns")
    # Primary analysis uses the first planned attempt, preserving retry provenance in the snapshot.
    recorded = snapshot["attempts"][0] if snapshot["attempts"] else None
    attempt = recorded["attempt"] if recorded else {}
    audit_complete = attempt.get("audit_state") == "complete"
    run_csm = recorded["csm"] if recorded else {"candidates": [], "audits": []}
    candidates = {item["solution_id"]: item for item in run_csm["candidates"]}
    feasible = []
    unknown_candidate = False
    observed_violations = defaultdict(list)
    for audit in run_csm["audits"] if audit_complete else ():
        solution = candidates[audit["solution_id"]]
        available = solution["available_at"]
        cost = _prefix(available, axis)
        if cost is None or cost > limit or (wall_guard is not None and available["elapsed_ns"] > wall_guard):
            continue
        result = audit["result"]
        unknown_candidate |= result["feasibility"] == "unknown"
        for constraint in result["constraint_results"]:
            if constraint["violation"] is not None:
                observed_violations[constraint["key"]].append(constraint["violation"])
        if result["feasibility"] == "feasible":
            feasible.append((cost, available["elapsed_ns"], result, audit["solution_id"]))

    feasibility = "feasible" if feasible else "infeasible"
    if not feasible and (
        not audit_complete or unknown_candidate or attempt.get("termination_reason") in ("worker_lost", "error", "cancelled")
    ):
        feasibility = "unknown"
    direction = -1 if objective and objective["sense"] == "max" else 1
    points = []
    for cost, time, result, solution_id in feasible:
        for value in result["objectives"]:
            if objective and value["key"] == objective["key"]:
                points.append((cost, time, value["value"], solution_id))
    trace = []
    best = None
    for cost, _, value, solution_id in sorted(points):
        if best is None or direction * value < direction * best:
            best = value
            point = {"cost": cost, "value": value, "solution_id": solution_id}
            if trace and trace[-1]["cost"] == cost:
                trace[-1] = point
            else:
                trace.append(point)
    usage = attempt.get("budget_used", {})
    elapsed = usage.get("wall_time_ns")
    consumed = usage.get(axis)
    status = attempt.get("termination_reason") or attempt.get("execution_state") or "unlaunched"
    hit = None
    if target is not None:
        hit = next((point["cost"] for point in trace if direction * point["value"] <= direction * target), None)
    target_outcome = None
    if target is not None:
        if hit is not None:
            exact = axis == "objective_evaluations" and (config.get("controls") or {}).get("record_checkpoints")
            prior = max((point["cost"] for point in trace if point["cost"] < hit), default=0)
            target_outcome = {
                "status": "observed" if exact else "interval_censored",
                "first_observed": hit, "lower": None if exact else prior, "upper": hit,
            }
        elif (
            consumed is not None and consumed >= limit and status in ("completed", "time_limit", "budget_exhausted")
            and audit_complete and not unknown_candidate
        ):
            target_outcome = {"status": "right_censored", "lower": limit}
        else:
            reason = "audit_unavailable" if not audit_complete else "unknown_candidate" if unknown_candidate else status
            target_outcome = {"status": "missing", "reason": reason}
    data = instance["input"]
    selected = trace[-1]["solution_id"] if trace else None
    problem_metrics = next((result.get("measurements", {}) for _, _, result, solution_id in feasible if solution_id == selected), {})
    front = [] if objective else _audited_front(feasible, specification)
    if definition["id"] == "rectangular_strip_integer" and best is not None and data["kind"] == "inline":
        packed = sum(item["w"] * item["h"] for item in data["value"]["items"])
        envelope = best * data["value"]["width"]
        problem_metrics = {"packing_density": packed / envelope, "unused_area_cells2": envelope - packed}
    gap = next((
        direction * (best - ref["value"]["value"]) for ref in instance["references"]
        if best is not None and objective and ref["objective_key"] == objective["key"] and ref["kind"] == "proven_optimum"
        and ref["value"]["kind"] == "inline" and isinstance(ref["value"]["value"], (int, float))
    ), None)
    return {
        "experiment_id": config["experiment_id"], "run_id": attempt.get("run_id"), "status": status,
        "algorithm": config["method"]["id"], "algorithm_version": config["method"]["version"],
        "parameters": config["parameters"], "instance": instance["id"], "instance_version": instance["version"],
        "complexity": instance["complexity"], "replicate": config["replicate_index"], "seed": config["seed"],
        "objective": best, "objective_unit": None if objective is None else objective["unit"], "gap": gap,
        "elapsed_seconds": None if elapsed is None else elapsed / 1e9, "evaluations": usage.get("objective_evaluations"),
        "peak_rss_bytes": attempt.get("diagnostics", {}).get("sampled_peak_rss_bytes"),
        "budget_fraction": None if consumed is None else consumed / limit, "axis": axis,
        "budget": limit, "feasibility": feasibility, "target": target, "target_outcome": target_outcome,
        "trace": trace, "constraint_violations": {key: min(values) for key, values in observed_violations.items()},
        "problem_metrics": problem_metrics, "diagnostics": attempt.get("diagnostics", {}),
        **({"pareto_front": front, "objective_definitions": specification} if objective is None else {}),
    }


def pareto_indicators(
    points: Iterable[tuple[float, ...]], reference_point: tuple[float, ...],
    reference_front: Iterable[tuple[float, ...]] = (),
) -> dict:
    """Compute indicators on explicitly normalized minimization vectors."""
    candidates, reference = set(points), tuple(reference_front)
    dimensions = len(reference_point)
    if dimensions < 2 or any(len(x) != dimensions or not all(map(isfinite, x)) for x in (*candidates, *reference, reference_point)):
        raise BenchmarkError("Pareto indicators require finite, matching objective vectors")
    front = sorted(
        x for x in candidates if not any(y != x and all(a <= b for a, b in zip(y, x)) for y in candidates)
    )
    hypervolume = None
    if dimensions == 2:
        hypervolume = 0.0
        previous = reference_point[1]
        for x, y in front:
            if x < reference_point[0] and y < previous:
                hypervolume += (reference_point[0] - x) * (previous - y)
                previous = y
    igd = igd_plus = epsilon = None
    if reference and front:
        igd = mean(min(dist(x, r) for x in front) for r in reference)
        igd_plus = mean(min(sum(max(0, a - b) ** 2 for a, b in zip(x, r)) ** 0.5 for x in front) for r in reference)
        epsilon = max(min(max(a - b for a, b in zip(x, r)) for x in front) for r in reference)
    return {
        "front": front, "hypervolume": hypervolume, "igd": igd, "igd_plus": igd_plus, "epsilon": epsilon,
        "extent": [max(column) - min(column) for column in zip(*front)] if front else None,
    }
