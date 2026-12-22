"""Explicit analysis choices for matched instance blocks and independent groups."""

from itertools import combinations
from math import isfinite
from random import Random
from statistics import mean, median, stdev
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .errors import BenchmarkError
from .models.common import Model, SeedDecimal


class ComparisonSpec(Model):
    endpoint: Literal["objective", "gap", "elapsed_seconds", "feasible", "evaluations", "hypervolume"] = "objective"
    test: Literal["descriptive", "paired_t", "wilcoxon", "friedman"] = "descriptive"
    block_assumption: Literal["fixed_suite", "independent_instances"] = "fixed_suite"
    difference_assumption: Literal["unspecified", "approximately_normal", "symmetric"] = "unspecified"
    confidence: Annotated[float, Field(gt=0, lt=1)] = 0.95
    resamples: Annotated[int, Field(ge=100, le=100000)] = 2000
    seed: SeedDecimal = "24"
    minimum_effect: Annotated[float, Field(ge=0)] | None = None
    targets: dict[str, float] = Field(default_factory=dict)
    pareto_scales: dict[str, tuple[float, float]] = Field(default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def assumptions(self) -> Self:
        if any(any(value <= 0 for value in scale) for scale in self.pareto_scales.values()):
            raise ValueError("Pareto scales must be strictly positive")
        if self.endpoint == "hypervolume" and not self.pareto_scales:
            raise ValueError("Hypervolume comparisons require prespecified instance scales")
        if self.test != "descriptive" and self.block_assumption != "independent_instances":
            raise ValueError("Inferential tests require explicitly declared independent instance blocks")
        if self.test == "paired_t" and self.difference_assumption != "approximately_normal":
            raise ValueError("Paired t inference requires an approximately normal difference model")
        if self.test == "wilcoxon" and self.difference_assumption != "symmetric":
            raise ValueError("Signed-rank inference requires symmetric differences")
        return self


def percent(values: list[float], p: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    lo = int(position)
    return ordered[lo] + (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo]) * (position - lo)


def describe(values: list[float]) -> dict:
    published = {
        "n": len(values), "mean": None, "median": None, "sd": None, "iqr": None, "min": None, "max": None,
    }
    if values:
        published.update(
            mean=mean(values), median=median(values), sd=stdev(values) if len(values) > 1 else None,
            iqr=percent(values, .75) - percent(values, .25), min=min(values), max=max(values),
        )
    return published


def holm(p_values: list[float]) -> list[float]:
    result = [0.0] * len(p_values)
    floor = 0.0
    for order, index in enumerate(sorted(range(len(p_values)), key=p_values.__getitem__)):
        floor = min(1.0, max(floor, (len(p_values) - order) * p_values[index]))
        result[index] = floor
    return result


def summarize_pairs(groups: dict[str, dict[str, list[float]]], spec: ComparisonSpec) -> dict:
    """Each cell holds independent repeats. Pair aggregate values at the instance level."""
    methods = sorted(groups)
    if spec.test in ("paired_t", "wilcoxon") and len(methods) < 2:
        raise BenchmarkError("A paired comparison requires two or more methods")
    if spec.test == "friedman" and len(methods) < 3:
        raise BenchmarkError("Friedman analysis requires at least three methods")
    all_blocks = set().union(*(cells.keys() for cells in groups.values()))
    complete = sorted(block for block in all_blocks if all(groups[m].get(block) for m in methods))
    comparisons = []
    for i, (left, right) in enumerate(combinations(methods, 2)):
        shared = complete if spec.test == "friedman" else sorted(
            block for block in all_blocks if groups[left].get(block) and groups[right].get(block)
        )
        if not shared:
            comparisons.append({"methods": [left, right], "blocks": 0, "excluded": len(all_blocks),
                                "status": "insufficient_overlap", "p_value": None})
            continue
        a, b = [groups[left][block] for block in shared], [groups[right][block] for block in shared]
        aggregate = mean if spec.endpoint == "feasible" else median
        differences = [aggregate(x) - aggregate(y) for x, y in zip(a, b)]
        interval = _paired_bootstrap(a, b, aggregate, spec, int(spec.seed) + i)
        result = {
            "methods": [left, right], "blocks": len(shared), "excluded": len(all_blocks) - len(shared),
            "excluded_instances": sorted(all_blocks - set(shared)), "status": "descriptive",
            "effect": mean(differences), "median_difference": median(differences), "interval": interval,
            "p_value": None, "practical_threshold": spec.minimum_effect,
        }
        if spec.test in ("paired_t", "wilcoxon") or (spec.test == "friedman" and spec.difference_assumption == "symmetric"):
            result.update(_paired_test(differences, "paired_t" if spec.test == "paired_t" else "wilcoxon", int(spec.seed)))
        comparisons.append(result)
    corrected = [result for result in comparisons if result["p_value"] is not None]
    for result, adjusted in zip(corrected, holm([entry["p_value"] for entry in corrected])):
        result["holm_p_value"] = adjusted
    aggregate = mean if spec.endpoint == "feasible" else median
    omnibus = _friedman([[aggregate(groups[m][key]) for key in complete] for m in methods], int(spec.seed)) if spec.test == "friedman" else None
    return {"pairs": comparisons, "omnibus": omnibus, "policy": spec.model_dump(mode="json")}


def _paired_bootstrap(left, right, aggregate, spec, seed):
    if (len(left) < 2 or spec.block_assumption == "fixed_suite") and all(len(cell) < 2 for cell in (*left, *right)):
        return None
    rng = Random(seed)
    units = list(range(len(left)))
    draws = []
    for _ in range(spec.resamples):
        selection = rng.choices(units, k=len(units)) if spec.block_assumption == "independent_instances" else units
        draws.append(mean(
            aggregate(rng.choices(left[i], k=len(left[i]))) - aggregate(rng.choices(right[i], k=len(right[i])))
            for i in selection
        ))
    tail = (1 - spec.confidence) / 2
    return [percent(draws, tail), percent(draws, 1 - tail)]


def _scipy():
    try:
        from scipy import stats
    except ImportError as exc:
        raise BenchmarkError("Inferential tests require the analysis extra") from exc
    return stats


def _paired_test(differences, test, seed) -> dict:
    if len(differences) < 3:
        return {"status": "insufficient_blocks", "p_value": None}
    stats = _scipy()
    if test == "paired_t":
        sd = stdev(differences)
        if not sd:
            return {"status": "zero_variance", "p_value": None}
        result = stats.ttest_1samp(differences, 0.0)
        return {"status": "complete", "p_value": float(result.pvalue), "standardized_paired_dz": mean(differences) / sd}
    nonzero = [value for value in differences if value != 0]
    if not nonzero:
        return {"status": "all_ties", "p_value": 1.0, "rank_biserial": 0.0}
    ranks = stats.rankdata([abs(value) for value in nonzero])
    effect = sum(float(rank) * (1 if value > 0 else -1) for rank, value in zip(ranks, nonzero)) / sum(ranks)
    method = stats.PermutationMethod(n_resamples=9999, rng=seed)
    result = stats.wilcoxon(nonzero, method=method)
    return {"status": "complete", "p_value": float(result.pvalue), "rank_biserial": float(effect)}


def _friedman(columns, seed) -> dict:
    blocks = len(columns[0])
    if blocks < 3:
        return {"status": "insufficient_complete_blocks", "blocks": blocks}
    stats = _scipy()
    import numpy as np
    ranks = np.array([stats.rankdata(row) for row in zip(*columns)])
    if all(np.all(row == row[0]) for row in ranks):
        return {"status": "all_ties", "blocks": blocks, "p_value": 1.0, "kendall_w": 0.0}
    observed = float(stats.friedmanchisquare(*columns).statistic)
    score = float(sum(ranks.sum(axis=0)**2))
    rng = np.random.default_rng(seed)
    exceed = 1
    for _ in range(9999):
        shuffled = rng.permuted(ranks, axis=1)
        exceed += float(sum(shuffled.sum(axis=0)**2)) >= score - 1e-12
    return {"status": "complete", "blocks": blocks, "p_value": exceed / 10000,
            "statistic": observed, "kendall_w": observed / (blocks * (len(columns) - 1))}


def assumption_diagnostic(test: Literal["shapiro", "levene"], *samples: list[float]) -> dict:
    stats = _scipy()
    if test == "shapiro" and len(samples) == 1 and 3 <= len(samples[0]) <= 5000 and len(set(samples[0])) > 1:
        result = stats.shapiro(samples[0])
    elif test == "levene" and len(samples) >= 2 and all(len(sample) >= 2 for sample in samples):
        result = stats.levene(*samples, center="median")
    else:
        raise BenchmarkError("Sample shape or variability does not support the selected diagnostic")
    statistic, p = float(result.statistic), float(result.pvalue)
    return {"statistic": statistic if isfinite(statistic) else None, "p_value": p if isfinite(p) else None}


def independent_kruskal(groups: dict[str, list[float]], *, independent: bool) -> dict:
    if not independent or len(groups) < 2 or any(len(group) < 5 for group in groups.values()):
        raise BenchmarkError("Kruskal–Wallis requires declared independent groups and at least five observations per group")
    stats = _scipy()
    if len({value for group in groups.values() for value in group}) == 1:
        return {"p_value": 1.0, "statistic": 0.0, "cliffs_delta": {}}
    result = stats.kruskal(*groups.values())
    effects = {
        f"{a} minus {b}": mean((x > y) - (x < y) for x in groups[a] for y in groups[b])
        for a, b in combinations(sorted(groups), 2)
    }
    return {"p_value": float(result.pvalue), "statistic": float(result.statistic), "cliffs_delta": effects}
