import json

import pytest
from pydantic import ValidationError

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.models.common import Ref, ResourcePrefix
from algorithm_benchmark.models.experiment import Campaign
from algorithm_benchmark.models.measurement import MetricValue
from algorithm_benchmark.models.method import PipelineVersion
from algorithm_benchmark.models.problem import CPM, VariableSpec
from algorithm_benchmark.models.solution import (
    CSM, CandidateBatch, ConstraintResult, Solution, SolutionSet, ValidationResult,
)
from algorithm_benchmark.serialization import canonical_json, decode_model, load_json, sha256_json


@pytest.fixture
def problem(catalog):
    return catalog.resolve(Ref(id="fixture-box-2", version="1"))


@pytest.fixture
def candidate(problem):
    return Solution(
        solution_id="candidate-a", run_id="run-a", class_ref=problem.problem_class.ref,
        definition_ref=problem.problem_definition.ref, instance_ref=problem.instance.ref,
        decision_schema_ref=problem.problem_definition.decision_schema_ref,
        decisions={"kind": "inline", "value": {"x": [0.0, 0.0], "unit": "dimensionless"}},
        available_at=ResourcePrefix(elapsed_ns=10, objective_evaluations=0),
    )


def test_canonical_numeric_unicode_and_hash_golden():
    sample = {"z": [3, -0.0, True], "a": {"name": "µ", "n": 1.25}}
    assert canonical_json(sample) == '{"a":{"n":1.25,"name":"µ"},"z":[3,0.0,true]}'.encode()
    assert sha256_json(sample) == "8c55d184e6bd75bee9eedda8db26437ac471f704e21192ffb97261bb587169c2"
    assert canonical_json({"value": 1}) != canonical_json({"value": 1.0})
    assert canonical_json({"list": [1, 2]}) != canonical_json({"list": [2, 1]})


@pytest.mark.parametrize("data", [
    b'{"top":{"x":1,"x":2}}', b'{"n": NaN}', b'{"n": Infinity}', b'{"n": 1e999}',
    b'{"n": -Infinity}', b'"\\ud800"', b'"\xff"', b'{"trailing": 1} text',
    b'\xef\xbb\xbf{}', b'[1,]',
])
def test_strict_json_rejects_ambiguous_or_invalid_content(data):
    with pytest.raises(BenchmarkError):
        load_json(data)


def test_version_is_explicit_at_serialized_boundary(campaign):
    value = campaign.model_dump(mode="json")
    value.pop("schema_version")
    with pytest.raises(BenchmarkError, match="requires schema_version"):
        decode_model(Campaign, canonical_json(value))
    value["schema_version"] = "9.0"
    with pytest.raises(ValidationError, match="schema_version"):
        decode_model(Campaign, canonical_json(value))


def test_cpm_and_csm_canonical_round_trip(problem, candidate):
    csm = CSM(
        run_id=candidate.run_id, candidates=(candidate,), sets=(SolutionSet(
            set_id="final-a", run_id=candidate.run_id, role="final",
            solution_ids=(candidate.solution_id,), checkpoint=candidate.available_at,
        ),),
    )
    for model in (problem, csm):
        exported = canonical_json(model)
        decoded = decode_model(type(model), exported)
        assert decoded == model
        assert canonical_json(decoded) == exported
        assert json.loads(exported)["schema_version"] == "1.0"


@pytest.mark.parametrize(("section", "key", "value", "message"), [
    ("instance", "definition_ref", {"id": "missing", "version": "1"}, "different formulation"),
    ("instance", "complexity", {"objectives": 2}, "objective count"),
    ("problem_definition", "class_ref", {"id": "foreign", "version": "1"}, "different class"),
    ("problem_definition", "objectives", [], "at least 1"),
])
def test_cpm_rejects_invalid_relationships(problem, section, key, value, message):
    body = problem.model_dump(mode="json")
    body[section][key] = value
    with pytest.raises(ValidationError, match=message):
        decode_model(CPM, canonical_json(body))


@pytest.mark.parametrize("fields", [
    {"domain": "real", "lower": 4, "upper": 3},
    {"domain": "integer", "lower": 0.5},
    {"domain": "binary", "upper": 2},
    {"domain": "permutation", "choices": ("x", "x")},
    {"domain": "real", "choices": ("x",)},
    {"domain": "real", "size": 2, "repeat_over": "items"},
])
def test_variable_domain_validation(fields):
    with pytest.raises(ValidationError):
        VariableSpec(key="v", **fields)


def test_csm_rejects_foreign_duplicate_and_missing_members(candidate):
    group = SolutionSet(
        set_id="final-a", run_id="other-run", role="final",
        solution_ids=(candidate.solution_id,), checkpoint=candidate.available_at,
    )
    with pytest.raises(ValidationError, match="belong to their run"):
        CSM(run_id=candidate.run_id, candidates=(candidate,), sets=(group,))
    group = group.model_copy(update={"run_id": candidate.run_id, "solution_ids": ("missing",)})
    with pytest.raises(ValidationError, match="missing candidate"):
        CSM(run_id=candidate.run_id, candidates=(candidate,), sets=(group,))
    with pytest.raises(ValidationError, match="must be unique"):
        CSM(run_id=candidate.run_id, candidates=(candidate, candidate))


def test_checkpoint_cannot_precede_its_candidate(candidate):
    group = SolutionSet(
        set_id="early", run_id=candidate.run_id, role="final",
        solution_ids=(candidate.solution_id,), checkpoint=ResourcePrefix(elapsed_ns=9),
    )
    with pytest.raises(ValidationError, match="precedes"):
        CandidateBatch(candidates=(candidate,), sets=(group,))


def test_hard_constraints_cannot_be_masked_by_good_objective():
    result = ConstraintResult(key="box", outcome="violated", violation=1.0, unit="dimensionless")
    with pytest.raises(ValidationError, match="feasibility disagrees"):
        ValidationResult(feasibility="feasible", constraint_results=(result,))
    assert ValidationResult(feasibility="infeasible", constraint_results=(result,)).feasibility == "infeasible"
    with pytest.raises(ValidationError, match="require evidence"):
        ConstraintResult(key="box", outcome="unknown", violation=None, unit="dimensionless")


def test_pipeline_has_versioned_ports_and_order():
    data = {
        "schema_version": "1.0", "id": "fixture-hybrid", "version": "1", "scheduler": "sequential",
        "stages": [
            {"id": "a", "algorithm_ref": {"id": "fixture", "version": "1"}, "outputs": ["candidate"]},
            {"id": "b", "algorithm_ref": {"id": "fixture", "version": "1"}, "inputs": ["hint"]},
        ],
        "edges": [
            {"from_stage": "a", "from_port": "candidate", "to_stage": "b", "to_port": "hint",
             "transform_ref": {"id": "fixture-transfer", "version": "1"}},
        ],
        "allocation": {}, "failure_policy": "retain-checkpoint",
        "selection_policy_ref": {"id": "fixture-select", "version": "1"},
        "retention_policy_ref": {"id": "fixture-retain", "version": "1"},
    }
    assert decode_model(PipelineVersion, canonical_json(data)).stages[0].id == "a"
    data["stages"].reverse()
    with pytest.raises(ValidationError, match="topological"):
        decode_model(PipelineVersion, canonical_json(data))


def test_censored_metric_has_bounds_and_no_observed_value():
    fields = {
        "metric_ref": Ref(id="first-target", version="1"),
        "assessment_id": "audit", "scope": "run", "target_id": "run-a", "status": "censored",
        "unit": "ns", "reason": "target not reached",
        "censoring": {"kind": "right", "axis": "wall_time_ns", "lower": 10},
    }
    assert MetricValue(**fields).censoring.lower == 10
    with pytest.raises(ValidationError, match="observed"):
        MetricValue(**fields, value=10)


def test_phase_one_json_examples_match_implemented_contracts():
    import re
    from pathlib import Path

    from algorithm_benchmark.models.experiment import Attempt, ExperimentConfig
    from algorithm_benchmark.models.measurement import AnalysisResult
    from algorithm_benchmark.models.method import AlgorithmVersion
    from algorithm_benchmark.models.solution import SolutionAudit

    specification = Path(__file__).resolve().parents[1] / "DATA_MODELS.md"
    examples = re.findall(r"```json\n(.*?)\n```", specification.read_text(), re.DOTALL)
    assert len(examples) == 7
    for model, body in zip(
        (CPM, AlgorithmVersion, PipelineVersion, ExperimentConfig, None, MetricValue, AnalysisResult),
        examples, strict=True,
    ):
        if model is not None:
            record = decode_model(model, body)
            assert decode_model(model, canonical_json(record)) == record
        else:
            bundle = load_json(body)
            Attempt.model_validate_json(canonical_json(bundle["run"]))
            solution = Solution.model_validate_json(canonical_json(bundle["solution"]))
            parent = Solution.model_validate_json(canonical_json(bundle["parent_solution"]))
            group = SolutionSet.model_validate_json(canonical_json(bundle["solution_set"]))
            audit = SolutionAudit.model_validate_json(canonical_json(bundle["audit"]))
            csm = CSM(run_id=solution.run_id, candidates=(parent, solution), sets=(group,), audits=(audit,))
            assert decode_model(CSM, canonical_json(csm)) == csm
