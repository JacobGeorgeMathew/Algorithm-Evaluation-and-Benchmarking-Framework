# Phase 3 algorithm adapters

Phase 3 adds four stand-alone methods to the Phase 2 catalog, planner, CSM and SQLite workflow. The bundled campaigns are correctness demonstrations with a single replicate per comparison cell.

## Run the examples

Use the locked Python 3.12 environment. Install both optional groups with `--all-extras`, or install just the named `numerical` or `spatial` extra. The core install can validate and plan either campaign using the registered schemas.

```sh
uv sync --locked --python 3.12 --all-extras

uv run --locked --all-extras algorithm-benchmark validate examples/bbob_campaign.json
uv run --locked --all-extras algorithm-benchmark plan examples/bbob_campaign.json --database .benchmark/bbob.sqlite3
uv run --locked --all-extras algorithm-benchmark run examples/bbob_campaign.json --database .benchmark/bbob.sqlite3

uv run --locked --all-extras algorithm-benchmark validate examples/strip_campaign.json
uv run --locked --all-extras algorithm-benchmark plan examples/strip_campaign.json --database .benchmark/strip.sqlite3
uv run --locked --all-extras algorithm-benchmark run examples/strip_campaign.json --database .benchmark/strip.sqlite3

uv run --locked --all-extras python -m pytest -q
```

Both `run` commands emit canonical JSON snapshots, store decision artifacts beside SQLite and retain failed or limited attempts. Use `export EXPERIMENT_ID --database PATH` to read one saved result. Running again against the same database reuses terminal trials and recovers an interrupted locally owned attempt. Use a fresh database for a separate replay of the same config and seeds. A runtime failure is persisted with its details, and the CLI continues the remaining trials and returns status 1 after writing the snapshots. Invalid configuration is rejected before scheduling.

## Track A boxed BBOB

`bbob-phase3@1` contains f1 Sphere, f3 separable Rastrigin, and f8 original Rosenbrock, each at dimensions 2 and 5 on IOH instance 1. The `bbob-counted-box@1` track restricts all coordinates to the closed interval −5 to 5. The objective is the official offset-inclusive BBOB value returned by IOHexperimenter 0.4.2. Instances record the provider address and version. The evaluator creates a fresh IOH problem and recomputes the value after checking dimension and bounds. [BBOB definitions](https://coco-platform.org/testsuites/bbob/overview.html), [IOHexperimenter Python quickstart](https://github.com/IOHprofiler/IOHexperimenter/blob/master/ioh/README.md)

| Adapter | Settings and termination |
|---|---|
| `random-search@1` | Independent uniform draws in the box using a seeded NumPy PCG64 stream. Uses the full evaluation budget and returns the best observed vector. |
| `differential-evolution@1` | SciPy DE with an explicit seeded uniform population. Parameters include population size, `best1bin` or `rand1bin`, mutation, recombination and an optional generation cap. Uses one worker, immediate updating, zero convergence tolerances and disabled polishing. Stops on the objective cap, native convergence or the generation cap. Budgets that end during initialization or a generation return the best point already evaluated. [SciPy differential evolution](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.differential_evolution.html) |

A shared `CountedOracle` checks the cap at dispatch. A submitted call consumes a permit even if the provider fails. The ledger covers initialization and all DE objective calls. The result records the final call count and the first call at which its returned incumbent was observed. The independent audit invokes a separate IOH instance after execution. The runtime checks successful IOH call accounting and, when SciPy returns a complete result, compares its reported call count with the canonical ledger.

The native logging probe attaches an IOH `Store` and compares `current_y` and evaluation indices with the metered search. The provider retains the trigger for the lifetime of the attached logger. A separate probe checks IOH PBO OneMax maximization and native logging, without adding a PBO optimizer or comparison track. The normal plan persists canonical outcomes and the native count diagnostic. Native external trace exchange remains a later integration. [IOH 0.4 logging notes](https://iohprofiler.github.io/IOHExperimenter/upgrading.html)

## Track B integer-grid strip packing

`strip-fixtures@1` defines fixed-orientation rectangles, a fixed-width strip, an explicit height cap and nonnegative integer origins. Every rectangle must be placed exactly once inside the strip, with edge contact permitted. Both adapters minimize used height under the `strip-wall@1` wall-time protocol. The example uses two exact anchors with optimum height 3. The suite also includes the `strip-overfull` infeasibility control.

| Adapter | Settings and termination |
|---|---|
| `bottom-left@1` | Select the lowest feasible y then lowest feasible x using bottom/left edges and candidate positions from previously placed top/right edges. Uses input order or descending area with stable item-ID ties. Checks elapsed time during search and returns the last timely partial layout when blocked or limited. A blocked run records its unplaced items. |
| `cp-sat-strip@1` | OR-Tools CP-SAT uses integer origins and fixed-size intervals with `NoOverlap2D`, common containment bounds and a minimized height variable. Uses one solver worker and a deterministic projection of the experiment seed into its accepted range. An optional native deterministic limit supplements the wall allowance. [CP-SAT status and integer model](https://developers.google.com/optimization/cp/cp_solver), [OR-Tools model interface](https://or-tools.github.io/docs/python/classortools_1_1sat_1_1python_1_1cp__model_1_1CpModel.html) |

The independent evaluator checks item coverage, coordinate bounds and exact positive-area intersections, then recomputes height for complete placements. A partial placement receives an audit with a coverage violation. CP-SAT records its native status, bound, relative gap when defined, branches, conflicts, worker count, seed and solver timings. Native infeasibility can produce an attempt with diagnostics and no candidate.

Whole-method timing includes preparation, lazy imports, model building, solving and canonical normalization. CP-SAT receives the remaining wall allowance at solve dispatch. Its callback keeps fully captured decisions timestamped within the deadline. The runner also verifies candidate/checkpoint eligibility and records actual elapsed time and overrun. This local path uses cooperative checks and backend time limits. Loading a native library or a solver returning from a limit may overrun the envelope. A Phase 4 supervisor is required for hard process cutoffs and controlled timing studies.

## Shared execution and audit contract

`local_catalog` registers schemas, versioned metadata, providers, evaluators and adapter bindings. `Planner` checks formulation, input and budget-axis compatibility and resolves parameters before saving a trial. The adapter receives a CPM, validated parameters, the named seed, a resource context and an optional metered oracle. The local runner calls `prepare`, `execute`, and `normalize` without decoding native solver state. `AdapterResult` carries a termination reason, optional canonical batch and method diagnostics. The common repository and audit service persist and verify the result. Native diagnostics remain independent of audit data.

The implementation extends the existing attempt JSON with optional diagnostics, so the SQLite schema and Alembic revision remain compatible with Phase 2 databases. Runtime records include the realized optional package versions. The Phase 2 `fixture-run` command delegates to the same local runner and retains its recovery behavior.

## Verification

- The complete suite passed 99 tests on Python 3.12.16. Track tests cover deterministic seed behavior, numerical cap boundaries and DE generation termination, native IOH logging parity, known BBOB and strip solutions, spatial contact and feasibility, strict parameters, CP-SAT limits and status, persisted errors, and CSM round trips.
- The BBOB example audited 12 feasible results, each with exactly 61 counted objective evaluations. The strip example audited four feasible layouts, with height 3 on both exact anchors for both methods. Tests separately exercise the infeasibility control and a budget that ends before candidate delivery.
