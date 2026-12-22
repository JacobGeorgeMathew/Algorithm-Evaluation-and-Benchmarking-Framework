# Modular Algorithm Benchmarking and Evaluation Framework

**Phase 1 design specification with PanelFlow research alignment**

## Purpose

The primary research objective is to find and validate effective combinations of standalone and hybrid optimization algorithms for PanelFlow electrical panel physical layout generation. The journal study compares compatible methods for constraint-aware placement, multi-objective layout and placement with routing feedback. It asks which strategies are practically useful under declared engineering requirements, available compute and application priorities.

Random Search versus Differential Evolution on boxed BBOB and Bottom-Left versus CP-SAT on integer-grid strip packing remain framework validation tracks. Strip hybrid ablations and the Phase 6 synthetic panel results supply pilot and correctness evidence. Journal conclusions about PanelFlow require the application experiments and evidence specified in the [research experiment plan](RESEARCH_EXPERIMENT_PLAN.md).

## Research questions

| Question | Evidence required |
|---|---|
| Which placement methods deliver useful feasible layouts within PanelFlow's compute envelope? | Held-out panel instances, a shared placement formulation, independent hard-rule audits, target attainment, conditional wire proxy and end-to-end cost. |
| Which layout methods deliver useful trade-offs between wiring demand and engineering preferences? | Independently audited feasible Pareto sets, fixed indicator references and trade-offs assessed against declared use-case preferences. |
| Does routing feedback improve the chance of delivering a complete feasible panel? | A route-aware formulation and shared audit, matched open-loop controls, complete routing rates, routed length and feedback cost. |
| When does hybridization justify its cost? | Equal-total-budget standalone controls, matched-prefix ablations, stage traces and effect sizes across panel structures, budget regimes and reviewed perturbations. |
| Does the framework execute comparable methods reproducibly? | Numerical and spatial validation tracks with counted or timed limits, independent audits, artifact checks and repeatable analysis. |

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

The alignment refines formulations, candidate methods and experiments within the existing PDM adapter, canonical problem and solution models, capability-aware adapters, pipeline engine, SQLite and optional IOHprofiler integration. The study evaluates engineering-rule compliance within the declared model and supplies candidate layouts for engineering review.

## Expected outputs

Journal deliverables include versioned application suites, audited experiment bundles, standalone comparisons, hybrid ablations and a recommendation bounded by the registered formulation, data, budget and rule profile. A recommendation may differ by track, scale regime or engineering preference. Preserve unresolved, tied and unsupported comparisons in the results.

## Specification map

| Question | Document |
|---|---|
| What can external ecosystems provide? | [Literature and framework review](LITERATURE_AND_FRAMEWORK_REVIEW.md) |
| How do modules and integrations fit? | [System architecture](SYSTEM_ARCHITECTURE.md) |
| What crosses module and storage boundaries? | [Data models](DATA_MODELS.md), [database design](DATABASE_DESIGN.md) |
| What can be compared, and on which instances? | [Algorithm catalog](ALGORITHM_CATALOG.md), [benchmark design](BENCHMARK_DESIGN.md) |
| How will outcomes and hybrids be judged? | [Evaluation methodology](EVALUATION_METHODOLOGY.md), [hybrid pipeline specification](HYBRID_PIPELINE_SPEC.md) |
| What evidence will the PanelFlow paper need? | [Research experiment plan](RESEARCH_EXPERIMENT_PLAN.md) |
| What gets built next and why? | [Implementation roadmap](IMPLEMENTATION_ROADMAP.md), [architecture decisions](ARCHITECTURE_DECISIONS.md) |
