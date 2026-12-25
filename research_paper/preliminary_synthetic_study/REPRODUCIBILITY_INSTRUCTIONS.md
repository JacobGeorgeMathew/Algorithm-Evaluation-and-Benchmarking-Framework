# Rebuilding the preliminary manuscript

Use the repository root as the working directory. The study uses `.benchmark/panelflow-journal-20261222/` and the `.benchmark/phase7-publication/reports/` control bundles. These are local, ignored research artifacts. The [verified extract](table-data/verified.json) can be distributed with this paper for rebuilding figures and tables without the original archive. It does not replace the underlying decision payloads for a full audit.

## Environment and build

Use the existing journal environment or a Python 3.12 environment with the project lock and analysis, spatial, numerical, exchange and monitoring extras. The archived environment records Python 3.12.16, NumPy 2.5.5, SciPy 1.18.1, Matplotlib 3.11.2, OR-Tools 9.15.6755, IOH 0.4.2 and SQLite 3.55.0. Keep the same fonts and rendering libraries for closest layout reproduction. The PDF build uses Matplotlib's vector backend and DejaVu fonts. No TeX engine is needed. The standalone TeX fragments use `booktabs` and `tabularx` in a full-width table environment.

Run these commands from the repository root. Use the appropriate interpreter path if the original environment has moved. The first command is optional when rebuilding the manuscript from the distributed extract. The working repository must contain the original study for the full verification step.

```sh
.benchmark/journal-env/bin/python research_paper/preliminary_synthetic_study/verify.py
MPLCONFIGDIR=/tmp/panelflow-paper-mpl .benchmark/journal-env/bin/python research_paper/preliminary_synthetic_study/build.py
.benchmark/journal-env/bin/python research_paper/preliminary_synthetic_study/check.py
```

The verifier opens the eight SQLite application databases with `mode=ro&immutable=1` after checking for a nonempty write-ahead log. Use only closed archives. It checks the plan, catalog, seeds, stage streams, event snapshots, hashes, decisions and audit results. It recalculates scalar and Pareto endpoints, verifies the control comparisons and regenerates the statistical summaries with the frozen profiles. It writes the verified extract only after the checks pass. No optimizer is invoked. The build consumes that extract, recreates all tables and plots, and renders the manuscript. The final check uses Poppler's `pdfinfo` and `pdftotext` plus the Python environment.

## Editing and reviewing

Edit [the Markdown source](PanelFlow_Preliminary_Research_Paper.md). Blank lines delimit blocks. Use `@page` for a page break, `@table N` to insert a numbered table, `@fig N caption` for a plot, and `@eq N expression` for a Matplotlib math expression. The numbered references follow the entry order in [references.bib](references.bib). The renderer rejects missing figure/table numbers, unmatched citations, overfull pages and oversize table cells. Adjust page breaks or edit text if an assertion fails. When only the text changes, the build's `--layout` option avoids regenerating the standalone figure files.

Use [study.py](study.py) for table definitions and [plots.py](plots.py) for plot styles. Keep the [evidence map](CLAIM_EVIDENCE_MAP.md) and [index](FIGURE_AND_TABLE_INDEX.md) synchronized with changes. The full verification requires the canonical project package and all original inputs. The manuscript-only build uses the extract, Python, NumPy and Matplotlib. The PDF uses fixed metadata for repeatability. A byte-identical rebuild on another machine can depend on font and library versions. The historical byte comparisons concern the three archived main report bundles.

## Scope of the verification

The original eight campaign databases, configuration files, reports and source modules are inputs only. No new optimizer, experiment manager or synthetic trial was created. The paper reports a historical control replay by comparing archived documents and decision traces, without reexecuting the controls. See [limitations](MANUSCRIPT_LIMITATIONS.md) for the historical test-count qualification and missing hardware details.
