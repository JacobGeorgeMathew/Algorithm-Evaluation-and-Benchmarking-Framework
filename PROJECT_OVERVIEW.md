# Modular Algorithm Benchmarking and Evaluation Framework

**Phase 1 design specification** · 2026-12-17

## Purpose

Enable reproducible scientific comparisons of optimization methods that work on compatible formulations, including stand-alone algorithms and hybrid pipelines. The first application study asks which methods can produce usable electrical control panel layouts under declared constraints and budgets, and where their quality, feasibility and cost trade-offs change. The framework also supports independent benchmark tracks in numerical, combinatorial and spatial optimization.

## Research questions

| Question | Evidence required |
|---|---|
| Can one experiment protocol compare constructive, stochastic and solver-based methods on the same formulation? | Equivalent decoded decision spaces and objectives, independent evaluation, complete attempt records, shared limits, and measured method cost. |
| When does a hybrid stage improve outcomes enough to justify its cost? | Matched full-budget ablations, fixed-prefix comparisons, stage-level traces and uncertainty on feasibility, quality and runtime effects. |
| How do panel layout outcomes vary with problem structure? | Published instance descriptors, controlled changes in several complexity dimensions, per-instance outcomes, validated constraints and a bounded application claim. |
| Does the design transfer across domains? | Reuse of orchestration, budgets, persistence and reports on a numerical control track and a structured spatial track, with independently validated adapters. |

## Functional requirements

| ID | Required behavior |
|---|---|
| F1 | Register and version problem classes, benchmark instances, suites, adapters, metrics and pipeline definitions. Validate compatibility before scheduling. |
| F2 | Compile a declared campaign into immutable experiment configurations, with separate tuning and test splits, resolved parameters, seeds, execution settings, budgets and target definitions. |
| F3 | Support numerical oracles, structured solvers and geometric methods through capability-aware adapters. Capture optional diagnostics without imposing a common internal iteration model. |
| F4 | Execute stand-alone and hybrid methods with explicit stop conditions, stage accounting, recovery policy and preserved attempt records. Normalize candidates, populations, incumbents and Pareto archives. |
| F5 | Independently validate solutions and recompute objectives and hard/soft constraint violations, then compute applicable metrics and statistical comparisons. Preserve failures, censoring and missingness. |
| F6 | Persist canonical run data and provenance in SQLite, with content-addressed artifacts for large payloads. Produce versioned JSON and CSV exports and publication-ready figures, tables and HTML/PDF reports. |
| F7 | Reuse IOHprofiler optionally for benchmark oracles and supported analyses. Support explicit, version-tested COCO data compatibility and a versioned PanelFlow physical design model (PDM) adapter. |

## Non-functional requirements

- **Reproducibility.** Capture suite, source and rule versions, evaluator and metric versions, parameters after defaults, seeds and RNG choices, dependencies and solver versions, code revision, input hashes, hardware, thread settings and measurement boundaries. Define replay expectations per engine and budget.
- **Fairness.** Register the comparison track, permitted information, budgets, tuning effort, success rules and primary endpoints before test execution. Include method-specific preprocessing and every hybrid stage in cost.
- **Integrity.** Verify artifacts by checksum, preserve immutable definitions and durable attempts, validate references and units, expose ambiguity and missingness, and regenerate reports from frozen input selections.
- **Extensibility.** Add a formulation, suite, method or metric through typed contracts and registries. Keep solver and external benchmark types inside integration modules.
- **Operational scope.** Use a local, headless Python modular monolith, a single SQLite writer and bounded workers. Expensive optional solver, plotting and analysis dependencies are phase-gated.

## Phase 1 scope and exclusions

Phase 1 produces eleven linked specifications. Its scope excludes production code, algorithm implementation, benchmark execution, new benchmark measurements, the PanelFlow frontend and CAD pipeline, engineering threshold selection, and deployment or distributed orchestration. Candidate suites and methods in these documents describe planned coverage. Engineering rule values in later studies require authoritative sources and review.

## Expected outputs

Subsequent phases produce reproducible experiment manifests and result bundles, a curated panel benchmark suite, numerical and spatial checks of framework portability, comparative and ablation tables, figures, statistical summaries and application reports. Report feasibility and uncertainty alongside quality and cost. Claims are scoped to the registered formulations, sample, budget and rule profile.

## Specification map

| Question | Document |
|---|---|
| What can external ecosystems provide? | [Literature and framework review](LITERATURE_AND_FRAMEWORK_REVIEW.md) |
| How do modules and integrations fit? | [System architecture](SYSTEM_ARCHITECTURE.md) |
| What crosses module and storage boundaries? | [Data models](DATA_MODELS.md), [database design](DATABASE_DESIGN.md) |
| What can be compared, and on which instances? | [Algorithm catalog](ALGORITHM_CATALOG.md), [benchmark design](BENCHMARK_DESIGN.md) |
| How will outcomes and hybrids be judged? | [Evaluation methodology](EVALUATION_METHODOLOGY.md), [hybrid pipeline specification](HYBRID_PIPELINE_SPEC.md) |
| What gets built next and why? | [Implementation roadmap](IMPLEMENTATION_ROADMAP.md), [architecture decisions](ARCHITECTURE_DECISIONS.md) |
