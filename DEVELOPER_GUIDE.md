# Integrating algorithms, benchmarks and pipelines

The framework uses a versioned composition root. Keep scientific identities separate from the JSON envelope version. A change to input data, geometry, permitted information, method semantics or evaluation rules should carry the corresponding definition version. The repository rejects changed bytes under an existing identity.

## Algorithm adapters

1. Register an `AlgorithmDefinition` and `AlgorithmVersion` in `local_catalog`. The version declares allowed formulations, objective modes, outputs, budget axes, handoff capabilities and any native engine dependencies. Register a strict parameter model and the binding for the same refs. Catalog composition runs in the spawned worker as well as the planning process. [Composition root](src/algorithm_benchmark/catalog.py)
2. Implement `prepare(cpm, parameters, context)`, `execute(prepared, context)` and `normalize(outcome, cpm, context)`. Keep native variables, objects and exception translation inside the adapter. Use the context's derived seed and budget methods. Count all objective calls using the metered oracle where that axis is specified. Apply native wall limits to the remaining allowance after preparation. [Adapter ports](src/algorithm_benchmark/ports.py)
3. Emit `CandidateBatch` objects with canonical decision payloads and monotonic checkpoint timestamps. The search-time position records when each candidate became available. The enclosing set checkpoint records when the set was assembled. A final set can retain an older candidate after later streamed checkpoints. Preserve native diagnostics separately from audited scores.
4. Keep predictable ties, record solver proof and stop statuses distinctly, and return partial or empty outcomes when the budget expires. Test a known optimum or feasibility outcome, wrong inputs, fixed seed replay, budget exhaustion and schema normalization. [Numerical example](src/algorithm_benchmark/tracks/numerical.py), [spatial example](src/algorithm_benchmark/tracks/spatial.py)

Use version-matched engine installations and validate a compatible campaign before execution. Plug-in discovery through arbitrary packages and remote worker loading remain outside the bundled execution path.

## Problems, suites and independent evaluation

1. Define `ProblemClass`, `ProblemDefinition`, a typed instance and a typed decision. Declare objective units and senses, hard and soft rule semantics, reference kinds and applicable evaluation/metric profiles. Record each instance's source, shaping restrictions and complexity dimensions.
2. Implement an evaluator that receives a CPM and typed decision, reconstructs the decision independently and returns typed feasibility, constraint and objective results. Keep optional observations under `ValidationResult.measurements`. Make missing evidence explicit. Unavailable decisions can have unknown feasibility. The repository validates returned objective keys, units and hard-rule coverage before committing an audit. [Integer strip evaluator](src/algorithm_benchmark/tracks/strip.py), [panel evaluator](src/algorithm_benchmark/tracks/panel/formulation.py)
3. Register the problem and track in the composition root. Freeze benchmark instances and suite members with explicit splits and strata. Small exact cases test oracle and geometry semantics. A portable campaign can embed `local_suite` and all its `local_instances` using registered schemas. [Benchmark specifications](BENCHMARK_DESIGN.md)
4. Add a compatible campaign and check a normal run, an infeasible or incomplete case, artifact round-trip and fresh audit. Include authoritative references only when the declared formulation and input have matching semantics.

## Hybrid pipelines

Define a `PipelineVersion` in the catalog or in a campaign's `pipelines` list. Give every stage a registered adapter, typed input and output ports, a budget lease where required and stable parameters. Register a `HandoffBinding` for each edge with its formulation and feasibility policy. Configure overrides under `parameters.stages.<stage_id>`. Preflight validates the graph, input mappings, scheduler and total allocation.

Sequential and solver-assisted pipelines use top-level stages. Memetic pipelines require an adapter callback and charge child work to the parent lease. Cooperative pipelines use bounded serial turns. The scalar wall-time selection policy ranks feasible outcomes and then objective quality. The parent clock charges prepare, normalization, handoffs, online validation and checkpoint IPC. Keep optional heavyweight independent measurements offline if they are unused in search or selection.

Use a standalone compatible arm at the same root budget. Declare equal-budget contrasts in the campaign. A matched-prefix design should use the same charged prefix and a suitable control. The reporting layer then admits pairs with equal archived decision hashes. Test role compatibility, the root deadline, handoff lineage, stage failure, preserved checkpoints and independent final audit. [Pipeline specification](HYBRID_PIPELINE_SPEC.md), [Phase 5 examples](PHASE_5_HYBRID_PIPELINES.md)

## Persistence and report integration

Use `Planner.compile` and `Planner.persist` to freeze definitions and parameters. Run via the existing supervisor and save outcomes through the repository. Every referenced large value belongs in the content-addressed artifact store. Database snapshots contain normalized set membership, stage records and checksums. The portable report copies the referenced blobs and records its logical input digest separately from each file digest.

The report renderer reads audited snapshots only. Add a domain metric in its evaluator, register its interpretation, and surface it by applicability in the report. Use versioned output names and retain source rows for plots. Test regeneration from a frozen report bundle independently of the live database. [Evaluation methodology](EVALUATION_METHODOLOGY.md), [database schema](DATABASE_DESIGN.md)
