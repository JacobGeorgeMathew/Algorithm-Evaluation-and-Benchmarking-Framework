# Phase 7 publication and validation assessment

The release candidate packages the framework, fixed pilot studies and their verification workflow. This assessment separates archived experimental observations, new execution replays and engineering or methodological work that still needs evidence.

## Validation findings and changes

| Area | Validation and disposition |
|---|---|
| Canonical problem and solution models | Reconstructed CPMs and CSMs from archived definitions, checked configuration and snapshot digests, schema and version references, lifecycle and artifact coverage. Re-scoring uses the same independent evaluator interface as a normal attempt. |
| Adapters and benchmark definitions | Verified registered boxed IOH objectives and counted progress, exact strip anchors, and synthetic panel geometry and route measurements. Inputs, versions and adapters remain interchangeable only within declared capabilities. |
| Hybrid scheduling | Checked frozen stage method versions, invocation order, handoff checksums and output lineage. Corrected stage comparisons so the best incoming audited objective respects minimization or maximization. |
| Execution and recovery | The supervisor still charges method preparation and blocking progress overhead. A rejected terminal batch now leaves a durable error attempt and retains previously committed checkpoints. Recovery, ownership and budget checks remain exercised by the test suite. |
| Evaluation and statistics | Errors without eligible decisions now yield unknown feasibility. Unknown candidate audits cannot be used to infer target censoring. Fixed-suite comparisons with one observation per cell omit unsupported run-resampling intervals. Report panels enforce the whole comparison protocol, and distinguish different instance revisions. |
| SQLite and artifact integrity | Backup copies migrated from the earlier schemas and matched their frozen snapshots exactly. Verified candidate SHA-256/size checks and complete prior assessment sets. Tampered portable artifacts fail before a report is reproduced. |
| External tools | Normal numerical trials use IOHexperimenter with an independent fresh-instance audit. Native scalar IOH and COCO compatibility remains scoped to the versions and formats in the exchange tests. Imported COCO observations preserve original logs separately. |
| Publication and reproducibility | The renderer now writes HTML, a multipage PDF, vector SVG and PDF plots, CSV, canonical JSON and a verified data bundle. Canonical CSV encoding orders nested input fields consistently after a JSON round-trip. Replays can select original trial IDs and can re-score archived results without SQLite. |

## Experiment and report inventory

All published study folders use the exact Phase 4–6 frozen snapshots from the documented source archives. Archive selection used the verified Phase 4 runs, the documented Phase 5 comparison, and the final Phase 6 pilots. Earlier smoke runs and duplicate report renderings remain separate. The archive driver makes SQLite backups, compares each exported snapshot with the old report input and writes the Phase 7 presentation from those checked inputs.

| Study | Frozen trials | Fresh selected replays | Publication |
|---|---:|---:|---|
| Numerical black-box, six BBOB function/dimension blocks | 36 | 36 | [HTML](.benchmark/phase7-publication/reports/numerical/index.html) · [PDF](.benchmark/phase7-publication/reports/numerical/report.pdf) |
| Structured spatial, two exact strip anchors | 12 | 12 | [HTML](.benchmark/phase7-publication/reports/spatial/index.html) · [PDF](.benchmark/phase7-publication/reports/spatial/report.pdf) |
| Hybrid comparison, two strip instances and seven prespecified contrasts | 40 | 10 | [HTML](.benchmark/phase7-publication/reports/hybrid/index.html) · [PDF](.benchmark/phase7-publication/reports/hybrid/report.pdf) · [Ablation report](.benchmark/phase7-publication/reports/hybrid/ablations.html) |
| Electrical panel, six synthetic cases, scalar | 36 | 6 | [HTML](.benchmark/phase7-publication/reports/panel/index.html) · [PDF](.benchmark/phase7-publication/reports/panel/report.pdf) |
| Panel wire and zoning, three synthetic cases | 12 | 4 | [HTML](.benchmark/phase7-publication/reports/panel-pareto/index.html) · [PDF](.benchmark/phase7-publication/reports/panel-pareto/report.pdf) |

The fresh selection covers every counted numerical and standalone strip trial, replicate 0 of each hybrid arm on the order-sensitive strip case, and replicate 0 of each panel method on the small and large congested cases available in its track. Trial selection preserves IDs, original resolved configuration, seed, versions and execution policies. All five reports use fixed-suite descriptive analysis. Planned contrast directions, block coverage, run-resampling intervals and test policy appear in the reports. The pilots support descriptive estimates and correctness checks.

## Verified replication

All five publication bundles reproduced byte for byte in a fresh non-editable installation using the locked dependencies. The replayer independently recomputed 1,071 archived candidate audits across 136 trials. The 68 execution replays matched the recorded configurations, seeds, termination outcomes, feasibility and scalar objectives or Pareto vectors. The 36 counted trials each consumed 61 evaluations and exactly reproduced their audited improvement indices, values and decision hashes. The comparisons describe this execution and replay selection. Method wall times, memory samples, and run IDs are observations of each execution.

The archived and replay database copies passed integrity and foreign-key checks. A core-only wheel installation ran the feasible and infeasible correctness fixture. IOHinspector 0.4.0 loaded all 36 projected runs and 238 rows with full terminal coverage. The single native COCO sample produced by coco-experiment 2.8.4 matched cocopp 2.9.5 on its four-evaluation budget and first hits at 3 and 4 evaluations for the two checked gaps. This verifies format handling of a small sample. Rscript was unavailable. [Machine-readable inventory](.benchmark/phase7-publication/inventory.json), [IOH verification](.benchmark/phase7-publication/exchange/ioh-verification.json), [COCO verification](.benchmark/phase7-publication/exchange/coco-verification.json)

All 142 tests passed on Python 3.12.16. The analysis suite exercises explicit paired t, Wilcoxon and permutation Friedman configurations, Holm correction, and standardized paired, rank-biserial and Kendall effects on known test cases. Independent-group Kruskal–Wallis and Cliff's delta are available through the statistical module. Tests exercise Shapiro–Wilk and median-centered Levene preconditions through the declared diagnostic interface. Report generation follows the frozen analysis policy.

## Implemented contributions and external components

- A shared, capability-aware experiment contract for heterogeneous numerical, geometric and constraint-based methods. CPM and CSM separate mathematics, native encoding and independent evaluation. The two tracks use distinct fair cost axes.
- Charged hybrid experiments with typed handoffs, root budgets, persistent stage lifecycles and matched-prefix evidence. Sequential, solver-assisted, memetic and bounded serial cooperative methods share orchestration and audit machinery.
- A versioned synthetic electrical layout benchmark with audited placement rules, wall-clock comparison, wire and zoning trade-offs, and deterministic channel-graph measurements. The PDM boundary is independently usable from PanelFlow's CAD and storage layers.
- Checked archive replication from original versioned SQLite inputs, and a portable bundle that can regenerate the presentation and re-audit the decisions. This is supporting evidence for software and protocol reproducibility.

| Implemented family or capability | Current coverage |
|---|---|
| Counted black-box search | Seeded random search and SciPy Differential Evolution on the bounded IOH BBOB f1, f3 and f8 subset. IOH PBO OneMax is a native logging and direction probe. |
| Constructive placement and exact solving | Bottom-Left and CP-SAT for fixed-orientation integer strip packing. Greedy and CP-SAT for fixed-orientation, declared-slot panel placement. |
| Stochastic and hybrid spatial methods | Strip simulated annealing and permutation GA, local swap descent, CP-SAT hints, nested memetic execution and bounded serial cooperative turns. |
| Panel objectives and routing | Scalar terminal-distance proxy, companion wire/zoning objective vectors, and common deterministic routing through a declared orthogonal graph. |
| Research analysis | Trial completeness and feasibility, audited scalar quality and reference gap, cost and memory summaries, target progress, stage and ablation metrics, observed Pareto vectors and reference-dependent indicator functions. |

The framework reuses IOHexperimenter and BBOB definitions, NumPy RNG, SciPy optimizers and statistics, OR-Tools CP-SAT, Pydantic schemas, SQLite via SQLAlchemy and Alembic, and Matplotlib's vector backends. IOHinspector and COCO tools verify supported interchange. The runtime dependency lock, selected distribution versions and installed notices are collected beside the [local inventory](.benchmark/phase7-publication/inventory.json). The repository contains no project-wide license declaration. Obtain release-owner approval for the repository and any external data before public deposition. [Matplotlib PDF backend](https://matplotlib.org/stable/api/backend_pdf_api.html), [IOHanalyzer](https://iohprofiler.github.io/IOHanalyzer/), [COCO](https://coco-platform.org/getting-started/)

## Observations and threats to validity

The strip archive has exact-height solutions on both anchor instances. This supports formulation and audit checks. In the hybrid archive, the four matched construction prefixes agree. Bottom-Left plus annealing and its matched control returned the same height on the order-sensitive case under these repeats. The pipeline infrastructure exposes these null stage comparisons as readily as improvements.

In the synthetic panel scalar pilot all 36 trials returned audited feasible placements. The six-block mean hybrid-minus-greedy difference was −156.1 mm on the terminal-distance proxy, with a within-suite interval of [−168.0, −144.2] mm. The hybrid-minus-cold-solver difference was −5.3 mm, with interval [−24.2, 10.5] mm. These are specific to the declared instances, resource cap and repetitions. The Pareto pilot exercises trade-off reporting through observed fronts, with no defensible full frontier or benchmark reference for indicator claims. [Phase 5 experimental evidence](PHASE_5_HYBRID_PIPELINES.md#verified-results), [Phase 6 experimental evidence](PHASE_6_PANEL_BENCHMARKS.md#observed-pilot-results)

- The BBOB subset is small and box restricted. Function scales, method settings and cutoff affect reported results. Relative standings cannot be generalized from this selection.
- Small exact strip anchors can make the primary quality endpoint insensitive to further refinement. Repeated seeds within an instance are dependent on the same instance structure and do not increase the number of independent task blocks.
- Wall limits include cold native setup and host effects. Timing, RSS, callback arrival times and selected wall-bound solutions can vary across hosts. Parallel solver and distributed execution are outside the verified protocol.
- The panel profiles use synthetic engineering rules. The slot formulation omits continuous placement and arbitrary orientations. Channel paths omit capacities and terminal leads. Thermal, serviceability and maintainability require reviewed models and inputs. Representative PanelFlow application validation requires approved PDM data and an engineering review.
- The report renderer uses attempt 1. Conditional objective summaries can select for methods that return feasible layouts. Published denominator and block coverage should accompany every quality claim.
- IOH projections support improving scalar checkpoints. Live R IOHanalyzer validation and biobjective COCO exchange remain open. Portable bundle checksums detect changes against the recorded manifest. They do not sign the archive or establish release permissions.

## Journal direction

Frame the paper around reproducible comparison and attribution for heterogeneous optimizers. Use the numerical and exact strip experiments as cross-domain controls. The strongest application case is the common panel slot formulation and the comparison of whole-method cost with stage-level evidence. Present the cold solver and charged hybrid together so attribution can be separated from end-to-end performance. Narrow claims to measured fixtures and draw no population-level ranking from these pilots.

A confirmatory follow-on should freeze a reviewed, release-approved PDM benchmark across structural strata. Estimate instance and replicate needs from a separate pilot. Set practical differences for wire, feasibility and time before collection. Compare equivalent feasible sets at multiple common budgets. Retain a cold exact baseline and matched-prefix controls and ask an independent lab to regenerate the archive and rerun a subset.

**Working abstract.** We present a local benchmarking framework that separates native optimization methods from independent validation, canonical experiment data and stage-aware cost accounting. The artifact exercises counted black-box search, exact strip-packing anchors and synthetic electrical panel placement. Its pilot studies demonstrate interchangeable experiment controls and replications of recorded outcomes across these settings. An archived-data workflow reconstructs analysis outputs and re-scores normalized decisions using the frozen problem and evaluator definitions. The panel study is an engineering benchmark prototype with candidate layouts and terminal-distance proxies.
