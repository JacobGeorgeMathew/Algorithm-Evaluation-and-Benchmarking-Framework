from dataclasses import replace

import pytest
from pydantic import ValidationError

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.models.common import Ref
from algorithm_benchmark.models.experiment import Campaign
from algorithm_benchmark.models.method import CompatibilityReport
from algorithm_benchmark.planning import Planner, derive_seed
from algorithm_benchmark.registry import Registry
from algorithm_benchmark.serialization import canonical_json, decode_model


def test_seed_golden_and_namespaces():
    identity = {"instance": "a", "replicate": 3}
    seed = derive_seed("214162", identity, "algorithm")
    assert seed == "124451424330106705259382831308548165030"
    assert seed == derive_seed("214162", {"replicate": 3, "instance": "a"}, "algorithm")
    assert len({
        seed, derive_seed("214163", identity, "algorithm"),
        derive_seed("214162", identity, "repair"), derive_seed("214162", {**identity, "replicate": 4}, "algorithm"),
    }) == 4


def test_campaign_order_and_defaults_do_not_change_frozen_plan(campaign, catalog, plan):
    data = campaign.model_dump(mode="json")
    data["methods"][0]["parameters"]["outcome"] = "feasible"
    data["methods"].reverse()
    data["instance_refs"] = [{"id": "fixture-box-2", "version": "1"}]
    another = Planner(catalog).compile(decode_model(Campaign, canonical_json(data)))
    assert canonical_json(another) == canonical_json(plan)
    assert {config.parameters["outcome"]: config.config_sha256 for config in plan.experiments} == {
        "feasible": "6b04db3c88dbacf2085d06e912a2704e1a034099d2b9cc335532d69de80fa132",
        "infeasible": "9d7f33d6e28ca4a01ea193a293d0ae14d284450e214bc5937f63c270a34c4f23",
    }
    example = plan.experiments[0]
    assert example.model_copy(update={"experiment_id": "different-id"}).config_sha256 == example.config_sha256


def test_replicates_and_budgets_have_independent_streams(campaign, catalog):
    data = campaign.model_dump(mode="json")
    data["replicates"] = 2
    data["budgets"].append({"axis": "objective_evaluations", "limit": 4})
    planner = Planner(catalog)
    plan = planner.compile(decode_model(Campaign, canonical_json(data)))
    data["budgets"].reverse()
    assert plan == planner.compile(decode_model(Campaign, canonical_json(data)))
    assert len({run.seed.named_streams["algorithm"] for run in plan.experiments}) == 8
    assert len({run.experiment_id for run in plan.experiments}) == 8


@pytest.mark.parametrize(("field", "value"), [
    ("schema_version", "99"), ("root_seed", "0x10"), ("root_seed", str(2**128)),
    ("root_seed", 5), ("replicates", True), ("replicates", 0), ("extra", "unknown"),
    ("budgets", [{"axis": "objective_evaluations", "limit": -1}]),
])
def test_invalid_campaign_schema(campaign, field, value):
    data = campaign.model_dump(mode="json")
    data[field] = value
    with pytest.raises(ValidationError):
        decode_model(Campaign, canonical_json(data))


@pytest.mark.parametrize(("field", "replacement", "message"), [
    ("split", "tuning", "selected suite, track and split"),
    ("instance_refs", [{"id": "missing", "version": "1"}], "selected suite"),
    ("budgets", [{"axis": "wall_time_ns", "limit": 50}], "Budget axis"),
    ("suite_ref", {"id": "fixture-suite", "version": "bad"}, "Unknown BenchmarkSuite"),
    ("methods", [{"method": {"kind": "algorithm", "id": "fixture-candidate", "version": "bad"}}], "Unknown AlgorithmVersion"),
    ("methods", [{"method": {"kind": "algorithm", "id": "fixture-candidate", "version": "1"}, "parameters": {"bogus": 3}}], "Invalid parameters"),
    ("methods", [{"method": {"kind": "pipeline", "id": "example", "version": "1"}}], "Unknown PipelineVersion"),
])
def test_invalid_and_incompatible_configs(campaign, catalog, field, replacement, message):
    data = campaign.model_dump(mode="json")
    data[field] = replacement
    with pytest.raises(BenchmarkError, match=message):
        Planner(catalog).compile(decode_model(Campaign, canonical_json(data)))


def test_duplicate_versions_and_defensive_copies(catalog):
    reference = Ref(id="fixture-candidate", version="1")
    method = catalog.algorithms.get(reference)
    with pytest.raises(BenchmarkError, match="Duplicate"):
        catalog.algorithms.register(method)
    with pytest.raises(BenchmarkError, match="Unknown"):
        catalog.algorithms.get(Ref(id=reference.id, version="v2"))
    method.parameter_defaults["outcome"] = "infeasible"
    assert catalog.algorithms.get(reference).parameter_defaults == {}
    catalog.algorithms.register(method.model_copy(update={"version": "2"}))
    assert catalog.algorithms.get(Ref(id=reference.id, version="2")).parameter_defaults == {"outcome": "infeasible"}
    with pytest.raises(BenchmarkError, match="Duplicate adapter"):
        catalog.adapters.register(method.adapter_ref, catalog.adapters.get(method.adapter_ref))
    metric = catalog.metrics.get(Ref(id="fixture-quality", version="1"))
    assert metric.scope == "solution"
    with pytest.raises(BenchmarkError, match="Duplicate MetricDefinition"):
        catalog.metrics.register(metric)
    with pytest.raises(BenchmarkError, match="Unknown evaluator"):
        catalog.evaluators.get(Ref(id="none", version="1"))


def test_adapter_can_reject_unhandled_instance(campaign, catalog):
    method = catalog.algorithms.get(Ref(id="fixture-candidate", version="1"))
    adapter = catalog.adapters.get(method.adapter_ref)
    checked = replace(adapter, check=lambda *_: CompatibilityReport(eligible=False, reasons=("fixture guard",)))
    catalog.adapters = type(catalog.adapters)("adapter")
    catalog.adapters.register(method.adapter_ref, checked)
    with pytest.raises(BenchmarkError, match="fixture guard"):
        Planner(catalog).compile(campaign)


def test_duplicate_resolved_methods_are_rejected(campaign, catalog):
    first = campaign.methods[0]
    second = first.model_copy(update={"parameters": {"outcome": "feasible"}})
    duplicate = campaign.model_copy(update={"methods": (first, second)})
    with pytest.raises(BenchmarkError, match="duplicate resolved"):
        Planner(catalog).compile(duplicate)


def test_registry_validates_artifact_backed_instance_input(tmp_path):
    from algorithm_benchmark.fixture import fixture_catalog
    from algorithm_benchmark.models.common import ArtifactPayload
    from algorithm_benchmark.storage.artifacts import ArtifactStore

    artifacts = ArtifactStore(tmp_path)
    catalog = fixture_catalog(artifacts)
    inline = catalog.instances.get(Ref(id="fixture-box-2", version="1"))
    backing = artifacts.put_bytes(canonical_json(inline.input.value), "application/json")
    external = inline.model_copy(update={"version": "2", "input": ArtifactPayload(artifact=backing)})
    catalog.instances.register(external)
    assert catalog.resolve(external.ref).instance == external
    artifacts.path_for(backing).write_bytes(b"bad")
    with pytest.raises(BenchmarkError, match="checksum"):
        catalog.resolve(external.ref)
