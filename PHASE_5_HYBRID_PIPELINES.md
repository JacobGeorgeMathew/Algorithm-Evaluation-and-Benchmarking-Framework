# Phase 5 hybrid pipelines

## Reproduce the strip ablation

```sh
uv sync --locked --python 3.12 --all-extras
mkdir -p .benchmark/phase5-results
uv run --locked --all-extras algorithm-benchmark ablation examples/hybrid_campaign.json > .benchmark/phase5-results/campaign.json
uv run --locked --all-extras algorithm-benchmark plan .benchmark/phase5-results/campaign.json --database .benchmark/phase5-results/hybrid.sqlite3
uv run --locked --all-extras algorithm-benchmark run .benchmark/phase5-results/campaign.json --database .benchmark/phase5-results/hybrid.sqlite3
uv run --locked --all-extras algorithm-benchmark report phase5-strip-ablation@1 --database .benchmark/phase5-results/hybrid.sqlite3 --output .benchmark/phase5-results/report
uv run --locked --all-extras python -m pytest -q
```

The generator accepts `--family sequential`, `genetic`, `cooperative`, or `all`. It retains the template's cases, budgets, root seed and repeat count. The planned study has 40 trials across ten arms and two fixed-orientation integer-grid cases, with two repeats per cell and a common 2.3-second wall budget. The anchors include a shared-row fixture with optimum height 3 and an order-sensitive fixture with optimum height 5. The latter has an area lower bound of 5 and a separately verified placement witness in its reference record. The report is descriptive and scoped to these two synthetic cases.

The output contains the usual comparison plots and tables, plus `stages.csv`, `ablations.csv`, and `stage_runtime.svg`. The frozen inputs retain checkpoints and exchanges. The stage CSV joins executed stages to independently audited inputs and outputs. The ablation CSV reports planned contrasts, complete instance blocks, and matched-prefix coverage where applicable.

## Implemented combinations

| Scheduler | Registered arm | Representation and handoff |
|---|---|---|
| Sequential | `strip-bl-sa` | Bottom-Left supplies a complete, audited feasible placement. Simulated annealing proposes boundary-aligned single-rectangle relocations and preserves grid containment and non-overlap. |
| Memetic | `strip-ga-memetic` | An order-crossover GA decodes a rectangle permutation with the existing Bottom-Left geometry. Every fourth generation can send an elite chromosome to bounded swap descent. A returned chromosome is decoded, and an improved individual can re-enter the population. |
| Solver-assisted | `strip-ga-cp` | GA forwards complete or partial coordinates as CP-SAT hints. The shared constraint model retains all rectangles and can change any hinted coordinate, so the same stage supports repair and refinement. [OR-Tools hint API](https://or-tools.github.io/docs/python/classortools_1_1sat_1_1cp__model_1_1CpModel.html) |
| Memetic with solver tail | `strip-ga-memetic-cp` | The memetic GA supplies its decoded result to the same CP-SAT stage. |
| Cooperative | `strip-cooperative-sa` | Two annealing agents with different temperatures take four serial turns and exchange their best retained eligible placements. The first turn can initialize from the instance. Each source retains one audited incumbent. |

The controls include standalone Bottom-Left, annealing, GA and cold CP-SAT. The matched-prefix control `strip-bl-control` runs the same charged Bottom-Left prefix and the same placement transform before a zero-proposal annealing stage. The analysis matches archived prefix hashes within instance and replicate. It excludes missing or different prefixes and resamples the resulting paired differences. Equal-budget contrasts report whole-method outcomes. Stage-to-stage deltas remain separate observations because they include the effect of additional search work.

## Verified results

All 119 tests passed on Python 3.12.16. The 40-trial study completed within the common root budgets. It produced 76 completed stage records, 52 handoffs and 24 independently audited final hybrid layouts. Every trial delivered a feasible result. The database passed SQLite integrity and foreign-key checks, and the sum of exclusive stage time stayed within root elapsed time for every attempt.

All four matched-prefix pairs had identical archived Bottom-Left layouts. On the order-sensitive case, standalone Bottom-Left and Bottom-Left → annealing both returned height 6 on both repeats. GA, GA with local search and both GA-to-CP-SAT variants each attained height 5 on both repeats. Cooperative annealing returned heights 6 and 5, while standalone annealing returned 6 on both repeats. These outcomes describe the selected fixtures and seeds. They provide a checked end-to-end example of reporting when an added component yields no observed objective improvement.

## Execution and accounting

- A pipeline is a registered versioned method. A campaign can declare graphs in `pipelines` and refer to them with `method.kind = "pipeline"`. Parameter overrides use `parameters.stages.<stage_id>`. Planning freezes the graph and fully resolved stage parameters in the immutable experiment configuration. The worker resolves the same adapters, decision and parameter schemas, and registered transforms as standalone trials.
- Preflight checks graph topology, scheduler declarations, stage applicability, semantic ports, parameter profiles, cumulative allocations and the finalization reserve. A required handoff must be available at execution. Missing handoffs and stage exceptions receive explicit statuses. A valid earlier candidate can survive a later failure, with the root failure recorded.
- Stages share the worker's root elapsed clock and effective deadline. Each lease is clipped to the remaining root and parent allowance. Native solver limits are set from the receiving stage's remaining lease. Optional unused-time transfer is bounded by the same root limit. The supervisor owns the hard process deadline. A stage with no trustworthy terminal message after root loss receives a closed lifecycle with unknown exclusive consumption.
- Transform execution, online audit, adapter setup and normalization, and blocking stage/checkpoint IPC all consume the pipeline wall allowance. A nested local-search call consumes its parent's lease. Stage records include inclusive elapsed time and exclusive elapsed time after child spans are removed. Root diagnostics capture exclusive stage totals and residual pipeline overhead. The stage handoff duration is already inside the stage's elapsed time. Normal CPU and RSS measurements and separately recorded offline audit follow the Phase 4 protocol.
- Persisted checkpoints carry stage ownership and candidate lineage. Exchanges carry transform versions and a digest of the typed payload. Feasible outcomes rank ahead of infeasible outcomes during online selection. Equal-quality ties keep the first eligible archived candidate. Every retained decision and the final result receive the independent offline audit. Previously committed checkpoints stay attached to the original attempt after recovery.

The implemented pipeline budget axis is wall time. Counted hybrid trials need a metered objective-call policy that covers pipeline-level selection and online validation. Round-robin execution keeps cooperative methods inside the same one-worker envelope. Asynchronous cooperation and electrical panel benchmarks remain later work.
