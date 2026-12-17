import pytest

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.metrics import measure_trial, pareto_indicators
from algorithm_benchmark.statistics import ComparisonSpec, describe, holm, independent_kruskal, summarize_pairs


def snapshot():
    return {
        "configuration": {
            "experiment_id": "exp", "method": {"id": "sample", "version": "1"}, "parameters": {},
            "replicate_index": 0, "seed": {"root_decimal": "4"},
            "budget": {"axis": "objective_evaluations", "limit": 10}, "controls": {"record_checkpoints": True},
        },
        "definitions": {
            "benchmark_instance": {
                "id": "case", "version": "1", "complexity": {"decision_variables": 2}, "input": {"kind": "inline"},
                "references": [{"objective_key": "f", "kind": "proven_optimum", "value": {"kind": "inline", "value": 4}}],
            },
            "problem_definition": {"id": "example", "objectives": [{"key": "f", "unit": "u", "sense": "min"}]},
        },
        "attempts": [],
    }


def attempt(id, value, feasibility="feasible"):
    return {
        "attempt": {"run_id": id, "audit_state": "complete", "termination_reason": "budget_exhausted",
                    "budget_used": {"objective_evaluations": 10, "wall_time_ns": 500000000},
                    "diagnostics": {"sampled_peak_rss_bytes": 1024}},
        "csm": {
            "candidates": [{"solution_id": id, "available_at": {"elapsed_ns": 20, "objective_evaluations": 3}}],
            "audits": [{"solution_id": id, "result": {"feasibility": feasibility, "constraint_results": [],
                       "objectives": [{"key": "f", "unit": "u", "value": value}]}}],
        },
    }


def test_fixed_budget_metrics_use_first_attempt_and_audited_objective():
    data = snapshot()
    initial, retry = attempt("a", 5), attempt("b", 4)
    data["attempts"] = [initial, retry]
    result = measure_trial(data, target=5)
    assert result["objective"] == 5
    assert result["gap"] == 1
    assert result["elapsed_seconds"] == 0.5
    assert result["evaluations"] == 10 and result["budget_fraction"] == 1
    assert result["peak_rss_bytes"] == 1024
    assert result["target_outcome"]["status"] == "observed"
    assert result["target_outcome"]["first_observed"] == 3
    assert measure_trial(data, 4)["target_outcome"] == {"status": "right_censored", "lower": 10}


def test_unknown_and_post_cutoff_candidates_remain_visible():
    data = snapshot()
    assert measure_trial(data)["feasibility"] == "unknown"
    first = attempt("a", 4)
    first["csm"]["candidates"][0]["available_at"]["objective_evaluations"] = 11
    data["attempts"] = [first]
    assert measure_trial(data)["objective"] is None
    first["attempt"]["audit_state"] = "error"
    assert measure_trial(data)["feasibility"] == "unknown"
    assert measure_trial(data, 4)["target_outcome"]["status"] == "missing"


def test_indicators_on_known_front():
    result = pareto_indicators([(1, 3), (2, 2), (3, 1), (3, 3)], (4, 4), [(1, 3), (2, 2), (3, 1)])
    assert result["front"] == [(1, 3), (2, 2), (3, 1)]
    assert result["hypervolume"] == 6
    assert result["igd"] == result["igd_plus"] == result["epsilon"] == 0
    assert result["extent"] == [2, 2]
    assert pareto_indicators([], (4, 4))["hypervolume"] == 0
    with pytest.raises(BenchmarkError):
        pareto_indicators([(1,)], (4, 4))


def test_known_descriptives_holm_and_fixed_suite_bootstrap():
    assert describe([1, 2, 3]) == {"n": 3, "mean": 2, "median": 2, "sd": 1, "iqr": 1, "min": 1, "max": 3}
    assert holm([.03, .01, .04]) == pytest.approx([.06, .03, .06])
    cells = {"a": {"i1": [1, 1], "i2": [4, 4], "i3": []},
             "b": {"i1": [0, 0], "i2": [2, 2], "i3": [5]}}
    pair, = summarize_pairs(cells, ComparisonSpec(resamples=100))["pairs"]
    assert pair["effect"] == 1.5 and pair["interval"] == [1.5, 1.5]
    assert pair["blocks"] == 2 and pair["excluded"] == 1
    assert pair["p_value"] is None


def test_deliberate_inferential_tests_and_effect_sizes():
    pytest.importorskip("scipy")
    one = {str(i): [i + 1] for i in range(6)}
    two = {str(i): [0] for i in range(6)}
    spec = ComparisonSpec(test="wilcoxon", block_assumption="independent_instances",
                          difference_assumption="symmetric", resamples=100)
    pair, = summarize_pairs({"a": one, "b": two}, spec)["pairs"]
    assert pair["p_value"] == pytest.approx(.03125)
    assert pair["rank_biserial"] == 1
    assert independent_kruskal({"a": [0] * 5, "b": [1] * 5}, independent=True)["cliffs_delta"] == {"a minus b": -1}
    with pytest.raises(ValueError):
        ComparisonSpec(test="paired_t")
    with pytest.raises(BenchmarkError):
        independent_kruskal({"a": [0] * 5, "b": [1] * 5}, independent=False)


def test_paired_t_and_friedman_are_opt_in():
    pytest.importorskip("scipy")
    groups = {
        "a": {str(i): [1 + i] for i in range(5)},
        "b": {str(i): [0] for i in range(5)},
        "c": {str(i): [10 + i] for i in range(5)},
    }
    spec = ComparisonSpec(test="paired_t", block_assumption="independent_instances",
                          difference_assumption="approximately_normal", resamples=100)
    results = summarize_pairs({key: groups[key] for key in ("a", "b")}, spec)["pairs"]
    assert results[0]["p_value"] == pytest.approx(.01323559956368)
    assert results[0]["standardized_paired_dz"] == pytest.approx(3 / (2.5 ** .5))
    spec = ComparisonSpec(test="friedman", block_assumption="independent_instances", resamples=100)
    result = summarize_pairs(groups, spec)["omnibus"]
    assert result["blocks"] == 5 and result["kendall_w"] == 1
