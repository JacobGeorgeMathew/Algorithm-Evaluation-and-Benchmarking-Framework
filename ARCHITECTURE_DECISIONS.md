# Architecture decision records

Status **accepted for Phase 1 design** records the proposed baseline. Implementation feasibility gates are recorded as open items in the [roadmap](IMPLEMENTATION_ROADMAP.md#open-questions-and-gates).

## ADR-001 — Use IOHprofiler as the primary external integration

- **Context.** The project needs established black-box problems, oracle logging and analysis views.
- **Options considered.** Fully adopt IOHprofiler as the runtime/database, build benchmark functions and loggers internally, or use IOHprofiler through optional integrations.
- **Decision.** Use `ioh` for suitable suites and native optional logging, IOHdata for reference datasets and IOHanalyzer for compatible trace analysis. Canonical orchestration controls local runs.
- **Justification.** BBOB/PBO and validated historical trace tooling address the numerical study. Other tracks need independent decision audits, model-specific adapters and method cost accounting.
- **Trade-offs.** Two artifacts can describe one run, and log/loader version pairing requires maintenance.
- **Consequences.** Core runs without IOH/R. Pin integration versions, preserve format mappings and give scalar fixture parity explicit acceptance gates. [IOH review](LITERATURE_AND_FRAMEWORK_REVIEW.md#ecosystems-and-evidence)

## ADR-002 — Use COCO for complementary suites and data exchange

- **Context.** COCO provides established BBOB variants, methodology, observer tooling and archived datasets.
- **Options considered.** Use COCO as the sole integration, defer it completely, or adopt a complementary compatibility layer.
- **Decision.** Implement versioned scalar COCO data compatibility and select native COCO for biobjective experiments if funded by scope and parity checks.
- **Justification.** Allows external parity and biobjective coverage with native observer semantics, while preserving the primary IOH route for numerical controls.
- **Trade-offs.** Suite identities and observer values may differ in details across versions. Parser support can exceed usable view fidelity.
- **Consequences.** Maintain named fixtures and a format matrix. Archived observations retain provenance and missing fields. [COCO review](LITERATURE_AND_FRAMEWORK_REVIEW.md#coco-import-and-interoperability-feasibility)

## ADR-003 — Define canonical problem and solution models

- **Context.** Numeric vectors, geometric placement and solver decisions represent heterogeneous optimization problems.
- **Options considered.** One flattened vector schema, universal solver-model interchange, or a common envelope with typed domain payloads.
- **Decision.** Use CPM/CSM envelopes with versioned domain contracts, explicit reference and provenance fields, typed artifact references and independent scoring.
- **Justification.** Preserves domain semantics and allows families with different representations to share experiment infrastructure.
- **Trade-offs.** New formulations need schemas and independent evaluators in addition to adapters.
- **Consequences.** Version model semantics, keep authoritative and self-reported observations distinct, and audit hard constraints before interpreting quality.

## ADR-004 — Register capability-aware adapters

- **Context.** Methods vary in required information, budget controls, supported objectives and diagnostics.
- **Options considered.** Uniform ask/tell API for all methods, direct solver calls from orchestration, or phase-based explicit adapters.
- **Decision.** Use registered prepare/execute/normalize contracts, with declared compatible formulation and optional telemetry.
- **Justification.** Supports blocking solvers and incremental search using the same scheduling boundary, and lets compatibility checks reason about the actual encoding and constraints.
- **Trade-offs.** Each adapter must provide a capability profile, version-specific behavior and matching fixtures.
- **Consequences.** Core preflight rejects mismatches with reasons. Algorithm-private state is scoped to each binding and documented handoff.

## ADR-005 — Make hybrid pipelines methods with shared budget accounting

- **Context.** Stages may repair, refine, share candidates or consume different resource types.
- **Options considered.** Opaque external hybrid routines, a full workflow engine, or a small typed pipeline runner.
- **Decision.** Use versioned pipelines with explicit stage/transfer contracts, one root budget and staged addition of scheduling policies.
- **Justification.** Retains scientific attribution and supports fair stand-alone comparison.
- **Trade-offs.** Repeated calls and asynchronous schedules add telemetry and replay complexity.
- **Consequences.** Implement sequential scheduling first, followed by bounded memetic and solver-assisted variants. Cooperative policies must pass separate replay and resource gates.

## ADR-006 — Use SQLite for initial persistence

- **Context.** Phase 2 targets a local single-project workflow with potentially many read-mostly result queries.
- **Options considered.** Files alone, immediate PostgreSQL, or SQLite with separately hashed artifact bytes.
- **Decision.** Use SQLite as authoritative metadata/result storage, with transactions, normalized metrics and versioned artifacts. Use SQLAlchemy and Alembic behind repository ports.
- **Justification.** Reduces setup while supporting durable run attempts, referential integrity and portable exports.
- **Trade-offs.** Write throughput and local filesystem are constraints. Artifact backups must coordinate with a database snapshot.
- **Consequences.** Use a supervisor writer, enable foreign keys and use WAL locally. Verify replay, restore, single-writer throughput and sampling impact before considering PostgreSQL.

## ADR-007 — Build a modular monolith

- **Context.** Scientific workflows require clear ownership and consistent local environment capture.
- **Options considered.** Linear scripts, microservices, or one package with modular services and local workers.
- **Decision.** Build a modular monolith with a CLI and isolated worker processes under a local supervisor.
- **Justification.** Gives composition and cancellation boundaries with minimal deployment variance.
- **Trade-offs.** Scheduling and scaling remain bounded by local hardware.
- **Consequences.** Use typed ports and read models. Review isolation and storage only when measured workloads require it.

## ADR-008 — Use Python as the application language

- **Context.** Data modeling, orchestration, optimization bindings and statistical reporting span multiple native ecosystems.
- **Options considered.** Native C++ core, R-led tooling, or Python core with optional external tooling.
- **Decision.** Use Python for the core, and integrate compiled solver libraries and R analysis through isolated adapters or subprocesses.
- **Justification.** Provides a shared API ecosystem across typed models, engines, statistics and publications.
- **Trade-offs.** Native package support and cross-language reproducibility require environment tests.
- **Consequences.** Validate a Python 3.12 baseline and add dependencies incrementally. Pin library and native versions for performed experiments.

## ADR-009 — Keep canonical records separate from external formats

- **Context.** External benchmark formats represent targeted traces and can omit problem decisions, attempts, feasibility or hybrid structure.
- **Options considered.** Store everything in IOH/COCO formats, maintain a canonical copy and format-specific integrations, or exclude external exchange.
- **Decision.** Use versioned canonical JSON/CSV exports generated from SQLite and artifact references. Store imported data as provenance-bearing external observations and export only compatible semantics into native views.
- **Justification.** Preserves information needed for audit, replay and non-numerical problem studies.
- **Trade-offs.** Requires field mapping and explicit disclosure of lossy exchange paths.
- **Consequences.** Retain raw archives, mapping versions, parity fixtures and integrity hashes with any derived view.

## ADR-010 — Bind experimental claims to a declared track

- **Context.** A shared runtime interface does not establish comparability across formulations, budget units or information access.
- **Options considered.** One global ranking, per-algorithm native budgets only, or track-specific protocols.
- **Decision.** Register the shared decision/feasibility semantics, permitted data, primary resource axis, metric configurations and analysis plan per track. Use evaluation budgets for numerical controls and equal wall-clock budgets for heterogeneous spatial methods.
- **Justification.** Makes comparisons interpretable while recording honest native diagnostics and targeting practical effects.
- **Trade-offs.** Some candidate methods or archive entries will be excluded from particular analyses. Reports can show different conclusions across tracks and budgets.
- **Consequences.** Eligibility checks and failure treatment are part of the design manifest. Report feasibility, quality, uncertainty and costs with traceable denominators.
