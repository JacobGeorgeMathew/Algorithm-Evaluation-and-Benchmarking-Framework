# System architecture

A headless Python modular monolith owns the experiment lifecycle. A supervisor launches local worker processes for isolation, deadlines and resource collection. The supervisor and workers belong to the same package and deployment. SQLite is the local source of truth, with a content-addressed artifact store for larger payloads.

## Components and dependencies

| Module | Owns | Interface and permitted dependencies |
|---|---|---|
| Main controller / orchestrator | Run, resume, validate, analyze and export commands. Coordination and failure disposition. | Calls application services through typed ports. The composition root resolves implementations and optional dependencies. |
| Problem definition | CPM, formulation descriptors, evaluator registry and typed payload contracts. | `ProblemResolver.resolve(instance_ref)` and `Evaluator.validate_and_score(cpm, decisions, policy)`. Evaluator implementations stay independent of method adapters. |
| Benchmark suite and instance manager | Providers, generation, suite manifests/splits, compatibility-ready complexity descriptors and source provenance. | `load_suite(ref)`, `materialize(instance_ref)`, `generate(recipe, seed)`. Uses domain contracts and repository/artifact ports. |
| Algorithm management | Method and adapter registration, version and parameter validation, per-track capability checks. | `check(cpm, track, method, budget) -> CompatibilityReport`. Uses typed specs, adapter claims and registered preflight predicates that report explicit rejection reasons. |
| Algorithm adapter layer | Private search states and transformations, solver/native calls, telemetry and decoding. | `prepare(cpm, params, context, inputs) -> Prepared`, `execute(prepared, context) -> NativeOutcome`, `normalize(outcome, cpm, context) -> CandidateBatch`. Uses injected oracles/event sinks/budget leases and optional libraries. |
| Hybrid pipeline engine | Validate stage graphs/policies, transform inputs, schedule stages, account budgets and select final batches. | Implements the same method execution port as a stand-alone method. Uses adapters, stage transformations, budget/event ports and online evaluator when needed. See [Hybrid pipeline specification](HYBRID_PIPELINE_SPEC.md). |
| Experiment management | Freeze campaigns/configurations, plan seeded trials, assign immutable identities and restart attempts. | Use `compile(campaign) -> ExperimentConfig[]` and `plan_attempt(experiment_id)`. Uses registries, compatibility service and persistence ports. |
| Execution engine | Worker lifecycle, monotonic clocks, utilization sampling, shared counters, cancellation and timeout recovery. | `run_attempt(config, sink) -> RunResultDraft`. Supplies `RunContext` (deadline, budget lease, seeds, observable oracle, event sink, cancellation). Workers emit events through supervisor IPC. |
| Solution management | Accept normalized candidates, enforce decision schema, resolve lineage and checkpoint sets. | `record_batch(run, batch)` and `load_solution(ref)`. Uses canonical models and repository/artifact ports. |
| Evaluation | Independent decision validation, metrics, targets, applicability and evidence. | Use `audit(run, evaluation_profile_ref)` and `derive_metrics(input_snapshot, metric_profile)`. Uses problem evaluators and canonical repository interfaces. |
| Statistical analysis | Frozen input selection, estimands, blocks, tests, effects, intervals and provenance. | `analyze(analysis_plan, snapshot) -> AnalysisResult[]`. Pure computations over read-only snapshots. |
| Reporting and visualization | Publication tables, figures, HTML/PDF, CSV and canonical bundle export. | `render(report_spec, results, snapshot) -> ArtifactRef[]`. Uses analysis outputs and metric queries. |
| IOHprofiler integration | Optional IOH problem providers, search logging and external trace mappings, R analysis invocation. | Implements benchmark/oracle or exchange ports. IOH types stay here. R runs out-of-process with its own lockfile/container and versioned inputs. |
| COCO compatibility | Optional COCO providers, native trace/observer and imported observation mapping, independent postprocessing parity. | Same provider and trace interfaces, with explicit versioned format support. |
| SQLite persistence | Unit of work, normalized tables, migrations, artifact registration, snapshots. | Implements repository ports defined by consumers. No ORM dependency in domain models. |
| Configuration and logging | Strict YAML/JSON input, deterministic resolved JSON, logging levels and typed event schema. | Common utilities. Human logs complement structured events and have no role in reconstructing scientific outcomes. |

The catalog keys plugins by stable ID and version. Start with explicit registration in Python and validated parameter models. A new implementation registers contract versions, representation and per-track predicates, supported limits, output roles and diagnostics. Use entry points only when external packages need registration. The track owns problem semantics and allowed information. Adapters own method-specific encodings, including ordering or choices used by decoders.

## Dependency direction

```mermaid
flowchart LR
    CLI[CLI and composition root] --> App[Experiment services]
    CLI --> Impl[SQLite, artifact and provider implementations]
    App --> Domain[Canonical schemas and domain contracts]
    App --> Ports[Repository, execution, oracle and trace ports]
    App --> Eval[Independent evaluation]
    App --> Research[Statistics and reporting]
    Eval --> Domain
    Research --> Domain
    Research --> Ports
    Impl --> Ports
    Exec[Worker supervisor and hybrid scheduler] --> Ports
    Exec --> Domain
    CLI --> Exec
    Adapter[Algorithm adapters] --> Domain
    Adapter --> Ports
    CLI --> Adapter
    Impl --> External[IOH, COCO, optional R and PanelFlow PDM]
    Adapter --> Native[Optional solver and search libraries]
```

Model and port modules import neither persistence nor concrete adapters. Application services depend on ports. Implementations are wired at the composition root. Evaluation and statistical code read versioned snapshots and write derived records through services. Provider/evaluator sharing is limited to a problem specification or a separate oracle instance under a documented verification contract.

## Execution data flow

```mermaid
sequenceDiagram
    participant U as CLI
    participant O as Orchestrator
    participant R as SQLite writer
    participant W as Worker
    participant E as Independent evaluator
    participant S as Analysis/reporting
    U->>O: Load campaign and suite manifests
    O->>O: Resolve versions, parameters, compatibility and seeds
    O->>R: Persist frozen configurations and start attempt
    O->>W: Dispatch CPM and RunContext
    loop Candidate or stage checkpoint
        W-->>O: Emit candidate, resource prefix and lineage
        O->>R: Append event and checkpoint
    end
    W-->>O: Return normalized batch and stop details
    O->>R: Commit terminal execution and available candidates
    O->>E: Independently validate retained decisions
    E->>R: Commit audited scores, statuses and metrics
    R-->>S: Frozen input selection and result snapshot
    S->>R: Register analysis, report and export artifacts
```

1. Compile the cross-product of approved methods, suite instances, declared budgets and replication indices. Record rejected combinations separately as plan decisions. Dispatch only compatible configurations.
2. Allocate each attempt before work. Worker begins the method clock once the canonical input is available on the worker and before method-specific imports/setup. Charge preparation, solving, online scoring/selection, handoffs and canonical output creation. Track worker startup, repository/reporting overhead and post-run audit separately. Count algorithm-visible oracle calls at dispatch.
3. Emit typed events with monotonic elapsed time and measured counters. Persist trace sampling and which candidates were retained. Where an early stop leaves an audited checkpoint, analyze it under the declared policy and retain the stop status. Recovery creates another attempt with the same configuration.
4. Audit final outputs and retained trace candidates. If solver state has no trustworthy decision payload, retain diagnostics and mark candidate data missing. For an external benchmark function, audit through a fresh problem object plus independent shape/domain checks and fixture validation.
5. Export versioned canonical manifests and tables. Optional IOH/COCO trace artifacts retain their own provenance and mapping to canonical IDs/observations.

## PanelFlow and engineering boundary

```mermaid
flowchart LR
    P[PanelFlow engineering model] --> In[Versioned input PDM]
    In --> Mapper[Application adapter]
    Rules[Versioned rule profile and provenance] --> Mapper
    Mapper --> Suite[Canonical panel instance and evaluator]
    Suite --> Exec[Benchmark method execution]
    Exec --> CSM[Audited canonical placements and routes]
    CSM --> Out[Versioned output PDM candidate]
    Out --> Downstream[PanelFlow review, CAD and documentation]
```

Map stable component and terminal IDs, footprints, rails, zones, allowable orientations, envelope, keep-outs, connectivity and units to the selected formulation. Record frame conversions and constraint/rule mapping in input provenance. Map a selected placement or route back with stable IDs, original units and source result references. Reject ambiguous IDs, undeclared unit conversions and unversioned rules. PDM revision and sample fixtures are a Phase 6 dependency. CAD, live application data access and engineering approval are outside benchmark execution.

The Phase 6 PDM adapter provides versioned input and layout output. Portable campaigns embed versioned suite and instance definitions and use the regular catalog, planner, supervisor and SQLite repository. The worker uses the canonical slot decision and pipeline ports. The independent evaluator reconstructs physical geometry and adds channel measurements after the timed run. [Phase 6 interfaces](PHASE_6_PANEL_BENCHMARKS.md)

## Technology and incremental adoption

Phase 7 reports use a common audited snapshot, deterministic analysis and vector-rendering path. The portable bundle carries the resolved campaign, scientific data, renderer metadata and content-addressed blobs. Its replay path verifies the artifacts and can re-run the registered evaluators without SQLite. [Publication and replication assessment](PHASE_7_PUBLICATION.md)

| Phase | Proposed dependencies and rationale |
|---|---|
| 2 | Python 3.12 baseline subject to platform checks, Pydantic v2 for strict serialized contracts, SQLAlchemy 2 and Alembic for SQLite and migrations, pytest for contracts/recovery, standard library JSON, hashing, logging and subprocess primitives. Add safe YAML parsing only when interactive campaign configuration benefits from it. [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/), [SQLAlchemy 2](https://docs.sqlalchemy.org/en/20/), [Alembic](https://alembic.sqlalchemy.org/en/latest/) |
| 3 | NumPy and SciPy for numerical oracles, RNG and DE. Optional `ioh`, OR-Tools and pymoo in separate extras. Start with NumPy and small domain-specific code for constructive and local search baselines. Evaluate DEAP only if pymoo or custom operators cannot express the later chromosome mechanics simply. Add Pyomo and an explicitly pinned HiGHS backend when MILP comparisons justify it. [NumPy parallel RNG](https://numpy.org/doc/stable/reference/random/parallel.html), [SciPy DE](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.differential_evolution.html), [pymoo](https://pymoo.org/), [OR-Tools CP-SAT](https://developers.google.com/optimization/cp/cp_solver), [Pyomo](https://pyomo.readthedocs.io/en/stable/), [HiGHS](https://highs.dev/) |
| 4 | SciPy for tests, Statsmodels for corrections where useful, Pandas for report-ready tables, Matplotlib for static PDF/SVG and Plotly only for interactive HTML when needed. Evaluate psutil or a platform-specific process-tree sampler when validating resource instrumentation. Pin R/IOHanalyzer and any `cocoex`/`cocopp` fixture tooling separately. Select an HTML-to-PDF backend after a reproducible rendering check. |
| 5–7 | Add Shapely for polygon collision and clearance and NetworkX for graph checks or routing when those tracks begin. Enable the optional COCO provider for a separately approved biobjective track. |

Use a lockfile and extras per integration, capture native artifact versions, and verify clean installation of the core without solver or R dependencies. Detailed sequencing and unresolved gates are in the [implementation roadmap](IMPLEMENTATION_ROADMAP.md).
