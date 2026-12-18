# Phase 6 electrical panel benchmarks

The panel benchmark compares component placements in a fixed enclosure using declared mounting slots, DIN rails, functional zones, keepouts and terminal pairs. The code runs through the existing CPM, CSM, registries, scheduler, pipeline, SQLite repository and reporting interfaces. Inputs and outputs are standalone versioned JSON. PanelFlow can consume an exported layout at its engineering review boundary.

## Interchange and provenance

| Record or interface | Contract |
|---|---|
| `PhysicalDesign` | Requires `panel-pdm/1.0`, a stable ID and revision, integer millimetres and a bottom-left coordinate frame. The input declares fixed orientation, rectangular component footprints, horizontal rail spans, slots, zones, keepouts and two-terminal nets. Terminals use component-relative coordinates. Each channel-enabled slot names an explicit graph outlet. See the [example PDM](examples/panel/small_open.pdm.json). |
| `RuleProfile` | Versioned rule ID and two explicit clearance rules with separate source and revision declarations. The synthetic profile requires synthetic placeholder sources. A project rule requires a reviewed project source and named reviewer. The framework checks source declarations for consistency. Review authority and release permission come from the data owner. See the [synthetic profile](examples/panel/synthetic_rules.json). |
| `PDMAdapter.to_cpm` | Takes typed PDM and rules, verifies their reference and source classification, and produces a CPM with the original IDs, source metadata, complexity vector and SHA-256 digests for both inputs. A portable campaign can embed its suite and instances. The planner rejects redefinition of an existing ID and version. |
| `PanelDecision` | Canonical solution payload with component ID and slot ID for each assignment. The evaluator reconstructs all boxes and terminal coordinates from the CPM. The method's own objective and bound remain diagnostics. |
| `PDMAdapter.export_layout` and `to_decision` | Round-trip `panel-layout/1.0` with component IDs, resolved coordinates, rail and zone IDs, terminal names and absolute coordinates, function IDs and original net endpoints. The layout carries original PDM and profile digests. The CLI adds source experiment, run, candidate and assessment IDs. Round-trip checks reject altered geometry, identity or connectivity. |
| `ValidationResult.measurements` | Stores independently evaluated measurements under the audit row. Existing assessments export unchanged when the object is empty. Constraints and objective results retain their existing relational storage. |

The repository supplied no reviewed project PDMs, authoritative equipment rules, publication permissions for real cases or shipping PanelFlow file schema. The interchange version describes this benchmark's supported PDM subset. Adoption of the boundary by PanelFlow requires a verified mapping from its actual exports. The public fixtures and pilot here use the `synthetic-panel-grid@1` generator and `synthetic-panel-rules@1`. Its 2 mm pair gap and 1 mm keepout gap are artificial research inputs. Footprints, slots, zones, wiring and channel graphs are generated. The campaign builder and frozen-input report require redistribution approval in the typed provenance. Confirmatory work with project inputs needs verified engineering rules, representative data and explicit release rights.

## Formulation and metrics

The optimizer assigns each component to one declared slot. Quantities use the PDM's integer grid. Component footprints keep their orientation of zero degrees. DIN parts require a slot on an allowed rail with a footprint inside its horizontal span. Plate parts require a non-rail slot. Required zones allow containment in any listed zone. The entire footprint must fit inside the enclosure and satisfy gaps against keepouts and other components. For rectangles with signed coordinate-axis separation, at least one axis must achieve the declared gap. This gives an axis-aligned geometric rule. Pair and keepout failures report separate counts. Preferences report soft misses and cannot offset a hard failure.

| Measurement | Definition and scope |
|---|---|
| Placement feasibility | Mandatory identities assigned exactly once to valid slots, enclosure and mount checks, required zone containment, keepout and pair clearance. Report the rate over all planned trials and retain failures and independently unassessed attempts. |
| Terminal-distance proxy | Sum of Manhattan distances between both terminals on each declared two-terminal net. Primary objective in `panel-wall@1`. |
| Zoning | Component count outside all its listed preferred zones. An optional preference is satisfied when no zones are listed. The companion `panel-pareto-wall@1` track minimizes this count and the wire proxy as distinct objectives. |
| DIN allocation and utilization | Footprint widths assigned to each rail and their sum divided by total declared rail span. The denominator measures nominal spans. Keepouts restrict eligible placements. A design with zero rail length has undefined utilization. |
| Functional grouping | Mean Manhattan centre distance over component pairs in the same declared group, along with pair count. Undefined when there are no within-group pairs. |
| Channel routing | Shortest length between assigned slot outlets on the explicit, undirected orthogonal graph, breaking ties by fewest axis changes and then deterministic link order. Channel edges can touch a routing keepout boundary. The graph rejects interior crossings. Reports retain routes by net ID, routed and disconnected counts, length and turns for routed nets. Missing graph and an entirely disconnected solution have undefined route length. Channel lengths omit terminal-to-outlet leads. The graph has no capacity or bend-radius model. Placement feasibility uses only placement rules. |
| Further engineering measurements | Thermal, accessibility, maintainability and assembly scores are unavailable for the synthetic data. Validated models, declared service geometry and reviewed rule sources are prerequisites. |

Channel routing is a common offline measurement. Its cost is recorded under post-run audit overhead. The pipeline's charged online audit applies the same geometry and objective checks and skips channel diagnostics. The wire proxy drives search and scalar candidate selection. Channel measurements are descriptive. This scope supports a controlled channel path evaluation. Joint placement and routing, duct capacity, layer transitions, conductor-length verification and safety assessments require additional input and formulations.

## Instances and methods

Seed 6182 generates two scenarios per size. The small, medium and large families have 6, 12 and 20 components, 2, 3 and 4 rails, and 12, 20 and 30 mounting slots. The generated footprints vary in both dimensions. Congested scenarios increase the number and area of keepouts, restrict mount choices and required zoning more often, and add terminal connections. Keepouts remove intersecting channel edges. Each case records geometry vertex count, obstacle union area fraction, number of eligible slots, rail and zone counts, terminal connectivity, pair-clearance checks, routing graph size and density, footprint range and objective count. A constructive hidden set of anchors is used when generating eligible mounts and zones. The campaign inputs supplied to methods omit those component-to-slot associations. The two-objective companion study uses a separate track and covers a case from each size.

The registered methods are `panel-greedy@1`, `panel-cp-sat@1` and scalar `panel-greedy-cp@1`. The greedy baseline places more constrained and larger parts first by default and uses incremental net distance and preferred zoning for deterministic slot selection. The CP-SAT model encodes the identical legal slots, binds absolute terminal-difference expressions and uses expanded fixed-size intervals for pair clearance. It records one worker, a derived native seed, statuses, bounds, conflicts, branches and observed incumbents. The hybrid uses the independently feasible constructor layout as an optional hint and then runs the same CP-SAT formulation. If the constructor cannot supply a feasible hint, the solver can run from the canonical problem. The pipeline retains its best eligible checkpoint. The root clock covers both stages, typed handoff, online audits and canonical output work. The constructor has a 160 ms stage cap and CP-SAT receives the remaining wall budget after the 30 ms finalization reserve and elapsed work.

The two-objective CP-SAT method uses two searches with opposite lexicographic priorities, sharing one wall cap. The greedy method tries both priorities. Adapter Pareto sets describe the nondominated retained candidates. The report derives the independently audited front from all eligible archived candidates. Individual solver proofs apply to a search pass. Completeness of the attainable Pareto frontier is unverified. Hypervolume and reference-front indicators need declared, defensible references.

The scalar comparison prespecifies constructor-versus-hybrid and cold-versus-hinted hybrid contrasts. The analysis aggregates repeats inside matched instance blocks. Both pilots use two repeats and fixed-suite descriptive comparisons, with run resampling within instances for descriptive intervals. The registered seeds and time/resource protocol can be replayed. Native deadline-driven incumbents and timings can vary with the host. The two repeats and generated cases support a pilot, with no population-level inference or engineering recommendation.

## Reproduce the pilot

Install the locked spatial, analysis and monitoring extras with `uv sync --extra spatial --extra analysis --extra monitor`. Use the same Python and OR-Tools versions recorded by the environment manifest. The following commands create the scalar report in a fresh working directory.

```sh
study=.benchmark/phase6-reproduction
benchmark=.venv/bin/algorithm-benchmark
"$benchmark" panel-generate --output "$study/pdm" --seed 6182
"$benchmark" panel-import "$study/pdm/panel-small-open-6182.json" --rules "$study/pdm/rules.json"
"$benchmark" panel-campaign "$study"/pdm/panel-*.json --rules "$study/pdm/rules.json" \
  --id phase6-panel --seed 6182 --replicates 2 --wall-ms 2600 > "$study/scalar-campaign.json"
"$benchmark" validate "$study/scalar-campaign.json"
"$benchmark" plan "$study/scalar-campaign.json" --database "$study/study.sqlite3" > "$study/scalar-plan.json"
"$benchmark" run "$study/scalar-campaign.json" --database "$study/study.sqlite3" > "$study/scalar-results.json"
"$benchmark" report phase6-panel@1 --database "$study/study.sqlite3" \
  --analysis examples/panel_analysis.json --output "$study/report"
```

For the companion study, run `panel-campaign` with the small congested, medium open and large congested PDMs and use `--pareto --id phase6-panel-pareto` with the same seed, repeats and wall cap. Run the resulting campaign and generate its report using `examples/panel_pareto_analysis.json`. It uses feasibility for the descriptive comparison and displays wire and zoning vectors in the Pareto plot.

Use `panel-layout EXPERIMENT_ID --database PATH` to export the best audited scalar layout of attempt 1. For a front with more than one vector, provide `--solution-id` from the report or snapshot. The separation between canonical experiment records and exported layout JSON allows CAD and downstream engineering review to remain application responsibilities.

## Observed pilot results

The recorded runs used framework 0.6.0, Python 3.12.16, OR-Tools 9.15.6755, SQLite 3.55.0 and a local sequential worker on Linux x86-64. Every trial used a 2.6 s method wall limit. The frozen reports contain environment, seed, resource, status, score and audit details for all 48 trials.

| Scalar method | Feasible / planned | Normal completions | Deadline stops with feasible output | Median method wall time |
|---|---:|---:|---:|---:|
| Panel greedy | 12 / 12 | 12 | 0 | 5.3 ms |
| Panel CP-SAT | 12 / 12 | 8 | 4 | 694 ms |
| Panel greedy → CP-SAT | 12 / 12 | 8 | 4 | 719 ms |

Across the six matched blocks, the mean hybrid-minus-greedy terminal-distance difference was −156.1 mm with a within-suite bootstrap interval of [−168.0, −144.2] mm. The hybrid-minus-cold-solver difference was −5.3 mm with interval [−24.2, 10.5] mm. These describe the fixed synthetic suite and recorded repeats. All selected scalar layouts routed every declared terminal pair on the supplied channel graph. The largest measured scalar deadline overrun was 0.324 ms of supervisor stop latency. Checkpoint eligibility used the declared deadline.

The two-objective study produced feasible outcomes in all 12 trials and observed fronts of one to three distinct vectors per run. Two CP-SAT runs stopped at the deadline and retained independently feasible checkpoints. The benchmark report preserves all observed vectors and uses no reference-front indicators.

The full pytest suite passed all 133 tests. Both comparison reports passed frozen-input digest and file-link checks. The SQLite study passed integrity and foreign-key checks with 592 stored solution audits. A migration probe preserved 208 audits in a copy of the Phase 5 database. The exported small-panel layout round-tripped through the PDM adapter with source experiment and audit identifiers.

- [Scalar comparison and hybrid ablations](.benchmark/phase6-final/report/index.html)
- [Two-objective comparison](.benchmark/phase6-final/pareto-report/index.html)
- [Exported small-panel hybrid layout](.benchmark/phase6-final/small-open.layout.json)

Generated reports, frozen inputs, raw snapshots and the study database reside under the local benchmark output directory. The versioned generator, configuration examples and commands above recreate the input design and study protocol.
