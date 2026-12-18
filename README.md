# Algorithm Benchmarking and Evaluation

A local optimization research framework with versioned campaigns, independent solution audits and reproducible comparison reports. It supports counted numerical experiments, integer-grid strip packing, staged hybrids and synthetic electrical panel placement.

## Install

Use Python 3.12 and uv on Linux for the verified execution path. The checkout should be on a local filesystem with SQLite WAL, advisory locks and hard-link support.

```sh
uv sync --locked --python 3.12 --all-extras
uv run --locked --all-extras python -m pytest -q
```

Choose extras by workload. `numerical` installs IOHexperimenter, NumPy and SciPy. `spatial` installs OR-Tools for the exact adapters and solver-assisted pipelines. `analysis` provides SciPy and Matplotlib. `exchange` provides Python tools for native IOH and COCO compatibility checks. `monitor` enables sampled RSS. A core install with `uv sync --locked --python 3.12` can validate, plan and run the built-in fixture.

## First study

```sh
uv run --locked --all-extras algorithm-benchmark validate examples/bbob_repeated.json
uv run --locked --all-extras algorithm-benchmark run examples/bbob_repeated.json --database .benchmark/bbob.sqlite3
uv run --locked --all-extras algorithm-benchmark report phase4-bbob-comparison@1 \
  --database .benchmark/bbob.sqlite3 --analysis examples/bbob_analysis.json --output .benchmark/bbob-report
uv run --locked --all-extras algorithm-benchmark report-replay .benchmark/bbob-report \
  --output .benchmark/bbob-replayed --reaudit
```

Open the report's `index.html` or `report.pdf`. The folder also contains publication CSVs, vector SVG and PDF figures, a resolved campaign, frozen snapshots and the blobs needed for independent scoring. Process logs go to standard error. Command results are canonical JSON on standard output.

## CLI

| Command | Purpose |
|---|---|
| `validate CAMPAIGN` | Validate the campaign schema, registered versions and method compatibility. |
| `plan CAMPAIGN --database PATH` | Freeze and persist trial configurations, including named seed streams. |
| `run CAMPAIGN --database PATH` | Run the campaign or reuse existing terminal attempts. Repeat `--experiment ID` to execute a selected subset with original IDs and seeds. |
| `fixture-run CAMPAIGN --database PATH` | Run the dependency-light correctness fixture. Use `examples/fixture_campaign.json`. |
| `export EXPERIMENT_ID --database PATH` | Export one complete snapshot, including attempts, audits and artifact references. |
| `ablation CAMPAIGN --family all` | Generate the compatible strip-hybrid arms and contrasts from the example template. |
| `report CAMPAIGN_ID@VERSION --database PATH --output DIR` | Render and archive a publication report. Add `--analysis FILE` for an explicit endpoint and procedure, and `--budget N` to select a budget panel when needed. |
| `report-replay SOURCE --output DIR [--reaudit]` | Verify publication files and reconstruct the analysis and figures from frozen inputs. `--reaudit` independently scores the archived decisions. |
| `ioh-export`, `ioh-check`, `iohanalyzer-check`, `coco-import` | Project eligible scalar IOH traces, check Python or optional R loading, and import local scalar COCO archives. |
| `panel-generate`, `panel-import`, `panel-campaign`, `panel-layout` | Generate synthetic PDM inputs, convert to canonical models, build portable panel campaigns and export audited physical layouts. |

Use `algorithm-benchmark COMMAND --help` for argument details. Put `--log-level INFO` before the command. Database commands default to a sibling artifact directory named `<database filename>.artifacts`. Use the same explicit `--artifacts PATH` on all operations if overriding it.

## Guides

- [Study recipes, analysis, replication, IOH and COCO, and troubleshooting](REPRODUCIBILITY.md)
- [Add algorithms, problem definitions, evaluators and pipelines](DEVELOPER_GUIDE.md)
- [Phase 7 technical and research assessment](PHASE_7_PUBLICATION.md)
- [Specifications and research questions](PROJECT_OVERVIEW.md#specification-map)
