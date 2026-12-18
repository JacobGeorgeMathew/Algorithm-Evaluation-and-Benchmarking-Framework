# Canonical data models

Use strict Pydantic v2 models at serialization and plugin boundaries. Use tagged unions for decision, payload and observation variants. Keep in-process objects typed and keep library state inside adapters. The examples are illustrative records for one synthetic fixture. Values illustrate serialization and are not experimental measurements.

## Identity and validation

- A registry definition has a stable text `id` and immutable `version`. A reference has both fields. An edited formulation, evaluator, rule profile, parameter schema, adapter mapping or solution encoding gets a new version. A schema version governs serialized shape, independently of content versions.
- Resolved experiment configurations have `experiment_id` and a digest. A run attempt has a separate `run_id`, linked to the experiment and an ordinal. Candidates, sets, events and analyses have their own identities. Replays and reanalyses retain parent references.
- Frozen records use canonical UTF-8 JSON under a versioned policy: ordered object keys, ordered arrays where order has meaning, normalized numeric representation, validated finite numbers, no duplicate keys and no implicit defaults at hash time. Phase 2 will freeze cross-process golden vectors. Store seeds requiring more than the supported exact JSON integer width as decimal strings. Timestamps are UTC RFC 3339, durations are monotonic nanoseconds, and counters are nonnegative integers. Content hashes use SHA-256.
- Domains, dimensionality, units, coordinate frames, ID uniqueness, rule/evaluator availability and referenced versions are checked at the appropriate boundary. For a decision payload use either an inline body or an artifact reference with media type, byte size and hash. Registry validation covers invariants and evaluators enforce mathematical semantics.

## Canonical Problem Model

| Model | Required concepts |
|---|---|
| `ProblemClass` | Reference, name, category and description of the general mathematical problem. |
| `ProblemDefinition` | Versioned formulation and class ref, semantic variable groups (real, integer, binary, categorical, permutation, structured placement or route), instance/decision schema refs, evaluator ref, objective and constraint definitions that an instance binds. |
| `ProblemInstance` | Reference, definition reference, versioned typed input payload, capabilities/features exposed by the formulation, complexity vector, provenance, optional references and bounds. Store units, discretization/frame and rule-profile refs where applicable. |
| `ObjectiveSpec` | Stable key, name, optimization sense, unit, evaluator key and configured scale/offset only where a declared indicator needs it. Preserve the untransformed objective. |
| `ConstraintSpec` | Stable key, kind (bound, equality, inequality, predicate or typed rule family), hardness, optional priority within its class, unit, tolerance and evaluator key. Instances of family rules may produce per-entity evidence. |
| `ReferenceValue` | Kind (`proven_optimum`, `valid_bound`, `best_known`, `reference_front` or `feasible_witness`), value/artifact, applicable formulation and direction, proof/source and version. Bound provenance includes whether a surrogate or exact mapping produced it. |
| `BenchmarkSuite` | Reference, description, ordered membership by instance references, pinned splits/strata, per-track protocol refs, reference sources and generator/data/license metadata. |
| `BenchmarkTrack` | Versioned comparison contract for equivalent problems. Defines allowed input information and decision semantics, evaluator and tolerances, budget axis, target policy, applicable metrics, result roles and eligible formulation variants. |

Persist class, formulation and instance independently. The resolved CPM combines all three with versioned schemas and rule data. Expose reference and bound/target information only to consumers authorized by the track. Objectives and constraints are evaluator descriptors resolved from a registry, with optional typed linear or geometric data where that formulation needs it. Keep executable callbacks and solver objects in process.

```json
{
  "schema_version": "1.0",
  "problem_class": {
    "id": "rectangular_strip",
    "version": "1",
    "name": "Rectangular strip packing",
    "category": "geometric",
    "description": "Pack every rectangle into a fixed-width strip with minimum used height."
  },
  "problem_definition": {
    "id": "rectangular_strip_integer",
    "version": "1",
    "class_ref": {"id": "rectangular_strip", "version": "1"},
    "description": "Fixed-orientation, axis-aligned rectangles on an integer grid with a declared height cap.",
    "instance_schema_ref": {"id": "strip_input", "version": "1"},
    "decision_schema_ref": {"id": "placement_grid", "version": "1"},
    "evaluator_ref": {"id": "strip_geometry", "version": "1"},
    "variables": [{"key": "xy_by_item", "domain": "integer", "repeat_over": "items"}],
    "objectives": [{"key": "height", "sense": "min", "unit": "cell", "evaluator_key": "used_height"}],
    "constraints": [
      {"key": "all_placed", "kind": "predicate", "hardness": "hard", "unit": "count", "tolerance": 0, "evaluator_key": "coverage"},
      {"key": "boundary", "kind": "inequality", "hardness": "hard", "unit": "cell", "tolerance": 0, "evaluator_key": "strip_bounds"},
      {"key": "non_overlap", "kind": "predicate", "hardness": "hard", "unit": "count", "tolerance": 0, "evaluator_key": "overlap_pairs"}
    ]
  },
  "instance": {
    "id": "strip-fixture-a",
    "version": "1",
    "definition_ref": {"id": "rectangular_strip_integer", "version": "1"},
    "input": {"kind": "inline", "value": {"width": 5, "height_cap": 3, "unit": "cell", "rotation": "fixed", "items": [{"id": "a", "w": 4, "h": 2}, {"id": "b", "w": 3, "h": 1}]}},
    "features": ["rectangles", "exact_integer_grid", "fixed_orientation"],
    "complexity": {"objects": 2, "decision_variables": 4, "hard_constraint_families": 3, "soft_constraint_families": 0, "objectives": 1, "graph": null, "geometry_vertices": 8, "choice_counts_by_group": {"orientation": 1}, "obstacle_density": 0},
    "references": [],
    "provenance": {"source": "synthetic_fixture"}
  }
}
```

## Algorithm metadata and capabilities

`AlgorithmDefinition` records family, name and citation. `AlgorithmVersion` pins adapter, implementation/library, source revision, parameter model/defaults, applicable formulation/encoding versions, expected runtime behavior, native resource limits and diagnostic schema. Declare warm starts as hint, incumbent, population or checkpoint with their semantics. Determinism is conditional on settings and resources. Claims can be `deterministic`, `stochastic` or `configuration_dependent`. `CompatibilityReport` includes eligibility, formulated restrictions, mapping exactness (`exact`, `restricted`, `surrogate`) and rejection reasons. Only compare methods sharing the track's declared common decision space and constraints, except explicitly defined restricted-search methods evaluated on the same objective and feasible space.

```json
{
  "schema_version": "1.0",
  "id": "cp_sat_strip",
  "version": "1",
  "family": "constraint_programming",
  "adapter_ref": {"id": "ortools_strip_adapter", "version": "1"},
  "parameter_schema_ref": {"id": "cp_sat_strip_parameters", "version": "1"},
  "capabilities": {
    "formulation_refs": [{"id": "rectangular_strip_integer", "version": "1"}],
    "accepted_input": ["canonical_instance", "placement_hint"],
    "outputs": ["final", "incumbent"],
    "objective_modes": ["single"],
    "constraint_modes": ["native_integer_model"],
    "budget_axes": ["wall_time_ns"],
    "determinism": "configuration_dependent",
    "optional_diagnostics": ["native_status", "objective_bound", "branches", "conflicts"]
  },
  "implementation": {"distribution": "ortools", "pin_resolved_in": "environment_manifest"}
}
```

This is a solver adapter profile. A concrete implementation version in an experiment pins its exact distribution/version and backend settings in the environment and method records.

## Pipeline definition and experiment configuration

A `PipelineVersion` identifies a finite stage graph plus scheduler, allocation, termination, retention, failure and final-selection policies. A stage references a method, resolved stage parameters and input/output contract. An edge identifies a versioned transformation and source/target ports. The method reference in an experiment is a tagged stand-alone adapter or pipeline version. Each candidate emitted by a stage records executable lineage in its run.

```json
{
  "schema_version": "1.0",
  "id": "bottom_left_then_cp",
  "version": "1",
  "scheduler": "sequential",
  "stages": [
    {"id": "construct", "algorithm_ref": {"id": "bottom_left_strip", "version": "1"}, "parameters": {"order": "area_desc"}, "inputs": ["canonical_instance"], "outputs": ["placement"], "wall_cap_ns": 2000000000},
    {"id": "refine", "algorithm_ref": {"id": "cp_sat_strip", "version": "1"}, "parameters": {"workers": 1}, "inputs": ["canonical_instance", "placement_hint"], "outputs": ["placement"], "wall_cap_ns": 4000000000}
  ],
  "edges": [{"from_stage": "construct", "from_port": "placement", "to_stage": "refine", "to_port": "placement_hint", "transform_ref": {"id": "grid_placement_to_hint", "version": "1"}}],
  "allocation": {"transfer_unused": false, "finalization_reserve_ns": 1000000000},
  "failure_policy": "retain_last_eligible_checkpoint",
  "selection_policy_ref": {"id": "best_feasible_height_then_stable_id", "version": "1"},
  "retention_policy_ref": {"id": "incumbents_and_stage_boundaries", "version": "1"}
}
```

```json
{
  "schema_version": "1.0",
  "experiment_id": "exp-fixture-01",
  "campaign_ref": {"id": "strip-fixture-design", "version": "1"},
  "suite_ref": {"id": "strip-fixtures", "version": "1"},
  "instance_ref": {"id": "strip-fixture-a", "version": "1"},
  "track_ref": {"id": "strip-wall", "version": "1"},
  "split": "test",
  "method": {"kind": "pipeline", "id": "bottom_left_then_cp", "version": "1"},
  "parameters": {},
  "replicate_index": 0,
  "seed": {"root_decimal": "214162", "derivation": "seed-tree-v1"},
  "budget": {"axis": "wall_time_ns", "limit": 8000000000},
  "execution_profile_ref": {"id": "local-one-core", "version": "1"},
  "evaluation_profile_ref": {"id": "strip-audit", "version": "1"},
  "metric_profile_ref": {"id": "strip-endpoints", "version": "1"}
}
```

A campaign is a frozen design manifest (splits, track, method parameter sets, budgets, replication rules, resource and analysis policy). An experiment is one planned trial on one instance with one method, budget and seed. Explicit native caps and safety deadlines are secondary guardrails when they differ from the comparison axis. Attempt records add realized environment, start/end datetime, deadline, counters and status. A retry is a new attempt of the same experiment.

Pipeline trials embed their frozen `PipelineVersion` alongside resolved stage parameters. Campaigns can declare project-local graphs and versioned ablation contrasts. A stage invocation has its own seed, ordinal, lease, elapsed timestamps, parent and output identity. A typed exchange ties the receiving stage to a same-run source candidate and records the transform version, payload digest and conversion time. [Phase 5 interfaces](PHASE_5_HYBRID_PIPELINES.md#execution-and-accounting)

Hash the resolved scientific configuration including campaign, instance, method and replicate, excluding the allocated experiment ID and runtime observations. Record named seed streams and their mappings in the manifest. For deterministic fixtures, verify that matching inputs and versions reproduce canonical decisions and audited metrics. For deadline-driven and parallel methods, replay the protocol and provenance and record any variation in incumbents or timing.

## Run results and Canonical Solution Model

Execution transitions `planned → running → terminal` (or directly to terminal for dispatch errors). An attempt has one termination reason from `completed`, `budget_exhausted`, `time_limit`, `cancelled`, `error`, `worker_lost`. Native statuses and proofs are optional diagnostics. Preserve audit lifecycle separately (`pending`, `complete`, `error`) and candidate availability (`none`, `partial`, `present`). Candidate feasibility is `feasible`, `infeasible` or `unknown`. An undecodable or unevaluable candidate needs recorded evidence and may have unknown feasibility. A native claim that the model is infeasible is a proof/status record with mapping provenance. It yields zero feasible candidates and is meaningful as a canonical proof only if equivalence and proof status are established.

Phase 3 persists method diagnostics on the attempt even when there is no candidate. The adapter normalization contract returns a termination reason, optional candidate batch, and diagnostics. Candidate-level reported scores remain distinct from independently recomputed audit values. [Phase 3 adapter result contract](PHASE_3_ADAPTERS.md#shared-execution-and-audit-contract)

`Solution` identifies the run, class/instance, normalized decision representation, source stage, parent candidates and availability timestamp. Keep solver-reported diagnostics distinct from authoritative `SolutionAudit` rows. Independent audit records domain assessments, objective values where defined and constraint evidence. A solution set holds ordered references with role `final`, `population`, `pareto_front` or `incumbent`. Sets preserve a checkpoint resource prefix. Iteration/generation history is represented as events referencing checkpoints or a trace artifact, with iteration and evaluation axes when exposed. Chronological events can share a resource prefix and use per-run sequence for ties. A Pareto set produced by audit carries the evaluator/profile refs and derives from feasible nondominated candidates.

```json
{
  "run": {
    "run_id": "run-fixture-01",
    "experiment_id": "exp-fixture-01",
    "attempt": 1,
    "owner_id": "fixture-owner-01",
    "execution_state": "terminal",
    "termination_reason": "completed",
    "candidate_availability": "present",
    "audit_state": "complete",
    "environment_manifest_ref": {"id": "fixture-env", "version": "1"},
    "created_at": "2026-12-17T00:00:00Z",
    "started_at": "2026-12-17T00:00:00Z",
    "finished_at": "2026-12-17T00:00:01Z",
    "budget_used": {"wall_time_ns": 1000000000, "objective_evaluations": null}
  },
  "parent_solution": {
    "solution_id": "s-fixture-construct",
    "run_id": "run-fixture-01",
    "class_ref": {"id": "rectangular_strip", "version": "1"},
    "definition_ref": {"id": "rectangular_strip_integer", "version": "1"},
    "instance_ref": {"id": "strip-fixture-a", "version": "1"},
    "decision_schema_ref": {"id": "placement_grid", "version": "1"},
    "decisions": {"kind": "inline", "value": {"placements": [{"id": "a", "x": 0, "y": 0}, {"id": "b", "x": 0, "y": 2}]}},
    "stage_execution_id": "stage-fixture-construct",
    "available_at": {"elapsed_ns": 700000000, "objective_evaluations": null}
  },
  "solution": {
    "solution_id": "s-fixture-01",
    "run_id": "run-fixture-01",
    "class_ref": {"id": "rectangular_strip", "version": "1"},
    "definition_ref": {"id": "rectangular_strip_integer", "version": "1"},
    "instance_ref": {"id": "strip-fixture-a", "version": "1"},
    "decision_schema_ref": {"id": "placement_grid", "version": "1"},
    "decisions": {"kind": "inline", "value": {"placements": [{"id": "a", "x": 0, "y": 0}, {"id": "b", "x": 0, "y": 2}]}},
    "stage_execution_id": "stage-fixture-refine",
    "parent_solution_ids": ["s-fixture-construct"],
    "available_at": {"elapsed_ns": 900000000, "objective_evaluations": null}
  },
  "audit": {
    "assessment_id": "assessment-fixture-01",
    "solution_id": "s-fixture-01",
    "evaluation_profile_ref": {"id": "strip-audit", "version": "1"},
    "result": {
      "feasibility": "feasible",
      "objectives": [{"key": "height", "value": 3, "unit": "cell"}],
      "constraint_results": [{"key": "all_placed", "outcome": "satisfied", "violation": 0, "unit": "count"}, {"key": "boundary", "outcome": "satisfied", "violation": 0, "unit": "cell"}, {"key": "non_overlap", "outcome": "satisfied", "violation": 0, "unit": "count"}]
    }
  },
  "solution_set": {"set_id": "set-fixture-final", "run_id": "run-fixture-01", "role": "final", "solution_ids": ["s-fixture-01"], "checkpoint": {"elapsed_ns": 1000000000, "objective_evaluations": null}}
}
```

## Metrics, external observations and analysis results

`MetricDefinition` records applicability, scope (run, stage, audited solution, set or suite), unit, sense if meaningful, required evidence, formula version and per-track parameters. `MetricValue` records target entity, audit/assessment version, measurement position when applicable, data status (`observed`, `missing`, `not_applicable`, `censored`) and reason where needed. A censored target observation stores its censoring type, bound or interval and resource axis. A diagnostic records source, event and schema version and preserves raw metadata independently of authoritative objectives and metrics.

```json
{
  "schema_version": "1.0",
  "metric_ref": {"id": "first_target_hit_time", "version": "1"},
  "assessment_id": "assessment-fixture-01",
  "scope": "run",
  "target_id": "run-fixture-01",
  "protocol_target": "height-at-most-3",
  "status": "observed",
  "value": 900000000,
  "unit": "ns"
}
```

`ExternalObservation` stores source artifact, format and parser versions, original run identity, source-reported axis and values, target/termination metadata if present and a field-availability map. It may map to a suite or formulation reference after parity checks. It has no local experiment/solution identity unless it maps back to an existing verified run.

`AnalysisPlan` pins the snapshot, population/filters, estimand, block design, method comparison, metrics, failure/missingness rules, test, effect direction, interval and correction family. `AnalysisResult` records eligible and excluded counts with reasons, estimates and units, raw/adjusted p-values when applicable, software versions and RNG metadata. Confirmatory and exploratory results have explicit labels.

```json
{
  "schema_version": "1.0",
  "analysis_id": "analysis-fixture",
  "input_snapshot_id": "snapshot-fixture",
  "plan_ref": {"id": "strip-analysis", "version": "1"},
  "endpoint": "paired_instance_feasibility_difference",
  "method_ids": ["bottom_left_then_cp", "bottom_left_strip"],
  "eligible_blocks": 1,
  "excluded_blocks": 0,
  "status": "descriptive_only",
  "inference_reason": "single_fixture_block",
  "estimate": {"value": 0, "unit": "proportion", "contrast": "pipeline_minus_standalone"},
  "confidence_interval": null,
  "p_value": null
}
```

Canonical result exports contain a versioned manifest plus referenced definitions, experiment configurations, run and event records, candidate/set/audit records, metrics and artifact checksums. CSV views flatten versioned query outputs with a field dictionary for units and missingness. [Database design](DATABASE_DESIGN.md) specifies normalized storage mappings.

Phase 6 allows a portable campaign to embed a versioned suite and its complete instance definitions. Independent audits may carry optional domain measurements alongside normalized objectives and constraint results. The PDM bridge uses these existing records and defines a separate interchange version for physical geometry and layout export. [Phase 6 data contracts](PHASE_6_PANEL_BENCHMARKS.md#interchange-and-provenance)
