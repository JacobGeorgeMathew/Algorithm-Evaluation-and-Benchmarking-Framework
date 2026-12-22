"""Registrations for the journal's compatible algorithms and ablation arms."""

from ...ablation import edge, pipeline, stage
from ...models.common import Model, Ref
from ...models.method import AlgorithmCapabilities, AlgorithmDefinition, AlgorithmVersion
from ...registry import AdapterBinding, HandoffBinding
from ...serialization import canonical_json, decode_model
from .algorithms import CP_SAT, HINT
from .formulation import PARETO, ROUTED, SCALAR
from .milp import MILPPanel, MILPParameters
from .pdm import PanelDecision
from .search import (
    AnnealingPanel, AnnealingParameters, PopulationPanel, PopulationParameters, RouteParameters, SlotBottomLeft,
)

ROUTED_HINT = Ref(id="panel-channel-placement-hint", version="1")


def register_journal(catalog):
    records = (
        ("panel-bottom-left", "constructive", SlotBottomLeft(), Model, (SCALAR, ROUTED), False, {}),
        ("panel-sa", "local-search", AnnealingPanel(), AnnealingParameters, (SCALAR,), True, {}),
        ("panel-ga", "evolutionary", PopulationPanel(), PopulationParameters, (SCALAR,), False, {}),
        ("panel-nsga2", "evolutionary", PopulationPanel(), PopulationParameters, (PARETO,), False, {}),
        ("panel-milp", "mathematical-programming", MILPPanel(), MILPParameters, (SCALAR,), False, {}),
        ("panel-route-once", "routing", AnnealingPanel(routed=True), RouteParameters, (ROUTED,), True, {"policy": "once"}),
        ("panel-route-proxy", "routing", AnnealingPanel(routed=True), RouteParameters, (ROUTED,), True, {"policy": "proxy"}),
        ("panel-route-feedback", "routing", AnnealingPanel(routed=True), RouteParameters, (ROUTED,), True, {"policy": "feedback"}),
    )
    for id, family, adapter, schema, formulations, accepts_hint, defaults in records:
        definition = AlgorithmDefinition(id=id, version="1", name=id, family=family)
        method = AlgorithmVersion(
            id=id, version="1", family=family, definition_ref=definition.ref,
            adapter_ref=Ref(id=f"{id}-adapter", version="1"), parameter_schema_ref=Ref(id=f"{id}-parameters", version="1"),
            capabilities=AlgorithmCapabilities(
                formulation_refs=formulations, accepted_input=("canonical_instance", "panel_hint") if accepts_hint else ("canonical_instance",),
                outputs=("final", "incumbent", "pareto_front") if PARETO in formulations else ("final", "incumbent"),
                objective_modes=("multi",) if PARETO in formulations else ("single",),
                constraint_modes=("panel_slots",), budget_axes=("wall_time_ns",),
                determinism="deterministic" if id == "panel-bottom-left" else "configuration_dependent",
            ),
            implementation={"engine_versions": {"scipy": "1.18.1"}} if id == "panel-milp" else {"variant": id},
            parameter_defaults=defaults,
        )
        catalog.algorithm_definitions.register(definition)
        catalog.algorithms.register(method)
        catalog.adapters.register(method.adapter_ref, AdapterBinding(adapter))
        catalog.parameter_schemas.register(method.parameter_schema_ref, schema)

    catalog.handoffs.register(ROUTED_HINT, HandoffBinding(
        source_port="candidate", target_port="panel_hint", definition_ref=ROUTED,
        convert=lambda cpm, decision: decode_model(PanelDecision, canonical_json(decision)),
    ))
    for name, steps in (("panel-bl-sa", 500), ("panel-bl-control", 0)):
        catalog.pipelines.register(pipeline(name, "sequential", (
            stage("construct", "panel-bottom-left", 100),
            stage("refine", "panel-sa", None, inputs=("panel_hint",), required=("panel_hint",), steps=steps),
        ), (edge("construct", "refine", "panel_hint", HINT),)))
    catalog.pipelines.register(pipeline("panel-ga-cp", "solver_assisted", (
        stage("construct", "panel-ga", 180), stage("refine", CP_SAT, None, inputs=("panel_hint",)),
    ), (edge("construct", "refine", "panel_hint", HINT),)))
    for policy in ("once", "proxy", "feedback"):
        catalog.pipelines.register(pipeline(f"panel-channel-{policy}", "sequential", (
            stage("construct", "panel-bottom-left", 140),
            stage("refine", f"panel-route-{policy}", None, inputs=("panel_hint",), required=("panel_hint",)),
        ), (edge("construct", "refine", "panel_hint", ROUTED_HINT),)))
