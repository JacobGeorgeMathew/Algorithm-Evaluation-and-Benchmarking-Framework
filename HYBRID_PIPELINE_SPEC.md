# Hybrid pipeline specification

A hybrid is a registered method with an immutable graph, scheduler, allocations, handoff mappings and selection rule. It consumes one canonical instance and follows the same experiment protocol and audit as every stand-alone method on that track. Each execution has one run ID. A run contains many stage executions and one or more stored candidate sets.

## Pipeline types and planned delivery

| Type | Control and example | Planned coverage |
|---|---|---|
| Sequential | A directed acyclic stage graph declares successor dependencies. | Bottom-Left supplies a feasible layout to grid-based simulated annealing. |
| Memetic | A GA calls local search at configured generation boundaries. The definition identifies the parent, child, cadence and invocation limit. | Bounded swap descent returns a chromosome to the GA for improvement-gated reinsertion. Local invocations have nested IDs and leases. |
| Solver-assisted | GA candidates feed a model-based repair or refinement stage. | CP-SAT receives versioned coordinate hints and optimizes the unchanged integer strip formulation under its remaining lease. |
| Cooperative | A deterministic schedule specifies exchange sources and agent turns. | Two annealing agents run round-robin with one retained incumbent per source agent. Concurrent agent execution remains a future extension. |

The initial schedulers run the common wall-time protocol and are used in the executable strip ablation study. See [Phase 5 execution, experiments and report](PHASE_5_HYBRID_PIPELINES.md).

## Stage contract

A stage definition has a stable stage ID inside the pipeline version, method/transform refs, resolved parameter profile, typed input and output ports, allocation limits, trigger and retention policy. Port types include an audited or unaudited placement, route, population, Pareto archive, hint, or method-specific opaque state scoped to a named adapter contract and version. A candidate transfer records role, schema/frame, source stage execution, entity IDs, lineage and content hash. Register each transformation and its declared inputs/outputs, scale rules, cost scope, and whether it preserves decisions and problem semantics.

Preflight verifies graph references, acyclicity for finite sequential graphs, bounded repeats for nested or cooperative scheduling, method compatibility with the formulation, port contracts, and feasibility requirements. A stage can receive an infeasible or partial candidate as a repair input if its contract says so. A hint may be incomplete if the target adapter supports it. Native checkpoints require matching method versions and compatible native state. Runtime preconditions can reject or skip a stage with a structured reason.

For each stage invocation, create `stage_execution_id` with optional parent ID, stage definition ID and invocation index. Emit `scheduled`, `started`, `checkpoint`, `handoff`, and `finished` events as applicable. Persist actual stage state (`completed`, `budget_exhausted`, `time_limit`, `cancelled`, `error`, `skipped`), input/output artifact refs, charged resources, wall start/end relative to the root clock, selected candidate IDs, native stop details and failure/recovery decisions. Repeated triggers and transfers use stable invocation and event sequence IDs. Method stage runs in a stand-alone ablation reference the same implementation version as the corresponding stage, where applicable.

## Budget allocation and enforcement

1. The root context owns the monotonic deadline and, for counted tracks, an atomic permit counter. A stage receives a lease clipped to the root remainder and its configured allocation. Optional redistributions follow a versioned policy with recorded original/actual allocations. Hold an explicit finalization reserve where hard deadlines require it.
2. Charge method-specific preprocessing, transformations, online validation, stage orchestration, repair, refinement, gating checks and final decoding/selection to the method. Attribute handoff time to a named event/scope or explicit stage. Stand-alone methods follow the same accounting. Independent offline audit and report overhead are outside the method boundary and measured separately.
3. Count each algorithm-visible objective query on the root ledger. Under concurrency, reserve permits for batches before dispatch and return only unspent reservations. Record submitted and failed calls separately. If a stage uses native limits without equivalent oracle calls, schedule it under a wall-time protocol. Stage iterations, ticks and nodes remain diagnostics.
4. Before launching a solver, relay the smaller enforceable time cap and stage deadline. Use cooperative cancellation where possible and a supervisor-enforced hard stop if the worker cannot return. Log actual overshoot and why it occurred. After expiration, accept only checkpoints previously available within the prescribed cap for fixed-budget outcomes. Resource telemetry retains actual elapsed time.
5. Under sequential scheduling, stage durations plus handoff and method-level overhead explain root elapsed time. Under nesting and concurrency, record inclusive and exclusive accounting scopes to avoid double-counting. Root wall time measures the span of elapsed time, with overlap counted once. Root CPU and memory cover the process tree under the same thread and memory envelope used for baselines.

## Handoffs, failures and outcome

```mermaid
sequenceDiagram
    participant P as Pipeline scheduler
    participant A as Constructive adapter
    participant T as Versioned transfer
    participant B as Refiner adapter
    participant L as Ledger and event sink
    P->>L: Open root deadline and stage lease
    P->>A: Execute on canonical instance
    A-->>L: Publish durable candidate checkpoint
    A-->>P: Return canonical candidate and status
    P->>T: Check eligibility and transform placement
    T-->>P: Return typed hint or structured error
    P->>B: Execute with remaining lease and hint
    B-->>L: Publish feasible/infeasible candidate events
    B-->>P: Return incumbent and native status
    P->>L: Publish selected set, charges and disposition
```

Store stage-boundary candidates and audited incumbents at the declared cadence. Retain population snapshots only at scheduled checkpoints or via bounded artifact retention. Preserve actual point of availability, parent candidate IDs, origin/receiving stage and counter prefix. Large artifacts use the same transactional registration as standard runs. A transformed hint is recorded alongside its source and settings. Avoid promoting an opaque native claimed objective into a canonical metric.

Default failure policy preserves the last eligible checkpoint and records each missing/failed/skipped stage. If a failed required stage changes the method outcome, retain the failed root status even when a fallback solution survives. A declared recovery step can finish a run with a fallback and records that branch. A successful pipeline marks what it actually executed. Retries must remain within the original shared budget if they are part of the method. A whole-run retry creates a separate attempt and follows the common analysis selection policy. Independently verify selected outputs at the end. Audit intermediate sets used for attribution or target hits. During the run, if selection or stage scheduling depends on validation, invoke the evaluator through a charged online path. Freeze the selection rule (single-objective feasible-first ranking with tie break, or Pareto archive policy). For a malformed or missing final output report it explicitly and preserve candidate/stage evidence.

## Ablation design

- **Equal total budget.** Compare GA, GA plus local search, and GA plus local search and CP-SAT repair on the same instance pool, split, caps, resources and shared inputs. Treat each variant as a method with its own immutable IDs and a declared tuning allowance. Let the simpler variant use its full budget where its search policy allows. Add MaxRects-only and SA-only or CP-SAT-only comparators where compatible with a sequential experiment. Give every variant the same starting information or document its initialization as a charged method component.
- **Matched prefix.** Use saved, audited, independently generated prefixes with explicit IDs to compare refinement versus a continuation control. Either charge the full prefix to each method or report the result as a separate conditional stage experiment. Match prefix allocation/seed and start states across branches where possible. Record reused parent IDs and block statistical uncertainty by shared prefix family/instance.
- **Stage evidence.** Store before/after feasible state, feasible objective change, Pareto indicator changes when applicable, first feasible stage/target identity, incremental wall/CPU/evaluation cost, transfers and failures. For a one-stage change keep other settings fixed in the controlled study. Also report the resource-reallocation effect in the equal-budget study. Show feasibility transitions for candidates without a defined quality gap. Stage-to-stage progress alone mixes extra compute with the component effect.
- **Analysis.** Predefine hypotheses and practical improvement thresholds. Estimate paired effects across instance blocks with uncertainty, record unknown/failure outcomes, correct the planned contrast family, and publish both final effectiveness and computational trade-offs. See [Evaluation methodology](EVALUATION_METHODOLOGY.md#statistical-workflow).

## PanelFlow hybrid candidates

Every stage must first pass standalone runs on its target formulation and resource policy. A partitioner, repair operator or local refiner that consumes fixed inputs must additionally pass an independently runnable stage harness with audited outputs. Publish its meaningful standalone comparator, such as local descent from the standard initializer or a partition followed by a pinned layout constructor. Strip operators and pilots provide test patterns. PanelFlow methods need their own canonical decisions, independently verified move/decoding behavior and versioned handoffs.

| Candidate | Formulation, handoff and feasibility gate | Controls and priority |
|---|---|---|
| Bottom-Left → SA | Constraint-aware placement. Convert a complete audited slot assignment to the same state vector used by SA. Relocations and swaps must honor mounts, required zones and envelopes. A blocked prefix may use a declared common fallback or end with its partial outcome. | Required. Bottom-Left, SA with its standard initialization, and charged Bottom-Left prefix followed by SA versus a prespecified continuation control. |
| MaxRects → SA | Constraint-aware placement on the same state set or the declared rectangular stratum. Transfer component IDs and matched anchors. Validate free-space, clearance and mount semantics before accepting the prefix. | Required where the MaxRects gate passes. Standalone MaxRects, standalone SA and the matched-prefix refinement contrast on the eligible blocks. |
| GA + local search | Scalar placement. Perform bounded descent on selected decoded candidates at fixed generation boundaries. Use a reversible mapping or a declared genotype reinsertion rule, and charge decoding, re-encoding and selection. | Required. GA with the local callback disabled, standalone local descent from the standard initializer, and equal-budget plus sampled matched-prefix comparisons. |
| GA → CP-SAT | Scalar placement. Send audited states as hints to the equivalent cold model. If repair of partial candidates is tested, use a separately registered repair operator, field coverage policy and proven same hard rules. | Required as solver-assisted refinement. Compare GA and cold CP-SAT, then compare hinted versus unhinted solves with identical prefix and remaining lease. |
| NSGA-II + local search | Multi-objective layout. Use bounded local moves with vector reevaluation and feasible nondominated archive admission. Declare crowding, tie handling, invocation allocation and population reinsertion. | Required after the Pareto pipeline gate. Compare NSGA-II without local search, an independent archive local-search control, and equal-budget solver-sweep and matched-prefix controls. |
| NSGA-II → CP-SAT | Multi-objective layout. Pick diverse archived points by a frozen schedule. Use a declared epsilon bound with the other objective or a separately labeled feasibility repair, audit the vector and merge nondominated candidates. Charge all solver calls. | Gated extension. Compare standalone NSGA-II, the cold epsilon sweep, and matched archive inputs with identical solve allocations. The full Pareto gate applies. |
| SA → CP-SAT | Scalar placement. Hand off a feasible incumbent as a verified hint. A bounded fixing neighborhood can be tested as a separately versioned refinement with audited scope and release rule. | Gated extension. Compare SA and cold CP-SAT and measure the marginal hint effect after a shared SA prefix. |
| Graph partitioning → GA or SA | Placement candidate. Minimize the sum of declared connectivity weights crossing clusters under a chosen load-balance policy. Turn clusters into preferences or seed/order hints. The final optimizer enforces all global mount, zone, clearance and net rules. A hard region split changes the decision domain and needs a separately scoped formulation. | Gated extension. Validate the partition stage and seed mapper first. Compare unpartitioned GA or SA and a partition plus pinned constructor where meaningful. Include graph build and partition cost. |
| Placement optimization + routing feedback | Routing-aware layout. Route each eligible placement using the same pinned graph and baseline router. Return typed net failures and bottlenecks tied to the candidate and rule/graph versions. Revise a placement through bounded steps and re-route it. Retain independently audited jointly feasible checkpoints. | Required for Track 3 after approved routing data, standalone router and move tests. Compare the same optimizer followed by the same router with feedback disabled, and a charged common-prefix branch with the same continuation lease and routing opportunities. |

**Pareto pipeline gate.** The current executor preflights a scalar feasibility-first selection policy. Use a versioned feasible archive and archive-aware handoff/selection policy before enabling the two multi-objective hybrids. Test ties, duplicates, dominance, deadlines, partial failure, lineage and replay across nested invocations. Keep candidate vectors, archive membership, selection policy and decision provenance in the existing canonical sets and stage records.

**Routing feedback gate.** Register standalone route evaluation and route generation separately. Pass placement and route candidate IDs, endpoint/graph versions, feasibility, diagnostics and any congestion signal through typed ports. Feedback guides search while the common hard-rule evaluator decides feasibility. Count route calls, invalidation/recomputation, repairs, final route selection and transfer costs. An earlier validated complete placement-and-route result can survive a failed later step. Placement-only or partial route outputs remain visible as diagnostics. Bounded serial turns and existing stage records are sufficient for the initial study. [Track formulations](BENCHMARK_DESIGN.md#panelflow-application-benchmark-design)
