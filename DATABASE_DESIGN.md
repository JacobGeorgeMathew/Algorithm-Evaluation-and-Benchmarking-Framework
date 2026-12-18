# SQLite persistence design

SQLite is the canonical local source of truth. SQLAlchemy repositories and Alembic revisions implement a unit of work behind domain ports. IDs and immutable manifests can be exported independently of database-specific row identifiers. Large bytes may reside in an artifact store with mandatory registered references and checksums.

## Entity relationships

```mermaid
erDiagram
    PROBLEM_CLASS_VERSION ||--o{ PROBLEM_DEFINITION_VERSION : describes
    PROBLEM_DEFINITION_VERSION ||--o{ BENCHMARK_INSTANCE_VERSION : instantiates
    SUITE_VERSION ||--o{ SUITE_MEMBER : includes
    BENCHMARK_INSTANCE_VERSION ||--o{ SUITE_MEMBER : belongs
    ALGORITHM_VERSION ||--o{ PIPELINE_STAGE : powers
    PIPELINE_VERSION ||--|{ PIPELINE_STAGE : defines
    SUITE_MEMBER ||--o{ EXPERIMENT_CONFIG : selects
    CAMPAIGN_VERSION ||--o{ EXPERIMENT_CONFIG : freezes
    EXPERIMENT_CONFIG ||--o{ EXPERIMENT_RUN : attempts
    EXPERIMENT_RUN ||--o{ RUN_EVENT : records
    EXPERIMENT_RUN ||--o{ STAGE_EXECUTION : executes
    EXPERIMENT_RUN ||--o{ SOLUTION : yields
    EXPERIMENT_RUN ||--o{ SOLUTION_SET : yields
    SOLUTION_SET ||--o{ SET_MEMBER : contains
    SOLUTION ||--o{ SET_MEMBER : references
    SOLUTION ||--o{ SOLUTION_AUDIT : has
    SOLUTION_AUDIT ||--o{ OBJECTIVE_VALUE : produces
    SOLUTION_AUDIT ||--o{ CONSTRAINT_RESULT : produces
    ANALYSIS_SNAPSHOT ||--o{ STATISTICAL_RESULT : feeds
    ANALYSIS_SNAPSHOT ||--o{ REPORT : feeds
```

Within the persistence model, the problem class identity defines the general mathematical family. The definition version stores its concrete formulation, decision and instance schemas, evaluator, constraint and objective descriptors. CPM resolution composes that definition with a fixed instance. A new formulation or semantics change produces a new immutable definition version.

## Preliminary relational schema

Names below use singular table names. `*_version_id` is a foreign key to a row with unique `(stable_id, version)`. JSON columns hold validated immutable value objects where fields vary by formulation/plugin. Store digests of frozen documents and validate default-expanded JSON against the referenced schema.

| Tables and key constraints | Main fields |
|---|---|
| `problem_class`, `problem_class_version`, `problem_definition`, `problem_definition_version` | Stable identity plus immutable versions, category/name, class relationship, instance/decision/evaluator refs, rule profile, schema and formulation digest. A class may expose multiple concrete definitions. |
| `objective_spec`, `constraint_spec`, `reference_value` | Definition FK plus unique key for objective/constraint descriptors, order, sense, unit, evaluator key, hardness, priority and tolerance. Reference value ties to instance version and objective/indicator, with proof/source, artifact or JSON value. |
| `benchmark_instance`, `benchmark_instance_version` | Definition FK, inline typed input or artifact FK, complexity JSON, provider identifiers, rule provenance, units, source/license and checksum. |
| `suite`, `suite_version`, `suite_member`, `track_version` | Suite identity/version and manifest. Membership unique per suite version and instance version, with order/split/stratum. Membership may be assigned to one or several tracks through `suite_member_track`. Track pins scope, information policy, primary axis and distribution of expected outcomes. |
| `algorithm`, `algorithm_version`, `parameter_schema_version`, `parameter_set` | Family/name and immutable adapter metadata, capability/schema refs, versions and defaults. Content-addressed resolved parameter sets reference a schema. JSON keeps typed and nested parameter values. |
| `pipeline`, `pipeline_version`, `pipeline_stage`, `pipeline_edge` | Scheduler, budgets, policies and digest. Stage unique per pipeline version and key. Each references an algorithm version, default/resolved parameter set and port declarations. Edge FKs are scoped to that pipeline version and reference source/target port keys and transformation version. |
| `campaign_version`, `experiment_config`, `compatibility_decision` | Track design, suite/split/instance membership, exactly one algorithm or pipeline version, parameter-set FK when applicable, seed/replicate, budget/profiles/digest. Compatibility decision can record rejected plans even without an experiment. Stage overrides resolve to a frozen pipeline version or to explicitly frozen per-stage parameter mappings. |
| `execution_profile_version`, `environment_manifest`, `evaluation_profile_version`, `metric_profile_version` | Requested resource or evaluation rules and realized hardware, software, OS, lockfile, source revision, versions, timestamps and artifact/digest references. The metric profile references the definition versions and frozen parameters in use. |
| `experiment_run` | Experiment FK, attempt ordinal, parent attempt FK where applicable, environment FK, state and terminal reason, original UTC times, monotonic measured duration, resource totals, candidate availability and error information. Unique attempt ordinal per experiment. Science endpoints come from versioned assessments. |
| `stage_execution`, `stage_exchange`, `run_event` | Stage refs, same-run parent, invocation index, timestamps/metrics, state and stop detail. Exchange records source/target stage and payload plus transformation version and charge. Events unique on run and sequence, optionally stage FK of same run, with typed payload, resource prefix and severity for logs. |
| `solution`, `solution_lineage`, `solution_set`, `set_member` | Candidate, source stage, decision schema and inline payload/artifact, resource prefix, same-run parent relations and native diagnostics. Role, ordinal and checkpoint for sets, ordered members unique by set and solution. Cross-run shared-prefix evidence uses explicit provenance refs or exchange inputs. |
| `run_assessment`, `solution_audit`, `objective_value`, `constraint_result` | Audit lifecycle and evaluator/profile versions, solution feasibility and evidence. Objective values key by audit/objective. Constraints key by audit/rule/evaluated subject (including a sentinel for global rules). Derived re-audits have separate assessment IDs and do not replace earlier results. |
| `metric_definition_version`, `run_metric`, `stage_metric`, `solution_metric`, `set_metric`, `suite_metric` | Typed subject FK, assessment or snapshot/version, unit/value or typed data, status, axis/bounds for censoring and optional checkpoint/target key. Uniqueness covers subject, assessment or snapshot, definition, checkpoint and target using explicit sentinels for absent key dimensions. |
| `artifact`, `external_trace_import`, `external_observation` | Hash, size, media type and path keys, source checksum/license, external format/version, original experiment/run keys, parser mapping and missing fields. External observations can link to registry refs with provenance. |
| `analysis_plan_version`, `analysis_snapshot`, `snapshot_run`, `snapshot_external_observation`, `statistical_result`, `report`, `report_artifact` | Frozen plan and data selection, included attempt/assessment and optional external observation IDs, snapshot/input hash, test/estimates/uncertainty/versions, rendering metadata and linked output artifacts. |

Foreign keys have restricted deletion semantics for published inputs and results. Use scoped composite foreign keys for same-run and same-pipeline relationships. On normalized objective and constraint rows validate descriptor membership against the run's resolved definition, including any instance-level bound rule parameters. Use `TEXT` for stable identifiers, controlled state names, UTC timestamps and JSON objects. Use `INTEGER` for counts and nanoseconds. Use `REAL` for finite continuous fields, with typed canonical values preserving exact integer/decimal semantics where necessary. Choose scaled integer or validated decimal text for exact numeric quantities outside SQLite's safe range. Track states and units at the domain boundary. Derive exporter convenience fields via queries.

### SQLite starting DDL

The example covers the trial/attempt/event and candidate-set spine. The first migration expands identity, version and membership references documented above. The `config_json` checkpoint is the exact resolved config, and normalized FKs/indexes added to the migration enable selection without parsing it. Application validation covers hash width, registered events, same-definition contracts and state transitions.

The implemented Phase 2 revision uses one `definition` table keyed by kind, stable ID and version, with `experiment_definition` foreign keys for the chosen versions. This lets the initial schema store strict registered manifests before query patterns justify dedicated tables for each definition family. It normalizes run, checkpoint, lineage, set membership, assessment, objective and constraint records. The broader tables above remain the target for later analysis and execution phases. [Phase 2 interfaces](PHASE_2_INTERFACES.md#sqlite-and-artifact-storage)

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE experiment_config (
    experiment_id TEXT PRIMARY KEY NOT NULL,
    config_sha256 TEXT NOT NULL UNIQUE,
    config_json TEXT NOT NULL CHECK (json_valid(config_json))
);

CREATE TABLE experiment_run (
    run_id TEXT PRIMARY KEY NOT NULL,
    experiment_id TEXT NOT NULL REFERENCES experiment_config(experiment_id),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    state TEXT NOT NULL CHECK (state IN ('planned', 'running', 'terminal')),
    termination_reason TEXT CHECK (termination_reason IN
        ('completed', 'budget_exhausted', 'time_limit', 'cancelled', 'error', 'worker_lost')),
    started_at TEXT,
    finished_at TEXT,
    elapsed_ns INTEGER CHECK (elapsed_ns >= 0),
    CHECK ((state = 'terminal') = (termination_reason IS NOT NULL)),
    UNIQUE (experiment_id, attempt)
);

CREATE TABLE run_event (
    run_id TEXT NOT NULL REFERENCES experiment_run(run_id),
    seq INTEGER NOT NULL CHECK (seq >= 0),
    elapsed_ns INTEGER NOT NULL CHECK (elapsed_ns >= 0),
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    PRIMARY KEY (run_id, seq)
);

CREATE TABLE solution (
    solution_id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL REFERENCES experiment_run(run_id),
    decision_schema_id TEXT NOT NULL,
    decision_ref_json TEXT NOT NULL CHECK (json_valid(decision_ref_json)),
    UNIQUE (run_id, solution_id)
);

CREATE TABLE solution_set (
    set_id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL REFERENCES experiment_run(run_id),
    role TEXT NOT NULL CHECK (role IN ('final', 'incumbent', 'population', 'pareto_front')),
    event_seq INTEGER,
    UNIQUE (run_id, set_id),
    FOREIGN KEY (run_id, event_seq) REFERENCES run_event(run_id, seq)
);

CREATE TABLE set_member (
    run_id TEXT NOT NULL,
    set_id TEXT NOT NULL,
    solution_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (run_id, set_id, solution_id),
    UNIQUE (run_id, set_id, ordinal),
    FOREIGN KEY (run_id, set_id) REFERENCES solution_set(run_id, set_id),
    FOREIGN KEY (run_id, solution_id) REFERENCES solution(run_id, solution_id)
);

CREATE INDEX ix_run_state ON experiment_run(state, experiment_id);
CREATE INDEX ix_set_member_solution ON set_member(run_id, solution_id);
```

## Transactions and recovery

- Enable foreign key enforcement on every connection, configure WAL on local storage, set a busy timeout and use one serialized writer with short batches. Workers cannot write directly to SQLite. Concurrent reporting uses short, stable read snapshots. Release transactions before rendering. A restart checks supervisor ownership and marks orphaned attempts `worker_lost`. A retry inserts a new attempt. Use unique keys and atomic conditional state transitions to prevent duplicate dispatch or event replay. [SQLite foreign keys](https://www.sqlite.org/foreignkeys.html), [SQLite WAL](https://sqlite.org/wal.html)
- Freeze definitions before planning. An attempt starts with a durable row and makes checkpoint events visible after each committed batch. An event that references a solution/checkpoint commits with that entity or after its durable registration. Commit terminal execution and available outputs atomically. Audit uses a separate idempotent unit of work keyed by assessment and targets. It records failure explicitly if validation cannot finish. Reanalysis references new derived rows and does not rewrite canonical inputs or earlier audits.
- Recommended indexes include component FKs, unique digest/identity lookups, scenario filters on suite membership, config filters on track/instance/method/budget, run terminal status, event time/sequence, stage execution requests, candidate audit status and metric/report queries by definition and version. Confirm indexed access with actual Phase 4 query plans. Avoid unnecessarily indexing large JSON blobs.
- Deterministic bundle export freezes a manifest of record IDs and immutable versions, event high-water marks where needed, attempt-selection policy, assessments, query configuration and checksums. Treat analysis artifacts as reproducible derivatives. Keep the freeze ID in every output table and report.

## Artifact lifecycle and portability

Phase 4 adds `research_output` and `research_artifact` in revision `0002_research_outputs`. A comparison records the frozen input digest and analysis policy with foreign keys to source JSON, result tables and generated figures. External imports retain canonical observations with foreign keys to original COCO metadata and traces. This provides reproducible derived results without duplicating trial, event and audit records. [Phase 4 result contracts](PHASE_4_EXECUTION_AND_ANALYSIS.md#metrics-and-comparison-design)

Revision `0004_panel_measurements` adds a canonical JSON object to `solution_audit` for independently computed domain measurements, including per-rail widths and net paths. Existing audits receive an empty object, which their canonical export omits. Objectives and constraint violations remain in their relational tables. Panel inputs and rule profiles are frozen in versioned instance definitions and carry content digests. [Phase 6 storage contracts](PHASE_6_PANEL_BENCHMARKS.md)

Revision `0003_pipeline_stages` adds `stage_execution`, `stage_candidate` and `stage_exchange`. Composite foreign keys constrain the parent stage, emitting stage, candidate and receiving stage to the same attempt. Running stage records and their root events commit together. The terminal transaction closes outstanding stages after cancellation or loss and preserves any previously committed candidate. Hybrid reports use existing research outputs for frozen stage and ablation tables. [Phase 5 persistence and accounting](PHASE_5_HYBRID_PIPELINES.md#execution-and-accounting)

Use content-addressed paths (e.g. `sha256/<prefix>/<digest>`) rooted at the project artifact directory, with streamed hashing and atomic promotion from a staging file after flush. DB transactions register only ready, checksum-verified files. Interrupted writes may leave unregistered bytes, which can be cleaned after checking references and retention policy. Deduplicate identical bytes, verify hashes on retrieval and vacuum artifact orphans separately from SQLite. Use size thresholds defined by ingestion performance and report needs. Inline small JSON decisions and store larger candidate traces, geometry, compressed solver logs, native archives and PDF reports in files. Backup via a consistent SQLite snapshot plus referenced blobs and manifest. Run an integrity and restore check.

Keep database-specific pragmas, migrations and JSON operators inside infrastructure code. Model IDs, constraints and transaction boundaries portably. For PostgreSQL, evaluate JSONB for queryable payloads and move from single-writer discipline to transaction/locking semantics that preserve idempotence. Validate migration by exporting/importing a frozen bundle, diffing identities, row-derived metrics and artifact hashes, verifying constraints, and producing the same report-source data. Cluster/distributed execution requires a separate scope decision.
