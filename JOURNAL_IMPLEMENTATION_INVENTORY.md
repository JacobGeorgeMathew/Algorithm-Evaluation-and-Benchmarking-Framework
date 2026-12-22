# PanelFlow journal implementation inventory

This inventory distinguishes the executable starting point from the research additions. The catalog, adapter contracts, canonical models, SQLite store, supervisor, stage scheduler, and report bundles remain the experiment infrastructure.

## Executable starting point

| Area | Verified repository coverage |
|---|---|
| Standalone controls | Fixture candidate on bounded sphere. Random Search and SciPy DE on boxed IOH BBOB f1, f3 and f8 at dimensions 2 and 5, instance 1. Bottom-Left and OR-Tools CP-SAT on fixed-orientation integer strip packing. Strip SA, permutation GA, order descent and CP-SAT refinement. |
| Framework hybrids | Strip Bottom-Left → SA and zero-step control, GA with memetic local descent, GA → CP-SAT, memetic GA → CP-SAT, and cooperative serial SA. Stage-aware storage records leases, handoffs, provenance, candidates and diagnostics. |
| Registered instances | Bounded sphere fixture, six boxed BBOB instances, two exact strip anchors, one overfull strip control, and an order-sensitive strip fixture. Phase 6 has six seeded panel designs and three Pareto companion cases. Phase 7 provides archived bundles and selective reruns. |
| Panel standalone and hybrid | Panel slot greedy and CP-SAT on scalar wire proxy and wire/zoning. CP-SAT uses opposite lexicographic priorities for the two-objective companion. Panel greedy → hinted CP-SAT uses one wall allowance and scalar selection. The scalar pipeline policy cannot handle Pareto archives. |
| Metrics | Audited feasibility, objective, eligible cost trace, reference gap, target timing where defined, runtime, memory, counters, diagnostics, strip density and slack, panel clearances and placement violations, wire proxy, rail occupancy, group distances, preferred zones, channel length, turns and route counts. Pareto helpers support 2D hypervolume, IGD, IGD+, additive epsilon and extent with appropriate references. |
| Statistics | Descriptives, paired bootstrap of within-instance repeats and optional independent-instance resampling, paired t and signed-rank, permutation Friedman, Holm, paired standardized effect, rank-biserial and Kendall W. Shapiro/Levene diagnostics and independent Kruskal–Wallis/Cliff's delta are available as functions. |
| Reports | Frozen inputs, reproducible CSV/JSON/HTML/PDF, vector plots, checksummed blobs, report replay with optional independent reaudit, method/instance summaries, box plots, convergence, scaling, Pareto views, stage cost and ablation summaries. |
| External exchange | Pinned IOH oracles and independent audits, native PBO OneMax direction/logging probe, scalar IOH projection checked through IOHinspector, and native scalar COCO BBOB import verified with cocopp. Live R IOHanalyzer and biobjective COCO are open. These integrations serve the framework controls. |

[Implementation and replay evidence](PHASE_7_PUBLICATION.md) · [Phase 6 PDM details](PHASE_6_PANEL_BENCHMARKS.md) · [PanelFlow candidate formulations](ALGORITHM_CATALOG.md#panelflow-journal-candidates)

## PanelFlow application boundary

The available versioned PDM contains a fixed enclosure, rectangular component dimensions, fixed 0° orientation, integer-millimetre anchors, DIN and plate mounting types, rail spans and slots, required and preferred functional zones, groups, relative terminal coordinates, two-terminal electrical connections, rectangular keep-outs and an optional undirected orthogonal channel graph. Its rule profiles hold a sourced component gap and keep-out gap. The independent evaluator validates coverage, enclosure, mounting, required zoning, keep-outs and directional separation. The pilot data, clearances and rules are explicitly synthetic.

The repository has no reviewed panel/part data, assembly and service envelopes, approved separation profiles, conductor schedules, channel capacities, terminal leads, bend rules or validated thermal model. Realistic validation requires these inputs and permission to use the records. The journal's executable routing study therefore concerns complete outlet-to-outlet reachability and channel path length with independent uncapacitated paths. Accessibility, maintainability, compact-enclosure selection, arbitrary orientations, thermal performance and physical wire installation remain unmeasured.

## Candidate disposition for this study

| Candidate | Implementation and experiment decision |
|---|---|
| Panel greedy | Existing A/B control. Uses ranked legal mounting candidates, component ordering, terminal proxy and preference ties. Fast deterministic construction can stop at a partial layout. |
| Bottom-Left | Existing strip method. Added a panel slot variant for A and the common C initializer. Rank parts by domain size/area and choose the lowest legal slot, then leftmost. Can get stuck on tight instances. |
| MaxRects | No registered adapter. Free-space update and its interaction with the slot and mount rules need separate verification. Eligible in a later rectangular stratum with matched controls. |
| SA | Existing strip backend. Added panel relocation/swap over legal assignments for A. Default 500 proposals, initial 28 mm temperature and 0.99 cooling. Optional audited placement hint. Initialization or local moves can stall on constrained domains. |
| GA | Existing strip backend. Added panel feasible-assignment GA for A. Defaults use 12 individuals, 20 generations and three mutation proposals per child. Uniform slot inheritance uses parent fallback for conflicts. The usable population can be less diverse in tight spaces. |
| NSGA-II | Added a domain-specific B adapter with the same feasible variation, binary tournaments, nondominated ranking and crowding. Emits independently audited archives. The same population and generation defaults apply. Finite sampling yields an observed front. [NSGA-II method reference](https://pymoo.org/algorithms/moo/nsga2.html) |
| PSO | Absent. Real-vector movement requires a separately qualified decoder or continuous layout model. Excluded. |
| DE | Implemented for real-vector BBOB. A distinct decoder would be required for discrete panel states. Retained only as a framework control. |
| ACO | Absent. Useful evaluation would need meaningful route alternatives coupled by a shared network resource. Deferred with the capacity-aware formulation. |
| CP-SAT | Existing strip and A/B panel models. Uses a single solver worker, finite eligible slot tuples, pair separation and terminal-distance expressions. Cold and hinted methods share hard rules. Limits leave incumbents or proof status when available. The B comparator uses two lexicographic searches within one wall allowance. |
| MILP | Added cold A model through pinned SciPy/HiGHS. Binary eligible state selectors, explicit conflicting-pair inequalities and linear absolute terminal offsets. One solver thread, zero default gap, independent decoding/audit. Model build grows with state-pair count. The blocking interface exposes the incumbent when the solver returns within budget. [SciPy MILP](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) |
| Tabu Search and VNS | Absent. The new verified move layer gives them a compatible starting point. Deferred pending evidence for memory- or neighborhood-driven improvement. |

The evaluated hybrid arms are Bottom-Left → SA with a matched zero-proposal prefix, GA → CP-SAT, the existing greedy → CP-SAT control, and bounded route-feedback refinement against route-once and proxy-only placement refinement. GA + local search is implemented on strip only. MaxRects + SA, panel GA + local search, NSGA-II hybrids and partitioning-assisted search require their own verified operators or archive policy. A separate SA → CP-SAT study would help distinguish warm starts but would add an exploratory arm to the current comparison. [Candidate gates](HYBRID_PIPELINE_SPEC.md#panelflow-hybrid-candidates)
