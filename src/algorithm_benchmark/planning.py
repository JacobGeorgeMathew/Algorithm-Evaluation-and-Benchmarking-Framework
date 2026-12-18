from itertools import product

from pydantic import TypeAdapter

from .errors import BenchmarkError
from .models.common import Identifier, Ref, SeedDecimal
from .models.experiment import Campaign, ExperimentConfig, MethodSelection, Plan, SeedManifest
from .models.method import PipelineVersion
from .pipeline import preflight, resolve_parameters
from .ports import ExperimentRepository
from .registry import Catalog
from .serialization import sha256_json

_ROOT_SEED = TypeAdapter(SeedDecimal)
_STREAM_NAME = TypeAdapter(Identifier)


def derive_seed(root_seed: SeedDecimal, identity: dict[str, object], stream: str) -> str:
    """Derive the first 128 bits of a domain-separated SHA-256 digest as decimal text."""
    root = _ROOT_SEED.validate_python(root_seed, strict=True)
    stream_name = _STREAM_NAME.validate_python(stream, strict=True)
    digest = sha256_json({
        "derivation": "seed-tree-v1", "root": root, "identity": identity, "stream": stream_name,
    })
    return str(int(digest[:32], 16))


def dispatch_order(plan: Plan) -> list[ExperimentConfig]:
    """Keep instance/replicate blocks together while ordering blocks and methods reproducibly."""
    root = plan.campaign.root_seed
    return sorted(plan.experiments, key=lambda trial: (
        derive_seed(root, {"instance": trial.instance_ref.model_dump(), "replicate": trial.replicate_index}, "dispatch-block"),
        derive_seed(root, {"experiment_id": trial.experiment_id}, "dispatch-method"),
    ))


class Planner:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    def compile(self, campaign: Campaign) -> Plan:
        catalog = self.catalog
        if campaign.local_suite is not None:
            for registry, definitions in ((catalog.instances, campaign.local_instances), (catalog.suites, (campaign.local_suite,))):
                for definition in definitions:
                    if definition.ref not in registry:
                        registry.register(definition)
                    elif registry.get(definition.ref) != definition:
                        raise BenchmarkError(f"Campaign redefines immutable {definition.id}@{definition.version}")
        suite = catalog.suites.get(campaign.suite_ref)
        track = catalog.tracks.get(campaign.track_ref)
        catalog.execution_profiles.get(campaign.execution_profile_ref)
        evaluation_profile = catalog.evaluation_profiles.get(track.evaluation_profile_ref)
        metric_profile = catalog.metric_profiles.get(track.metric_profile_ref)
        metrics = tuple(catalog.metrics.get(ref) for ref in metric_profile.metric_refs)

        members = {
            member.instance_ref for member in suite.members
            if member.split == campaign.split and track.ref in member.track_refs
        }
        selected = set(campaign.instance_refs) or members
        if not selected or not selected <= members:
            raise BenchmarkError("Campaign instances must belong to the selected suite, track and split")
        problems = [catalog.resolve(ref) for ref in sorted(selected, key=lambda ref: (ref.id, ref.version))]

        selections = []
        for definition in campaign.pipelines:
            if definition.ref not in catalog.pipelines:
                catalog.pipelines.register(definition)
            elif catalog.pipelines.get(definition.ref) != definition:
                raise BenchmarkError("Campaign redefines an immutable pipeline version")
        for selection in campaign.methods:
            if selection.method.kind == "algorithm":
                method, params = catalog.resolve_algorithm(selection)
            else:
                method = catalog.pipelines.get(Ref(id=selection.method.id, version=selection.method.version))
                params = resolve_parameters(catalog, method, selection.parameters)
            selections.append((method, MethodSelection(method=selection.method, parameters=params.model_dump(mode="json"))))
        keyed_methods = {sha256_json(selection): (method, selection) for method, selection in selections}
        if len(keyed_methods) != len(selections):
            raise BenchmarkError("Campaign contains duplicate resolved method configurations")
        methods = [keyed_methods[key] for key in sorted(keyed_methods)]
        budgets = tuple(sorted(campaign.budgets, key=lambda budget: (budget.axis, budget.limit, budget.native_limit_name or "")))

        # The frozen design is independent of input ordering and whether a default was explicit.
        frozen_campaign = Campaign.model_validate({
            **campaign.model_dump(),
            "instance_refs": tuple(problem.instance.ref for problem in problems),
            "methods": tuple(selection for _, selection in methods),
            "budgets": budgets,
            "local_instances": tuple(sorted(campaign.local_instances, key=lambda item: (item.id, item.version))),
        })
        experiments = []
        for cpm, (method, selection), budget in product(problems, methods, budgets):
            if cpm.problem_definition.evaluator_ref != evaluation_profile.evaluator_ref:
                raise BenchmarkError("Evaluation profile uses a different evaluator from the formulation")
            if any(metric.applicable_formulations and cpm.problem_definition.ref not in metric.applicable_formulations for metric in metrics):
                raise BenchmarkError("Metric profile includes a metric outside the formulation")
            pipeline = method if isinstance(method, PipelineVersion) else None
            if pipeline is not None:
                preflight(catalog, pipeline, cpm, track, budget)
            else:
                compatibility = catalog.check(cpm, track, method, budget)
                if not compatibility.eligible or compatibility.mapping == "surrogate":
                    reasons = ", ".join(compatibility.reasons) or "surrogate formulation"
                    raise BenchmarkError(f"Incompatible {method.id} on {cpm.instance.id}: {reasons}")

            for replicate in range(campaign.replicates):
                config = ExperimentConfig(
                    experiment_id="unassigned",
                    campaign_ref=campaign.ref, suite_ref=suite.ref, instance_ref=cpm.instance.ref,
                    track_ref=track.ref, split=campaign.split, method=selection.method,
                    parameters=selection.parameters, replicate_index=replicate,
                    seed=SeedManifest(root_decimal=campaign.root_seed), budget=budget,
                    execution_profile_ref=campaign.execution_profile_ref,
                    evaluation_profile_ref=track.evaluation_profile_ref, metric_profile_ref=track.metric_profile_ref,
                    controls=campaign.controls, pipeline=pipeline,
                )
                identity = config.model_dump(mode="json", exclude={"experiment_id", "seed"})
                values = config.model_dump()
                values["seed"] = SeedManifest(
                    root_decimal=campaign.root_seed,
                    named_streams={"algorithm": derive_seed(campaign.root_seed, identity, "algorithm")},
                )
                resolved = ExperimentConfig.model_validate(values)
                experiments.append(resolved.model_copy(update={"experiment_id": f"exp-{resolved.config_sha256}"}))
        return Plan(campaign=frozen_campaign, experiments=tuple(experiments))

    def persist(self, plan: Plan, repository: ExperimentRepository) -> None:
        catalog = self.catalog
        campaign = plan.campaign
        track = catalog.tracks.get(campaign.track_ref)
        metric_profile = catalog.metric_profiles.get(track.metric_profile_ref)
        definitions = [
            ("suite", catalog.suites.get(campaign.suite_ref)),
            ("track", track),
            ("execution_profile", catalog.execution_profiles.get(campaign.execution_profile_ref)),
            ("evaluation_profile", catalog.evaluation_profiles.get(track.evaluation_profile_ref)),
            ("metric_profile", metric_profile),
            ("campaign", campaign),
        ]
        definitions.extend(("metric", catalog.metrics.get(ref)) for ref in metric_profile.metric_refs)
        for instance_ref in campaign.instance_refs:
            cpm = catalog.resolve(instance_ref)
            definitions.extend((
                ("problem_class", cpm.problem_class),
                ("problem_definition", cpm.problem_definition),
                ("benchmark_instance", cpm.instance),
            ))
        algorithms = set()
        for item in plan.experiments:
            if item.pipeline is None:
                algorithms.add(Ref(id=item.method.id, version=item.method.version))
            else:
                definitions.append(("pipeline", item.pipeline))
                algorithms.update(stage.algorithm_ref for stage in item.pipeline.stages)
        for reference in sorted(algorithms, key=lambda ref: (ref.id, ref.version)):
            algorithm = catalog.algorithms.get(reference)
            if algorithm.definition_ref is not None:
                definitions.append(("algorithm_definition", catalog.algorithm_definitions.get(algorithm.definition_ref)))
            definitions.append(("algorithm", algorithm))
        repository.save_plan(plan, tuple(definitions))
