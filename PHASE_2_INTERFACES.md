# Phase 2 interfaces and verification

Phase 2 delivers a local Python package and one deterministic fixture. The fixture exercises the framework's contracts, persistence and independent audit with a two-dimensional bounded sphere. Its outcomes are correctness checks.

The Phase 3 local runner now also invokes registered benchmark adapters through the same planning, storage and audit interfaces. [Phase 3 adapters](PHASE_3_ADAPTERS.md)

## Install and run

The package requires Python 3.12 or later. The commands below use the committed `uv.lock` on Python 3.12. Runtime dependencies are Pydantic, SQLAlchemy and Alembic. pytest is in the development group. [uv lock and sync documentation](https://docs.astral.sh/uv/concepts/projects/sync/)

```sh
uv sync --locked --python 3.12
uv run --locked algorithm-benchmark validate examples/fixture_campaign.json
uv run --locked algorithm-benchmark plan examples/fixture_campaign.json --database .benchmark/fixture.sqlite3
uv run --locked algorithm-benchmark fixture-run examples/fixture_campaign.json --database .benchmark/fixture.sqlite3
uv run --locked python -m pytest -q
```

`validate` checks the campaign schema and selected suite, split, versions, parameter types and method compatibility. It writes a JSON summary. `plan` additionally creates or migrates SQLite, persists resolved definitions and one configuration per trial, and emits the plan with digests. Repeating it with the same scientific config defaults and equivalent ordering yields the same IDs and bytes. A changed immutable campaign or definition requires a new version.

`fixture-run` plans and runs the shipped fixture configurations, audits their persisted decisions and emits canonical snapshots. The default example returns one feasible candidate with objective `0.0` and one out-of-bounds candidate with objective `4.0`. Both carry a deliberately incorrect adapter diagnostic to check that independent scoring is authoritative. A second invocation reuses completed results and audits. It recovers an interrupted fixture by preserving the previous attempt and checkpoint and creating a retry.

`export EXPERIMENT_ID --database PATH` emits the persisted snapshot for one trial. Planning output contains the experiment IDs. Use `--artifacts PATH` to override the sibling `<database filename>.artifacts` directory on write and read. Standard output carries canonical JSON followed by a newline. Add `--log-level INFO` before the subcommand to view operational messages on standard error. Validation and persistence errors return a nonzero status.

The JSON snapshot includes its SHA-256 digest, configuration digest, immutable definitions, environment, attempts, events, canonical candidates and sets, audit details and a manifest of referenced blobs. Copy the JSON and the listed artifact paths relative to the artifact root to retain the complete decisions. Plan bytes and audited fixture outcomes are reproducible. Snapshot bytes also reflect the particular run IDs and observed timestamps. Re-exporting the same persisted results produces identical bytes.

## Domain and extension interfaces

| Module | Available interfaces |
|---|---|
| `models.common` and `models.problem` | Versioned identities and references, strict domain types, inline/artifact payloads, CPM, formulation, instance, track and suite contracts. |
| `models.solution` | CSM, candidate and set envelopes, resource prefixes, typed audit results and feasibility. Solver diagnostics belong to the candidate, with authoritative scores and rule outcomes stored in the assessment. |
| `models.method` | Algorithm definitions and capabilities, registered method/parameter metadata, compatibility result and validated pipeline stage/edge metadata. |
| `models.experiment` and `models.measurement` | Campaign, resolved plan, experiment configuration, run and event records, environment capture, metric definitions/observations and analysis metadata. |
| `serialization` and `planning` | `load_json`, `decode_model`, `canonical_json`, `sha256_json`, `derive_seed`, and `Planner.compile`/`Planner.persist`. |
| `registry.Catalog` | Register versioned definitions, instance/decision/parameter models, evaluators and adapter bindings. Resolve a CPM by instance ref and validate method eligibility against its track and budget. Adapter bindings can supply an additional compatibility predicate. |
| `ports` | Generic `prepare`/`execute`/`normalize` adapter protocol, evaluator, oracle, event sink, problem resolver and repository/artifact ports. |
| `evaluation.audit_attempt` | Independently decode retained decisions through the registered schema and audit them with the pinned evaluator and profile. Keep undecodable candidates with unknown feasibility and evidence. Preserve an assessment error for unreadable or corrupt artifact bytes. |

Register code bindings by `Ref(id, version)` in a composition root. Plugin-specific decision and parameter types belong in their registered models. Use `decode_model` for untrusted serialized data. It enforces an explicit schema version on top-level versioned envelopes and rejects unsupported versions. Nested typed records receive their declared version when omitted. Evolve a serialized format through an explicit, versioned upgrade path. Independent definition version changes express scientific data or formulation edits separately from serialized shape.

### Canonicalization and seed identity

`canonical-json-v1` uses UTF-8, Unicode scalar values, sorted object keys, and compact JSON with original array order. It rejects duplicate keys, unsupported values and nonfinite numbers. It retains the distinction between integers and floats, normalizes negative floating zero to `0.0`, and uses Python's shortest round-trip float spelling. It preserves Unicode spelling without normalization. This is a versioned Python profile.

The experiment ID uses the SHA-256 of the resolved configuration with its allocated ID excluded. Root seeds and derived seeds are 128-bit unsigned decimal strings. `seed-tree-v1` takes the first 128 bits of the canonical SHA-256 digest of the derivation tag, root, trial identity and stream label, encoded as decimal text. The trial identity includes versioned campaign, suite, instance, track and method, resolved parameters, budget, profiles and replicate index. Seeds and IDs are independent of dispatch and campaign input order. A retry uses the frozen configuration and seed, with a new run ID, attempt number and parent attempt reference.

## SQLite and artifact storage

`Database.migrate` runs the packaged Alembic migration on an empty database and is safe to invoke again. Foreign keys are enabled per connection. WAL, a busy timeout and immediate write transactions support short atomic writes. Use `Database.check_integrity` for both SQLite integrity and foreign-key checks. [SQLAlchemy SQLite documentation](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html), [Alembic connection-sharing recipe](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)

`Repository` stores an immutable typed definition registry and trial-to-definition links, plus attempt state, ordered events, same-run candidate lineage and solution set members, assessments, objectives and constraint results. It records a digest of the installed package source and the realized interpreter, SQLite, dependencies and platform. Assessment records retain prior failures. Transactional checkpoints either commit all candidate/event/relationship rows or roll back together. Export validates the artifact hashes and checks normalized set membership against its canonical record.

`ArtifactStore.put` streams to a temporary file, hashes and flushes it, and publishes it using exclusive hard-link creation on the local filesystem. Blob identity is SHA-256. An existing digest must verify before reuse. The database records a blob reference only after its ready file verifies. An interrupted database transaction can leave a complete unreferenced blob for later maintenance.

The fixture runner releases its POSIX advisory lock when the process exits, including abrupt process exit. After acquiring that lock, the next fixture invocation can mark the previous fixture-owned attempt as `worker_lost`, keep and audit its checkpoint, and allocate a new attempt. An unknown duration after process loss stays unknown. Package installation, planning, and model validation use platform-independent APIs. The exercised fixture ownership path targets local POSIX filesystems with hard-link and locking support.

## Verification and follow-on scope

- The Phase 2 suite passed 66 tests on CPython 3.12.16 with SQLite 3.55.0. A fresh environment installed the built wheel with locked runtime dependencies and ran the fixture through its packaged migration.
- Tests cover CPM and CSM invariants, Phase 1 JSON examples, strict JSON, digest and seed vectors, registries, invalid plans, WAL, migration idempotence, foreign keys, and checksummed artifact storage.
- Integration checks compare plan bytes across process hash seeds, recompute feasible and infeasible scores, and re-export the canonical snapshots. A subprocess exits with an already committed candidate checkpoint to verify recovery, attempt lineage and SQLite integrity. Another test verifies that a live fixture owner cannot be recovered by a competing process.
- The fixture owns its local attempt directly. General-purpose workers, budget enforcement, native solvers, executable hybrid scheduling, and statistical computation remain scheduled for later phases. Metric definitions and analysis envelopes are available for those integrations. The fixture has no PanelFlow or native benchmark dependency.

## File map

| Changes | Files |
|---|---|
| Package and dependency management | `.gitignore`, `pyproject.toml`, `uv.lock` |
| Domain models | `src/algorithm_benchmark/models/{__init__,common,problem,method,experiment,solution,measurement}.py` |
| Service and CLI | `src/algorithm_benchmark/{__init__,errors,serialization,ports,registry,planning,evaluation,fixture,cli}.py` |
| Database and artifacts | `src/algorithm_benchmark/storage/{__init__,database,repository,artifacts}.py`, `storage/migrations/env.py`, `storage/migrations/versions/0001_foundation.py` under the package |
| Example and tests | `examples/fixture_campaign.json`, `tests/{conftest,test_models,test_planning,test_storage,test_cli_integration}.py` |
| Documentation | `PHASE_2_INTERFACES.md`, `DATA_MODELS.md`, `DATABASE_DESIGN.md`, `IMPLEMENTATION_ROADMAP.md` |
