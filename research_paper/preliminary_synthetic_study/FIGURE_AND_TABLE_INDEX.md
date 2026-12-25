# Figure and table index

Each figure has a vector PDF, editable SVG and 400 dpi PNG under [figures](figures/). The files use the same numeric stem as the [figure data](figure-data/). The paper draws vector plots directly from those same functions. Each table has a LaTeX fragment in [tables](tables/) and CSV in [table-data](table-data/). The consolidated [verified trial extract](table-data/verified.json) supplies full precision, trial and solution IDs, and frozen configuration details. See the [evidence map](CLAIM_EVIDENCE_MAP.md) for record joins.

| Figure | Subject | Underlying data |
|---|---|---|
| 1 | Methodology flow | [Workflow](figure-data/figure_01.json), based on the campaign, planning, execution and evaluation code |
| 2 | Family complexity | [Generator inputs](figure-data/figure_02.json), one record per main PDM |
| 3 | Standalone placement | [Six family medians per method](figure-data/figure_03.json), mean in mm |
| 4 | Per-family placement | [Matched medians](figure-data/figure_04.json), seed order 41910–41915 |
| 5 | Placement hybrids and zero-move control | [Family medians](figure-data/figure_05.json), mean in mm |
| 6 | Incumbent convergence | [Run IDs, checkpoint times, values and solution IDs](figure-data/figure_06.json), family 41915, replicate zero |
| 7 | Pareto fronts | [Nondominated vectors and solution IDs](figure-data/figure_07.json), family 41915, replicate zero |
| 8 | Normalized HV | [Six median HV values per arm](figure-data/figure_08.json) |
| 9 | Reference sensitivity | [References and areas](figure-data/figure_09.json), original front vectors rescored without changing trials |
| 10 | Routing policy comparison | [Family medians](figure-data/figure_10.json), mean in mm |
| 11 | Paired routing effect | [Six differences, mean and interval](figure-data/figure_11.json), archived proxy-versus-feedback ablation |
| 12 | Runtime distributions | [Individual times and run IDs](figure-data/figure_12.json), all 384 main attempts |

The two single-run illustrations use the largest congested family and the first scheduled replicate. Neither represents the mean behavior of a method. Figure 6 extends the last recorded incumbent to the common cap solely for visualizing availability. Figure 7 connects observed nondominated points to aid reading. Figure 9 uses raw dominated areas after expanding the normalized reference box.

| Table | Content | CSV | LaTeX |
|---|---|---|---|
| 1 | Method and pipeline configurations | [CSV](table-data/table_01.csv) | [TeX](tables/table_01.tex) |
| 2 | Main tracks and budgets | [CSV](table-data/table_02.csv) | [TeX](tables/table_02.tex) |
| 3 | Family characteristics | [CSV](table-data/table_03.csv) | [TeX](tables/table_03.tex) |
| 4 | Standalone placement | [CSV](table-data/table_04.csv) | [TeX](tables/table_04.tex) |
| 5 | Placement hybrids and control | [CSV](table-data/table_05.csv) | [TeX](tables/table_05.tex) |
| 6 | Multi-objective comparison | [CSV](table-data/table_06.csv) | [TeX](tables/table_06.tex) |
| 7 | Routing policies | [CSV](table-data/table_07.csv) | [TeX](tables/table_07.tex) |
| 8 | Runtime and memory | [CSV](table-data/table_08.csv) | [TeX](tables/table_08.tex) |
| 9 | Paired effects and intervals | [CSV](table-data/table_09.csv) | [TeX](tables/table_09.tex) |
| 10 | Campaign and audit counts | [CSV](table-data/table_10.csv) | [TeX](tables/table_10.tex) |

[Family medians](table-data/family_medians.csv) and [omnibus test results](table-data/omnibus.csv) provide additional analysis inputs. The displayed precision is for reading. Full-resolution scores are retained in the verified extract. Table 9 prints the pair estimates and intervals at manuscript precision. Its underlying unrounded values are in the `comparisons` and `ablations` blocks of the extract.
