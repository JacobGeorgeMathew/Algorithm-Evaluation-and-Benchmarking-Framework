# PanelFlow – An Integrated Platform for Electrical Panel Design Automation

## Research scope and hypotheses

This study compares algorithms for finite-slot electrical panel layout under a shared PDM and independent audit. Its benchmark corpus is synthetic. Application claims concern the modeled instances, criteria and budgets. Representative electrical design validation requires reviewed project inputs and engineering rules.

- **A, placement.** Test differences in hard-feasible layout delivery and terminal Manhattan distance. Compare cold solvers and standalone search with charged constructive and solver-assisted hybrids.
- **B, Pareto layout.** Test differences in observed trade-offs between terminal distance and preferred-zone misses. Evaluate normalized feasible hypervolume using fixed instance bounds and preserve each objective vector.
- **C, routing feedback.** Test whether routing observations during placement improve complete graph routing and delivered path length. Compare routing a single layout, proxy-only refinement and routing-feedback refinement on the same graph.

The omnibus null within each complete block is exchangeability of method labels for the designated quality endpoint. The directional research hypotheses are that a charged refinement stage lowers the wire proxy, NSGA-II improves feasible hypervolume over greedy placement, and routing feedback lowers channel length at comparable feasible delivery. Feasibility coverage and paired estimates qualify all these hypotheses.

Boxed BBOB and strip packing provide separate controls for the benchmark framework. The [implementation inventory](JOURNAL_IMPLEMENTATION_INVENTORY.md) records candidate eligibility, parameters, unsupported engineering inputs and exclusions.

## Formulations and validation

A and B assign one declared slot to each fixed-orientation rectangular component. The feasibility audit checks coverage, enclosure, rail/plate compatibility, keep-outs, required zones and synthetic clearance. The scalar objective sums terminal Manhattan distances. The two-objective track adds the preferred-zone miss count. All methods use the same legal state set.

C uses the placement model with an explicit orthogonal channel graph and one outlet per slot. Every required net must have a path between its assigned outlets. The evaluator independently recomputes shortest paths and verifies completeness. Channel length is scored for a jointly feasible layout. Turns and routed/unrouted counts remain diagnostics. The simplified graph has unlimited capacity. Terminal leads, bend allowances, segregation, thermal effects and accessibility are outside the executable model.

The exact two-component tests enumerate placements, check CP-SAT and MILP against the feasible optimum, and include an infeasible one-slot companion. A disconnected graph tests the distinction between placement and routing feasibility. The main B hypervolume reference is (1, 1) after dividing wire proxy by the strict bound net count × (enclosure width + height) + 1 and zoning misses by component count + 1. Both are fixed by the PDM. The observed fronts permit spread and coverage analysis. IGD+ and epsilon require independently verified reference fronts for the benchmark instances.

## Experimental protocol

The pilot uses three tuning seeds with 6, 12 and 20 components. The main comparison uses six distinct held-out seeds covering both the open and congested scenario in each size tier. The PDM also varies footprints, enclosure size, allowed mounting choices, required and preferred zones, net topology, obstacle geometry and channel structure. Stress comparisons remove one rail slot or graph edge per congested case. They pair results by base instance and retain independently derived run seeds.

Main campaigns use four repeats per method–case cell and stress uses three. Thirty repeats at the same six instances and 16 main arms would require 2,880 main trials. The smaller design prioritizes comparison breadth and distinct held-out cases. Feasibility uses all planned attempts. Conditional objective comparisons disclose their complete block coverage. The profile reports median-per-instance paired effects, bootstrap uncertainty and a permutation Friedman omnibus with Kendall W. The six generator blocks provide limited power and external validity. The analysis makes no significant pairwise claims or advantage claims for representative panels.

Caps are 1.5 s for A/B and 0.75 s for C in the main comparison. Each campaign shares one worker and a fixed cap. Time includes method-specific initialization and build, search, online audit, optimizer-visible routing, all stage work and final canonical normalization. The independent offline audit is separately timed. Documented proposal/generation limits and native proof stops can finish early. Timeouts and candidate-free attempts remain visible. The synthetic profiles and research margins support measurable conditional outcomes. Engineering acceptance thresholds still need approval.

## Pipeline comparisons

- Bottom-Left → SA transfers the audited slot map to the same move operator used standalone. The zero-proposal control recomputes and charges the identical deterministic prefix. Whole-method comparators include Bottom-Left and independent SA.
- Greedy → CP-SAT and GA → CP-SAT send layout hints to the same integer model used by cold CP-SAT. Refinement receives the remaining lease. Whole-method comparisons include the relevant initializer and cold CP-SAT. Statistical effects combine the initializer and its cost with the solve. The marginal effect of hinting after a matched stochastic GA prefix remains a separate ablation.
- Routing methods share a deterministic Bottom-Left prefix. The route-once arm evaluates that result. Open-loop SA ranks placement moves by terminal distance before routing the selected placement. Feedback SA ranks moves by missing nets and then channel length. Both refiners share the optimizer implementation, proposal cap and elapsed cap, with independent method seeds. The common pipeline can retain an earlier complete routed placement. Each handoff, route call and stage cost is recorded.

Campaign JSON, audit snapshots, analysis profiles and reports remain in the versioned local study folder. Each bundle includes the content-addressed decisions and a checksum manifest. Complete experiment settings are available by method and stage in the archived configurations.

## Reproduction

Use the repository lock with Python 3.12 and the spatial, numerical, analysis and monitoring extras. The retained pilot and held-out plans are in `.benchmark/panelflow-journal-20261222`. Regenerate configurations in a fresh directory or use a report's frozen `campaign.json` directly.

```sh
python scripts/panel_journal.py main placement --wall-ms 1500 --replicates 4 --output .benchmark/journal-reproduction-placement
algorithm-benchmark run .benchmark/journal-reproduction-placement/campaign.json \
  --database .benchmark/journal-reproduction-placement/study.sqlite3
algorithm-benchmark report journal-main-placement@1 --database .benchmark/journal-reproduction-placement/study.sqlite3 \
  --analysis .benchmark/journal-reproduction-placement/analysis-profile.json --output .benchmark/journal-reproduction-placement/report
algorithm-benchmark report-replay .benchmark/journal-reproduction-placement/report \
  --output .benchmark/journal-reproduction-placement/checked --reaudit
```

Use the `pareto` or `routing` track with the same four main repeats and 1,500 or 750 ms respectively. Pilot uses one repeat at 1,500 ms. Placement and routing stress cases use three repeats under their respective main caps. Once all reports exist, `scripts/summarize_panel_journal.py` extracts the supplemental CSVs, feasibility figure and report index. The separate `scripts/validate_journal_controls.py` reproduces the boxed-BBOB and strip controls from the Phase 7 bundles. Use an unoccupied local worker for timed execution. Seeds and definitions can replay exactly. Wall-deadline outcomes, elapsed time and RSS can vary with host conditions.

## Observed results

### Pilot and design freeze

The 48 pilot trials span all three tracks and produced eligible feasible outcomes. The pilot used a 1.5 s cap and one repeat on three separate tuning seeds. It verified native solver outcomes, stage handoffs and report generation. The routing pilot's elapsed times supported a shorter 0.75 s main cap. The main algorithm settings, instances, profiles and caps were materialized before held-out execution. [Frozen design notes](.benchmark/panelflow-journal-20261222/held-out-protocol.txt)

### Track A placement

All 240 trials delivered an independently feasible placement. Eight cold CP-SAT trials, 12 MILP trials, nine greedy → CP-SAT trials and 12 GA → CP-SAT trials stopped at their deadline or native time limit with eligible placements. Each method had four repeats on each of six cases. The mean of the six per-case median wire proxies gives equal weight to each case.

| Method | Feasible | Mean of case medians, mm | Median wall time, ms |
|---|---:|---:|---:|
| Bottom-Left | 24/24 | 1552.5 | 5.0 |
| Greedy | 24/24 | 1105.0 | 5.3 |
| SA | 24/24 | 1016.7 | 110.8 |
| GA | 24/24 | 1098.5 | 95.5 |
| Cold CP-SAT | 24/24 | 938.7 | 915.4 |
| Cold MILP | 24/24 | 948.0 | 1439.0 |
| Bottom-Left → SA | 24/24 | 1019.0 | 206.1 |
| Greedy → CP-SAT | 24/24 | 960.8 | 998.4 |
| GA → CP-SAT | 24/24 | 946.7 | 1119.6 |
| Bottom-Left prefix plus zero proposals | 24/24 | 1552.5 | 48.0 |

The six-block permutation Friedman omnibus gave p = 0.0001 and Kendall W = 0.926 across the ten arms. The test concerns the omnibus rank pattern. Cold CP-SAT had the lowest observed aggregate wire proxy. It reduced the mean of the case medians by 166.3 mm, or 15.1%, relative to greedy at the cost shown above. Greedy is the lowest-latency practical starting point in this dataset. Standalone SA is a middle-cost comparator.

All 24 Bottom-Left prefix pairs matched. SA after the charged prefix reduced the wire proxy by 533.5 mm relative to the continuation control, with a 95% bootstrap interval of [−875.5, −222.9] mm. Relative to standalone SA, the seeded pipeline difference was +2.3 mm with interval [−22.4, 31.1]. Greedy → CP-SAT improved on greedy by 144.2 mm [−185.7, −99.5]. GA → CP-SAT improved on GA by 151.8 mm [−284.7, −37.8]. GA → CP-SAT had the lowest observed aggregate among the hybrid arms, while its difference versus cold CP-SAT was +8.0 mm [−18.0, 54.8]. The intervals describe these small synthetic instance blocks and repeats. The 19 mm lower GA-hinted median than cold CP-SAT on the large congested case is a case-level observation. [Placement comparison and data](.benchmark/panelflow-journal-20261222/main-placement/report/index.html) · [Placement ablations](.benchmark/panelflow-journal-20261222/main-placement/report/ablations.html)

The cold CP-SAT minus greedy paired interval was [−230.5, −104.8] mm. The cold CP-SAT minus MILP interval was [−22.9, 5.5] mm for an observed difference of −9.3 mm. The data show separation from the greedy baseline and substantial uncertainty between the exact solvers.

### Track B Pareto layouts

Each of the three methods delivered an audited feasible archive in all 24 trials. CP-SAT's two charged lexicographic passes produced the highest observed aggregate hypervolume. Twelve CP-SAT runs stopped at their limit with eligible candidates. The six-block permutation Friedman omnibus gave p = 0.0175 and Kendall W = 0.636.

| Method | Feasible archives | Mean of case-median hypervolumes | Median method wall time, ms | Observed front size |
|---|---:|---:|---:|---:|
| Greedy | 24/24 | 0.6836 | 6.1 | 1–2 |
| NSGA-II | 24/24 | 0.6920 | 254.9 | 1–4 |
| CP-SAT, two priorities | 24/24 | 0.7165 | 959.6 | 1–5 |

The CP-SAT minus greedy effect was +0.0329 [0.0180, 0.0488]. The CP-SAT minus NSGA-II effect was +0.0246 [0.0080, 0.0435]. The NSGA-II minus greedy effect was +0.0084 [−0.0198, 0.0364]. These are exploratory bootstrap effect intervals on bounded normalized hypervolume. NSGA-II completed its fixed generation limit within the common wall cap. Further population/generation settings can change quality and cost. The two CP-SAT passes do not certify a complete frontier. [Pareto comparison, vectors and hypervolume](.benchmark/panelflow-journal-20261222/main-pareto/report/index.html)

### Track C routing-aware placement

All 72 trials produced complete graph routing. The six-block permutation Friedman omnibus gave p = 0.0004 and Kendall W = 0.964. This experiment assesses the modeled channel graph and the available outlet positions.

| Method | Complete feasible layouts | Mean of case-median channel lengths, mm | Median method wall time, ms |
|---|---:|---:|---:|
| Bottom-Left, then route once | 24/24 | 1591.3 | 49.6 |
| Proxy-driven SA, then routing | 24/24 | 1104.9 | 58.2 |
| Channel-feedback SA | 24/24 | 985.8 | 166.9 |

Feedback reduced the mean of case medians by 119.1 mm, or 10.8%, versus proxy-driven placement [−215.3, −38.8] mm. Against route-once it reduced channel length by 605.5 mm, or 38.0% [−940.8, −295.8]. In the matched-prefix ablation all 24 starting layouts agreed, and the mean of the within-case paired medians was −120.1 mm [−227.4, −34.9]. On the six main cases, five feedback medians were lower than proxy medians and one tied. The extra refinement consumed about 109 ms of median whole-method time. The median refiner-side shortest-path computations were 196.5 for feedback and 15 for proxy, with independent audit work separately present in stage and offline timings. Equal complete-routing rates leave the feasibility benefit unresolved. [Routing results](.benchmark/panelflow-journal-20261222/main-routing/report/index.html) · [Routing ablations](.benchmark/panelflow-journal-20261222/main-routing/report/ablations.html)

### Robustness and scalability

All 54 slot-loss and channel-edge-loss stress trials returned feasible outcomes in their track. Cold CP-SAT had the best or tied best stress-case median placement proxy among the three selected placement arms. Feedback retained a lower median channel length than both routing controls in all three blocked-edge cases. The mean of the three stress-case channel medians was 1,473.3 mm with feedback versus 1,693.7 mm with proxy-driven refinement, an observed difference of −220.3 mm. Outcomes in stressed cases are newly optimized layouts. Within-case medians use different independently derived seeds and are descriptive. Removing slots or links changes the feasible search domain and can change which incumbents are reached by a finite budget.

The main reports plot measured runtime at 6, 12 and 20 components with distinct obstacle and connectivity regimes. CP-SAT and MILP deadline stops concentrate in harder sized cases. These are discrete regime comparisons, with limited size and geometry coverage. The channel-edge perturbation is a graph stress test and supplies no engineering fault-tolerance claim. [Placement stress](.benchmark/panelflow-journal-20261222/stress-placement/report/index.html) · [Routing stress](.benchmark/panelflow-journal-20261222/stress-routing/report/index.html) · [Matched stress table](.benchmark/panelflow-journal-20261222/robustness_matched_cases.csv)

## Evidence-based strategy

**Placement only.** Use cold CP-SAT as the quality reference and initial candidate when the available wall time is around the tested 1.5 s. It delivered the lowest aggregate terminal proxy among the standalone methods and overall. For a much faster first candidate, greedy produced feasible placements at about 5 ms median on this host. SA gave an intermediate runtime/quality option. GA → CP-SAT had the best observed placement-hybrid mean and improved on GA, with an interval against cold CP-SAT that includes zero.

**Wire and zoning.** Retain the audited feasible archive and let a declared engineering preference guide selection. The two-priority CP-SAT comparator produced the highest normalized hypervolume in this study. NSGA-II is a compatible stochastic baseline with more scope for budget and operator tuning. Exact anchor fronts and broader held-out studies are needed for a stronger frontier-quality claim.

**Routed layouts.** Bottom-Left followed by channel-feedback SA is the strongest tested end-to-end routing strategy for these synthetic graphs. Compared with the same proxy-only continuation, it delivered about 10.8% shorter channel paths at roughly 109 ms extra median method time, with complete-routing feasibility on both arms. This is the best-supported hybrid mechanism for the next PanelFlow integration prototype. An experiment combining a cold CP-SAT initializer with this router and refiner would be a distinct configuration.

## Threats, contributions and further work

This work contributes versioned compatible panel methods, a routed synthetic endpoint, independent physical-model audits, audited Pareto archives and matched-prefix evidence for route feedback. Limits include a small synthetic corpus, restricted slot and orientation domains, few independent repeats, deadline-sensitive solver incumbents, limited perturbations, and absence of reviewed project data. The statistical design treats six independent generator instances as blocks for exploratory comparisons. The bootstrap and omnibus effects must not be extrapolated to production panels.

Prioritize a representative approved PDM corpus and independently reviewed rule profiles. Extend the graph with terminal leads, wire classes and shared channel capacities before claiming a routed engineering advantage. Freeze practical decision margins, increase independent case families and repeats, and qualify route-aware geometry with exact or field-verified anchors. For the paper, distinguish the placement-only cold solver finding from the charged routing mechanism and show both effect sizes and resource costs.

## Verification and report inventory

The study retained 486 application trials across 48 pilot, 384 main and 54 stress runs. Every trial has an independently audited eligible feasible layout in its track. Native deadline outcomes remain in the snapshots and status tables. Across the three main reports, fresh replay independently recomputed 4,245 candidate audits and reproduced all HTML, PDF, CSV, JSON and figure files byte for byte. SQLite integrity, foreign keys, export samples and HTML links passed verification. The full locked test suite passed 151 tests.

The framework control reports independently rescored 238 BBOB and 33 strip candidate audits. Fresh execution of original replicate 0 reproduced all 12 BBOB configurations, counted traces and decision hashes, and all four spatial configurations, feasibility results and objective values. These runs use fresh IDs for the attempts under their original frozen experiment IDs.

The supplementary across-track Holm sensitivity gives adjusted omnibus values of 0.0003 for A, 0.0175 for B and 0.0008 for C. This correction applies to the three omnibus tests. The paired intervals still serve as exploratory effect summaries. Median wall time by 6/12/20 components was 319/915/1,500 ms for cold CP-SAT placement, 63/111/257 ms for standalone SA and 95/167/379 ms for channel-feedback SA. Limits and logging account for observed stop times in the run records.

- [All research reports and CSV/PDF inventory](.benchmark/panelflow-journal-20261222/index.html)
- [Framework validation report](.benchmark/panelflow-journal-20261222/framework-controls/index.html)
- [Standalone comparison](.benchmark/panelflow-journal-20261222/standalone.html) · [Hybrid comparison](.benchmark/panelflow-journal-20261222/hybrids.html)
- [Benchmark characteristics](.benchmark/panelflow-journal-20261222/instance_characteristics.csv) · [Omnibus analysis](.benchmark/panelflow-journal-20261222/omnibus_by_track.csv)
- [Example exported routed layout](.benchmark/panelflow-journal-20261222/example-routing-layout.json) · [Corresponding audited paths and source IDs](.benchmark/panelflow-journal-20261222/example-routing-audit.json)
