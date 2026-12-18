# Reproducing studies and publication reports

## Environment and workflow

Use a locked Python 3.12 environment as described in [installation](README.md#install). Record the lock digest and the actual package source hash, interpreter, SQLite, optional engine versions, platform and thread profile. A checkout run detects its own `uv.lock`. Pass `--lockfile PATH` for a wheel installation. The supplied lock is provenance for the dependency resolution. Installed versions are recorded separately.

Each experiment ID hashes its resolved configuration, including the campaign, method, instance, budget and named seed stream. Freeze tuning and final-test selections separately. Plan first for a confirmatory run and select the analysis before inspecting outcomes. Reusing a database resumes or reads its existing history. Use a fresh database to collect a new execution under the same IDs and seeds. Keep old attempts and use a copied database when upgrading an archived schema.

```sh
algorithm-benchmark plan examples/strip_repeated.json --database .benchmark/strip.sqlite3
algorithm-benchmark run examples/strip_repeated.json --database .benchmark/strip.sqlite3
algorithm-benchmark report phase4-strip-comparison@1 --database .benchmark/strip.sqlite3 \
  --analysis examples/strip_analysis.json --output .benchmark/strip-report
```

## Study inventory and configuration examples

| Study | Campaign | Analysis |
|---|---|---|
| Counted numerical BBOB | [bbob_repeated.json](examples/bbob_repeated.json) | [bbob_analysis.json](examples/bbob_analysis.json) compares method wall time. Per-instance tables additionally show audited quality and reference gap. |
| Structured integer strip | [strip_repeated.json](examples/strip_repeated.json) | [strip_analysis.json](examples/strip_analysis.json) compares audited height and records the exact fixture targets. |
| Hybrid strip and ablations | Generate a frozen campaign using `algorithm-benchmark ablation examples/hybrid_campaign.json --family all`. | Default descriptive objective comparison. The campaign carries the names, arms and prefix rules for its contrasts. |
| Synthetic panel | Use the generator seed, rule profile and six PDMs in the [Phase 6 walkthrough](PHASE_6_PANEL_BENCHMARKS.md#reproduce-the-pilot). | [panel_analysis.json](examples/panel_analysis.json) compares the terminal-distance proxy under common wall limits. Channel routing and feasibility remain separate outcomes. |
| Panel Pareto companion | Use the three PDM cases and `--pareto` in the [Phase 6 walkthrough](PHASE_6_PANEL_BENCHMARKS.md#reproduce-the-pilot). | [panel_pareto_analysis.json](examples/panel_pareto_analysis.json) uses the feasibility endpoint and reports complete observed objective vectors. |

Choose one track, budget panel, split and resource profile for each report. A run's audited candidate enters quality calculations only if it was available at the declared cutoff and feasible. Reports use primary attempt 1 and keep later retries in the exported history. An infeasible trial label indicates a recorded run with no eligible feasible decision. A native infeasibility proof for a mathematical instance is a separate diagnostic. Unknown outcomes and wall-budget overruns from supervisor stop latency stay visible.

A fixed-suite analysis uses within-instance run resampling and descriptive effects. A paired t or signed-rank test needs declared independent instance blocks and a supported difference model. Friedman uses complete independent blocks. Eligible pairwise tests receive Holm adjustment. Summary rows show which blocks contributed. For the shipped pilots, inference at the population level is unsupported by the instance selection and repeat counts. [Statistical procedure definitions](EVALUATION_METHODOLOGY.md#statistical-workflow)

## Portable report verification

```sh
algorithm-benchmark report-replay .benchmark/strip-report \
  --output .benchmark/strip-reproduced --reaudit
```

The command checks every file against `manifest.json`, reconstructs the frozen configuration, validates attempt and candidate records and regenerates the analysis. With `--reaudit` it scores each archived decision independently from its CPM and evaluator and compares the recorded result. Numerical rescoring needs the versioned dependency for the relevant oracle. The command exits nonzero for corrupt or incomplete inputs or changed statistical data. Its JSON result lists changed presentation files if installed rendering versions differ while analysis data match. Files are byte-identical with the verified locked rendering environment.

The bundle includes `campaign.json`, `inputs.json`, `analysis.json`, `figure_data.json`, tabular CSV, HTML, a multipage vector PDF, standalone SVG and PDF figures, and only experiment blobs referenced by the selected snapshots. The checksums establish consistency and are unsigned. Archive the manifest digest separately when provenance authentication is required.

Run a frozen trial from a report via a fresh database. Copy its experiment ID from `trials.csv`.

```sh
algorithm-benchmark run .benchmark/strip-report/campaign.json \
  --database .benchmark/strip-fresh.sqlite3 --experiment EXPERIMENT_ID
```

Locked counted numerical trials can reproduce evaluation index, audited values and decision hashes. Actual method times, memory samples and run IDs differ. On wall budgets, solver deadlines, IPC, scheduling, native initialization and host load can change retained candidates even with the same seed and one solver worker. Pipeline stages charge the same envelope in each replay. Parallel search can add scheduling-dependent nondeterminism and is outside the verified study profile.

### Repeat the archive validation

If prior Phase 4–6 databases and reports are available under `.benchmark`, run the checked archive driver. It copies the source databases, verifies SQLite integrity and original snapshot equality, creates publication bundles, regenerates them with a separate installation, and reruns the documented fixed selection.

```sh
UV_PROJECT_ENVIRONMENT=.benchmark/phase7-venv uv sync --locked --python 3.12 --all-extras --no-dev --no-editable
.venv/bin/python scripts/validate_publication.py --archive .benchmark \
  --output .benchmark/phase7-reproduction --replay-python .benchmark/phase7-venv/bin/python
```

A fresh checkout without prior archives can generate the campaigns from the examples in the inventory and follow the same `report` and `report-replay` commands.

## IOHprofiler and COCO

The numerical campaign uses IOHexperimenter 0.4.2 in a declared bounded track. Objective evaluations are counted inside the framework. The external IOH projection writes raw BBOB gaps at audited improving checkpoints with a terminal marker and canonical run mapping. Export eligibility requires complete logged scalar runs. Use the Python reader to check terminal coverage. For an R installation with IOHanalyzer, invoke the optional parser probe. [IOH data formats](https://iohprofiler.github.io/IOHanalyzer/data/), [IOHanalyzer](https://iohprofiler.github.io/IOHanalyzer/)

```sh
algorithm-benchmark ioh-export phase4-bbob-comparison@1 --database .benchmark/bbob.sqlite3 --output .benchmark/ioh-scalar
algorithm-benchmark ioh-check .benchmark/ioh-scalar --target 1
algorithm-benchmark iohanalyzer-check --help
algorithm-benchmark iohanalyzer-check .benchmark/ioh-scalar --format IOHProfiler
```

Import local scalar unconstrained COCO BBOB `.info` and `.dat` files with `algorithm-benchmark coco-import LOCAL_DIRECTORY --database .benchmark/coco.sqlite3`. Imported observations retain original source blobs and logger metadata. They are separate from independently audited benchmark trials and cannot supply missing seeds, feasibility or termination states. COCO and IOH values follow their declared gap and evaluation conventions. [COCO experiment and postprocessing documentation](https://coco-platform.org/getting-started/), [Phase 4 compatibility tests](PHASE_4_EXECUTION_AND_ANALYSIS.md#external-compatibility)

## Troubleshooting

| Symptom | Check |
|---|---|
| Missing native engine or mismatched version | Install the named extra using the lock. The environment manifest records actual installed versions. |
| CLI writes error status after running | Inspect the archived termination, audit state and details. Exit 1 on `run` indicates a recorded execution or audit error. Exit 2 covers configuration, I/O and integration errors. |
| Database locked or active runner | Wait for the current writer. After a local interruption, rerun the same campaign against the same database to recover ownership and keep prior attempts. |
| Schema mismatch on export | Back up the database and artifact directory. A write command such as `plan` on a compatible campaign migrates its database. The archive validation driver migrates copies. |
| Checksum or missing artifact | Restore the corresponding file by digest from a verified copy and rerun validation. Keep the original SQLite and artifact directory together. |
| Missing reports or sparse traces | Select a single compatible budget panel, use an applicable endpoint and enable checkpoint recording before execution where timelines are required. Use a nonscalar endpoint such as feasibility for Pareto reports. |
| Graphs unavailable or matplotlib cache issue | Install the analysis extra and set `MPLCONFIGDIR` to a writable directory for headless plotting. |
| R IOHanalyzer probe unavailable | Install R and its IOHanalyzer package on a suitable host. Python IOHinspector checks the verified scalar projection independently. |
