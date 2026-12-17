# Phase 4 execution and analysis

## Reproduce the demonstrations

```sh
uv sync --locked --python 3.12 --all-extras
mkdir -p .benchmark/phase4-results
uv run --locked --all-extras algorithm-benchmark run examples/bbob_repeated.json --database .benchmark/phase4-results/bbob.sqlite3
uv run --locked --all-extras algorithm-benchmark report phase4-bbob-comparison@1 --database .benchmark/phase4-results/bbob.sqlite3 --analysis examples/bbob_analysis.json --output .benchmark/phase4-results/bbob-report
uv run --locked --all-extras algorithm-benchmark run examples/strip_repeated.json --database .benchmark/phase4-results/strip.sqlite3
uv run --locked --all-extras algorithm-benchmark report phase4-strip-comparison@1 --database .benchmark/phase4-results/strip.sqlite3 --analysis examples/strip_analysis.json --output .benchmark/phase4-results/strip-report
```

The examples use three repeats per method–instance cell. The BBOB protocol allows 61 objective calls and a 10-second secondary guard. The strip protocol allows three seconds. Both retain intermediate candidates. The example analysis plans are descriptive and scoped to the fixed study instances. They were chosen to exercise the workflow. Their small samples support demonstration-level estimates.

Verification on CPython 3.12.16 passed 112 tests. It covered a forced worker stop with an acknowledged objective submission and a durable checkpoint, first-attempt selection after recovery, fixed-seed decision replay, known statistics and scalar trace parity. All 36 BBOB trials used exactly 61 objective evaluations and returned feasible decisions. All 12 strip trials returned feasible height-3 layouts. Both databases passed integrity and foreign-key checks. Regenerating the BBOB report from the same persisted inputs produced byte-identical output.

Each report folder contains `index.html`, trial and summary CSVs, frozen input and analysis JSON, and SVG figures. The SQLite research-output record links the report files by checksum. The existing export command retrieves individual trial snapshots. To rerun the same seeds in a separate experiment collection, choose a fresh database. Running against the same database resumes the stored campaign. Exit code 1 identifies a runtime or audit failure in a saved trial and the command still writes the campaign snapshots. Invalid requests return status 2.

## Execution boundary and accounting

- The planner retains one immutable configuration and seed per replicate. The supervisor orders instance/replicate blocks and methods reproducibly using the campaign seed. Reordering the input method list preserves the plan and dispatch order. The single local writer owns attempts, checkpoints and audit persistence.
- Each CLI trial uses a fresh spawned worker with a one-thread environment for supported numerical libraries. The method clock starts at the ready handoff before method-specific imports, oracle setup, model build, search and normalization. Blocking checkpoint persistence is charged through the worker handshake. Worker startup, final artifact preparation and offline audit have separate diagnostics.
- The metered oracle reserves each evaluation at dispatch. For wall-guarded numerical runs the supervisor acknowledges submissions, so accepted attempts remain countable on a forced stop. A prior supervisor loss can leave the terminal counters unknown. Normal attempts record the worker's realized counters and CPU time.
- The wall guard combines the primary wall budget and any secondary runtime limit. A watchdog kills the worker process group at the deadline. Results stamped past the deadline are excluded, and actual elapsed time and overrun remain visible. The current runner targets local POSIX execution. Linux also links the worker lifetime to its parent, so abrupt supervisor loss kills its worker.
- The optional psutil sampler records the maximum sampled sum of worker-tree RSS, sample count and nominal 20 ms interval. Shared pages can contribute to more than one process. Missing monitoring data remains missing. Worker CPU time covers the worker process, including its threads.
- Each checkpoint commits its candidate, set and event together. Recovery keeps durable checkpoints and their audits, marks lost attempts, and allocates a new attempt with the same configuration. The primary report still selects attempt 1. A worker error can retain already committed candidates. Native solver statuses and diagnostics remain distinct from independent feasibility.

## Metrics and comparison design

Reports include planned counts, confirmed feasibility and the upper bound that counts unknown outcomes as feasible, resource consumption, target successes when targets are declared, conditional feasible objective values, reference gaps, constraints, and packing density and unused area. Run rows retain raw diagnostics. An independently audited candidate enters the observed trajectory only if its recorded resource prefix is eligible. Fixed-budget analysis carries forward the delivered outcome. Sparse first hits have interval bounds. An exhausted full-cap miss is right censored. Early incomplete traces and audit errors remain explicitly missing.

The comparison keeps budgets and tracks homogeneous. Method variants include their version and resolved parameter identity. Per-instance summaries contain sample size, mean, median, sample SD, IQR and extremes. Pairwise effects use differences between instance-level medians, or differences in proportions for feasibility. The percentile bootstrap resamples repeats within an instance. Resampling instances requires an explicit independent-instance assumption. Scope and excluded blocks appear in the frozen analysis output.

Optional inference is configured with `--analysis`. The current paired procedures are paired t, Wilcoxon signed rank and Friedman with within-block randomization. Pairwise tests in a declared family receive Holm correction. Friedman pairwise signed-rank comparisons require the symmetry declaration. Tests report paired standardized effects, rank-biserial correlation or Kendall's W where applicable. Library calls provide explicit Shapiro–Wilk and median-centered Levene diagnostics and independent-group Kruskal–Wallis with Cliff's delta. Degenerate or ineligible data produces an explicit status. The reports apply no automatic assumption tests or significance testing. [SciPy statistical functions](https://docs.scipy.org/doc/scipy/reference/stats.html)

The independent Pareto helper supports normalized minimization vectors with an explicit common reference. It computes exact 2D hypervolume and evaluates IGD, IGD+, additive epsilon and extent for matching objective dimensions. The initial tracks are scalar. Other domains require a registered formulation, independent audit and suitable metric inputs.

## External compatibility

| Path | Verified version and scope |
|---|---|
| IOHexperimenter and IOHproblem | `ioh` 0.4.2 creates the official BBOB functions. Search accounting, a native `Store` trace and fresh-instance audit were tested. The native Analyzer 0.4.2 writes JSON and a per-scenario `.dat` file with evaluation indices and raw gaps. [IOHexperimenter Python interface](https://github.com/IOHprofiler/IOHExperimenter/blob/master/ioh/README.md) |
| IOH scalar projection | `ioh-export` writes an Analyzer v2 tree per method variant. It projects independently audited improving checkpoints to raw BBOB gaps and carries the known best value to the recorded terminal evaluation when necessary. The sidecar maps runs back to canonical IDs and records exclusions. IOHinspector 0.4.0 loaded all runs and preserved the terminal budgets. [IOH data specification](https://iohprofiler.github.io/IOHanalyzer/data/), [IOHinspector](https://github.com/IOHprofiler/IOHinspector) |
| COCO scalar import | Standalone unconstrained BBOB directories with local `.info` and `.dat` entries. Native `bbob-new2` output from coco-experiment 2.8.4 matched cocopp 2.9.5 for evaluation count and reached/unreached targets. Legacy column ordering is exercised by a synthetic format fixture. The importer preserves raw source files, source IDs and recorded counts and leaves undocumented seeds, feasibility and terminations unknown. [COCO Getting Started](https://coco-platform.org/getting-started/) |
| R IOHanalyzer | `iohanalyzer-check` invokes the documented `DataSetList` loader locally when Rscript and IOHanalyzer are installed. This environment has no Rscript. The R-specific coverage remains unverified, and reports use Python. [R DataSetList reference](https://search.r-project.org/CRAN/refmans/IOHanalyzer/html/DataSetList.html) |

The framework rejects other COCO suites, linked files outside the selected directory, and malformed or ambiguous scalar logs. COCO fixed-target summaries use the archived best-over-time gap and recorded cost, with an explicit restart interpretation for ERT. The compatibility layer keeps imported observations separate from canonical audited trials. No transformations between IOH raw values, absolute objectives and COCO gaps are inferred from filenames.

```sh
uv run --locked --all-extras algorithm-benchmark ioh-export phase4-bbob-comparison@1 --database .benchmark/phase4-results/bbob.sqlite3 --output .benchmark/phase4-results/ioh
uv run --locked --all-extras algorithm-benchmark ioh-check .benchmark/phase4-results/ioh --target 1
uv run --locked --all-extras algorithm-benchmark coco-import path/to/local/coco-run --database .benchmark/phase4-results/external.sqlite3
```

## Remaining scope

R-specific loader and analysis parity require a suitable R installation. Biobjective COCO exchange, full Pareto comparison campaigns, distributed workers and final publication rendering remain follow-on work. The current reports are self-contained study folders with accessible HTML, SVG and data tables. Hybrid execution and the PanelFlow benchmark belong to later phases.
