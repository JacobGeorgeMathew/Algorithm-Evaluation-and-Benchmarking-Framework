# Comparative Evaluation of Constraint-Aware and Routing-Informed Optimization Algorithms for Electrical Control Panel Layout Design

@subtitle PanelFlow research study   /   Preliminary manuscript for academic review

## Abstract

Placement decisions in an electrical control panel determine both the space available for components and the routes available to their connections. We evaluated whether constraint programming improves placement quality, how two objective priorities compare with evolutionary search, and whether routing feedback changes the quality of a refined layout. We used a common finite-slot model, independent solution validation and matched wall-clock limits. The three main comparisons shared six synthetic panel families. Across eight campaigns, all 486 trials had a feasible audited candidate available by the deadline. Cold CP-SAT reduced the mean of per-family median terminal distances by 15.1% relative to greedy placement. Two lexicographic CP-SAT passes attained mean per-family median normalized hypervolume of 0.717, compared with 0.692 for NSGA-II and 0.684 for greedy construction. Routing-feedback simulated annealing reduced modeled channel length by 10.8% relative to proxy-driven refinement. The paired difference was −119.1 mm with an exploratory 95% bootstrap interval of [−215.3, −38.8] mm. Median method time increased from 58 to 167 ms. These results concern synthetic layouts with unlimited channel capacity. Evaluation on reviewed industrial designs requires terminal leads, conductor-specific rules, shared duct capacities and expert assessment.

@keywords Electrical panel layout   /   CP-SAT   /   simulated annealing   /   multi-objective optimization

## 1. Introduction

An arrangement that fits an enclosure may still require long wiring paths. A component can sit near its electrical neighbor while a barrier forces the corresponding connections to travel around a duct network. Likewise, moving a device toward a preferred functional zone can increase its distance from several other devices. These interactions make a layout difficult to judge using geometry alone.

A designer who places components first and routes wires later may have to revisit apparently satisfactory placements. A manual review can resolve specific conflicts, but it provides limited information about the alternatives available under the same constraints. A search procedure can evaluate those alternatives systematically. Its value depends on how it defines feasibility, which quantities it minimizes and how much time it consumes.

PanelFlow provides the application context for this study. We examine the layout stage starting from a structured physical design. The experiments address three questions. Does a cold constraint solver improve on a fast constructive placement? Do opposite lexicographic priorities produce useful wire–zone trade-offs? Does evaluating routes during refinement improve the selected layout enough to justify the additional computation?

@page

## 2. Related work

### Electrical design and CAD automation

Digital-twin workflows already connect schematic information, device placement, wire paths and production data in control-cabinet engineering [1]. This integration motivates a physical layout model with traceable component and terminal identities. Text2CAD addresses a different input boundary. It generates sequential parametric CAD operations from language [2]. The present study starts with defined devices, mounting options and connections. It evaluates arrangements within that input rather than the accuracy of geometry generated from instructions.

### Geometric placement and optimization

Two-dimensional packing benchmarks characterize the placement of items subject to containment and non-overlap [3]. A panel adds restrictions such as rail eligibility and functional zones. Its connection graph also creates a cost that depends on the relative positions of particular pairs of components. Minimizing strip height alone cannot distinguish layouts with different connection costs inside a fixed enclosure.

CP-SAT combines integer constraint programming with satisfiability methods and linear relaxation [4]. Its ability to express discrete choices and disjunctive geometry makes it a useful comparator for a slot-based formulation. Genetic algorithms use selection, recombination and mutation to explore alternative designs [5]. NSGA-II extends population search through nondominated sorting and crowding measures [6]. Simulated annealing permits controlled acceptance of worsening moves during local search [7]. These techniques offer different ways to use a finite computation budget.

### Cabinet layout and routing

Pllana, Memeti and Kolodziej investigated Pareto simulated annealing for cabinet placement with wire length and heat convection as objectives [8]. Their work establishes direct precedent for multi-objective cabinet optimization. In a manufacturing setting, Shneor and colleagues studied automated robotic wiring planning from design documents, including port access and wiring order [9]. Those requirements motivate a distinction between a channel path and an installable conductor. Our model uses shortest-path search [10] on a simplified graph to examine the effect of routing information during placement.

### Comparative evidence

Optimization benchmarking requires explicit experimental conditions and consistent comparison rules [11]. The use of matched problem blocks draws on established methods for comparing algorithms over multiple datasets [12]. Hypervolume depends on the position of its reference point, which can change the contribution of different regions of a front [13]. We therefore retain the objective vectors and test the sensitivity of the observed ordering.

The contribution is a controlled comparison of existing optimization approaches on shared synthetic panel inputs. It combines independent candidate scoring, charged hybrid stages, two objective-priority orders and a matched-start routing comparison. The comparison tests how routing information changes search outcomes under a common deadline. It leaves industrial transfer and manufacturing suitability for subsequent evaluation.

@page

## 3. Problem formulation

### Engineering boundary and decision variables

In the broader PanelFlow design, the Canonical Engineering Model (CEM) denotes the upstream description of engineering requirements, device identities and connectivity. The benchmark implements a Physical Design Model (PDM) exchange boundary. It accepts explicit geometry, mounting choices, terminal references, rules and a channel graph. The experiments began with generated PDMs. They provide no evidence about automatic CEM conversion, schematic synthesis or CAD generation.

Let I be the set of components and S the declared mounting slots. Each component i has fixed width and height, zero rotation and a discrete choice of slot. Its lower-left corner is the selected slot coordinate. The enclosure is a rectangular mounting plane of width W and height H. Dimensions and positions use integer millimetres. The decision vector assigns exactly one legal slot to every component.

@eq 1 \mathbf{s}=(s_i)_{i\in I},\qquad s_i\in D_i\subseteq S,\qquad B_i=[x_i,x_i+w_i]\times[y_i,y_i+h_i].

The domain Dᵢ filters positions by enclosure containment, mounting, required zones and keep-outs. A DIN-mounted device needs an allowed horizontal rail, the matching baseline and a footprint within its span. A plate-mounted device needs a non-rail slot. If a component has required zones, its whole footprint must fit in at least one of them.

### Hard separation and preferences

For rectangles A and B, let l, r, b and t denote left, right, bottom and top coordinates. The gap test uses signed axis separation.

@eq 2 d(A,B)=\max\{l_A-r_B,\ l_B-r_A,\ b_A-t_B,\ b_B-t_A\}.

For distinct components, d must reach the component gap. Each component must also meet the keep-out gap against every obstacle. The synthetic profile uses 2 mm and 1 mm respectively. These are generator parameters without engineering authority. This test permits separation along either axis. It does not model a Euclidean clearance envelope. The validator also checks component identity and complete coverage.

A preferred zone is a soft attribute. A component contributes one miss when it has a preference and its footprint lies outside every preferred zone. Required-zone failures remain hard violations. Functional group distances and rail usage are descriptive measurements.

### Connectivity and the placement objective

Each net connects two terminals on distinct components. A terminal position p is the assigned lower-left corner plus the terminal's local offset. Track A minimizes the sum of Manhattan distances over the net set E.

@eq 3 L(\mathbf{s})=\sum_{(a,b)\in E}\left(|p_{a,x}-p_{b,x}|+|p_{a,y}-p_{b,y}|\right).

This proxy omits terminal exit paths, detours, bends and termination allowances. A small value indicates close terminal pairs under the chosen distance convention.

@page

### Multi-objective and routed formulations

Track B minimizes the vector (L, Z), where Z counts preferred-zone misses. One feasible vector dominates another when it is no worse on either objective and strictly better on at least one. This preserves alternatives for which a shorter terminal distance requires accepting additional preference misses.

Track C adds an undirected orthogonal graph G. Each slot names one outlet node. Links crossing the interior of a routing-blocking keep-out are excluded. Boundary contact is allowed. The length of an edge is the coordinate distance between its endpoints. For every net, both assigned outlets must be connected. The objective sums their shortest-path distances.

@eq 4 R(\mathbf{s})=\sum_{(a,b)\in E}\operatorname{dist}_G(o(s_{i(a)}),o(s_{i(b)})).

Here i(a) identifies the device containing terminal a and o maps a slot to its outlet. Equal-length paths favor fewer changes of axis, then link order. Nets can share edges without capacity limits. Two terminals may map to the same outlet, giving zero channel distance for that connection. The modeled length excludes both terminal leads.

## 4. Proposed methodology

@fig 1 Research workflow. The evaluator reconstructs each candidate from stored decisions and the frozen physical model.

### Generation and method interfaces

The generator samples mounting anchors, then assigns footprints, compatible rails and zone requirements using those anchors. This favors instances with a feasible starting configuration. The sampled assignment is withheld from the optimizers. Each component has an input and an output terminal. A chain connects consecutive devices, with additional sampled pairs. The congested regime increases connectivity and obstacles, restricts mounting options and changes the footprint distribution. Its name refers to the generated geometry and connectivity.

An adapter maps the PDM and rules into a Canonical Problem Model (CPM) containing the formulation, objective definitions and instance metadata. Each registered optimizer translates this model into its own representation. The Canonical Solution Model (CSM) stores slot assignments, availability timestamps, solution sets and lineage. Thus an integer solver and a population search can be compared through the same geometric evaluator.

The audit reconstructs rectangles and translated terminals and independently evaluates constraints and objectives. For routed layouts it recalculates paths from the stored assignment. This separates scoring from the optimizer's reported values. The search and auditor share a shortest-path routine, which limits the independence of routing verification.

@page

### Standalone methods

Greedy placement processes the most constrained devices first, breaking ties by decreasing footprint area and device ID. It selects a compatible slot using the current distance over connected pairs already placed, preference misses and position. Bottom-Left uses the same component order and takes the earliest compatible position in increasing y and then x. In Track B, greedy construction runs with each objective first.

Cold CP-SAT links a slot index to coordinates and a preference indicator using allowed assignments. It expands each rectangle by the pair gap in both dimensions and applies a two-dimensional non-overlap constraint. Absolute coordinate differences encode the wire proxy. Cold execution starts without a placement hint. The mixed-integer linear programming (MILP) comparator instead uses binary slot selectors, pairwise conflict inequalities and continuous variables bounding absolute terminal displacements.

Simulated annealing (SA) proposes a slot relocation or a swap with legality checks. For a worsening scalar move of size Δ, the acceptance probability is exp(−Δ/T), where T decreases geometrically. The genetic algorithm (GA) uses a population of legal assignments, tournament selection, component-wise crossover and repeated legal mutations. An invalid crossover reverts to a parent. The multi-objective variant ranks candidates by nondomination and crowding and retains a nondominated archive.

@table 1

### Lexicographic passes and hybrid stages

The first CP-SAT pass prioritizes wire distance and the second prioritizes zone misses. The integer weights enforce these priorities at optimality.

@eq 5 \min\, (|I|+1)L+Z,\qquad \min\, (|E|(W+H)+1)Z+L.

An improvement of one unit in the primary objective outweighs the full range of the secondary objective. This gives each objective priority in turn. The first pass receives half the remaining time at its start. The second receives the remaining allowance. Intermediate candidates from both passes contribute to the assessed front.

The hybrids pass a constructive layout to SA or transmit a greedy or GA assignment as a CP-SAT hint. Hints leave variables free. The zero-proposal control charges the same Bottom-Left initialization and handoff as the SA continuation.

@page

### Routing policies and execution

All routing arms start with Bottom-Left. The route-once policy evaluates the construction without search moves. Proxy SA ranks moves by L and routes the selected placement. Feedback SA ranks first by the number of disconnected nets and then by channel length. Worsening moves can be accepted within a fixed disconnected-net count. The pipeline audits the shared prefix and can retain a better feasible candidate from an earlier stage. Consequently, the comparison concerns the complete pipeline, including its selection policy.

A sequential worker executes each attempt. The clock starts after worker readiness and includes method preparation, model construction, optimization, stage transfers, online pipeline audits and normalization. Blocking checkpoint persistence consumes budget. Startup and the independent offline audit are separate measurements. The supervisor can stop a worker at the deadline. The framework stores attempt states, stage records and evaluations in SQLite and retains decision payloads by content hash.

## 5. Experimental setup

@table 2

@table 3

@fig 2 Complexity across the six families. S, M and L denote small, medium and large. Regimes differ in placement options and connectivity.

Pilot seeds 41201–41203 used one repeat per cell. The main seeds were 41910–41915. Stress cases removed one rail slot in A or one graph edge in C from each congested family.

@page

### Repetition and environment

Pilot results informed the frozen limits. No matched tuning budget was documented. Four repetitions per main cell provided breadth across methods at limited cost. The independent comparison unit is the family. Repeating a deterministic constructor primarily measures execution variation.

The planning root was 410226. The seed derivation includes the experiment configuration, method, instance and replicate. Stage streams also depend on the stage identity and invocation order. The study used distinct algorithm stream values across all 486 trials. Sharing a replicate index does not imply an identical sequence of stochastic moves. The planner groups dispatch by instance and replicate and uses seeded ordering.

The recorded host exposed four logical CPUs on x86-64 Linux 7.3.9 with glibc 2.44. Runs used one worker and one thread. The environment recorded Python 3.12.16, SQLite 3.55.0, OR-Tools 9.15.6755, SciPy 1.18.1 and NumPy 2.5.5. CPU model, clock policy, affinity and physical memory were unavailable. Peak resident memory was sampled at 20 ms intervals, so short peaks may be missed.

### Endpoints and statistical analysis

The primary endpoint uses the first attempt and candidates available by the wall cutoff. An independently feasible candidate counts toward availability even when the solver times out. Scalar quality uses the minimum audited objective. Track B uses the nondominated union of all eligible audited vectors for that run. Explicit terminal sets and time-limit stops are counted separately. An archived checkpoint can be recovered after the run, but its timestamp does not establish timely handoff to a user.

For each method m, the reported quality Q is the mean of the six family medians. Here q is the eligible run endpoint and r indexes repetitions.

@eq 6 Q_m=\frac{1}{6}\sum_{i=1}^{6}\operatorname{median}_{r}(q_{imr}),\qquad \Delta_{a,b}=Q_a-Q_b.

The study uses 3,000 percentile bootstrap draws, resampling families and independently resampling repeats within each selected method–family cell. Paired effects have native units and exploratory 95% intervals. The matched-prefix analysis instead takes the median of within-replicate differences in each family. The bootstrap treats six blocks as exchangeable despite the fixed strata.

Within each track, the Friedman statistic evaluates the omnibus rank pattern using 9,999 within-block permutations plus the observed arrangement. Kendall's W describes rank agreement. Holm adjustment across the three omnibus tests is a sensitivity analysis. Pairwise intervals remain unadjusted, and the frozen analysis makes no pairwise significance tests.

## 6. Results and discussion

All 384 main trials had an eligible feasible candidate under their track rules. Each comparison includes the time-limited attempts and uses equal family weights. Absolute quality differences in millimetres depend partly on the number of connections. The percentage reductions below are ratios of the aggregate differences to the corresponding baseline means. The dispersion columns in Tables 4–7 describe differences across families. For example, the wide placement ranges reflect the different numbers of devices and nets. They should not be read as variation across seeds on a fixed panel.

@page

### 6.1 Constraint-aware placement

@table 4

@fig 3 Standalone placement quality. The bar length is the mean of six medians. Lower values indicate shorter terminal distances.

@fig 4 Family medians for greedy, cold CP-SAT and GA-assisted CP-SAT. Points follow generator-seed order in Table 3. Lines guide comparison across discrete cases.

Cold CP-SAT achieved 938.7 mm against 1,105.0 mm for greedy construction. The difference was −166.3 mm, or a 15.1% reduction using the greedy aggregate as denominator. The exploratory interval was [−230.5, −104.8] mm. All six case medians favored CP-SAT. The reduction ranged from 56 mm in the small congested case to 308 mm in the large open case. Cold CP-SAT and MILP differed by −9.3 mm with an interval spanning zero. The data leave their relative quality uncertain.

Median method time increased from 5.3 ms for greedy to 915.4 ms for CP-SAT.

@page

### Checkpoints, proofs and hybrid comparisons

All 24 cold CP-SAT attempts had feasible candidates. Sixteen completed with a native optimal status, a proof within the deadline and an explicit final set. These were the four repeats on each small and medium family. The supervisor stopped all eight large-family attempts at the wall deadline. Their 177 stored incumbent candidates passed the independent audit. None of these eight attempts returned a final set or a native terminal proof.

Including eligible incumbents preserves both largest families. Only the 16 proven outcomes establish optimality for the finite-slot objective.

@table 5

@fig 5 Placement pipeline quality under the common root limit. The zero-move control charges the shared prefix.

GA → CP-SAT gave the lowest mean proxy among the tested placement hybrids, at 946.7 mm. It improved on GA alone by 151.8 mm. Its difference relative to cold CP-SAT was +8.0 mm [−18.0, 54.8]. The hinted median was 19 mm lower on the large congested family. Initializer cost reduces solver time.

Bottom-Left → SA improved on its zero-proposal control by 533.5 mm. All 24 paired construction hashes matched. Relative to standalone SA, the seeded approach differed by only +2.3 mm [−22.4, 31.1]. The benefit of adding search to Bottom-Left did not extend to a clear advantage over standalone SA.

@fig 6 Recorded incumbent traces for family 41915, replicate 0. Points mark strict improvements. Horizontal extensions retain the last available value through the cap. The traces illustrate timing for one case.

@page

### 6.2 Multi-objective physical layout

For each instance, the analysis divided L by |E|(W+H)+1 and Z by |I|+1. Both bounds are strictly above the corresponding objective values. With the scaled reference (1, 1), hypervolume (HV) is the area of the union of rectangles stretching from each nondominated vector to that reference. A larger area is preferred. The indicator measures dominated area within the selected box.

@table 6

@fig 7 Nondominated audited vectors for the large congested family 41915, replicate 0. Connecting segments guide the eye. Intermediate positions on a segment need not be attainable.

@fig 8 Mean per-family median hypervolume. The integration uses the same fixed reference for all methods within each instance.

Two-order CP-SAT produced the highest observed aggregate HV. Compared with NSGA-II, the difference was +0.0246 [0.0080, 0.0435]. Four family medians favored CP-SAT and two tied. NSGA-II exceeded greedy by +0.0084 [−0.0198, 0.0364]. All methods had a median of two distinct nondominated vectors per run. Ranges were 1–5 for CP-SAT, 1–4 for NSGA-II and 1–2 for greedy.

Seven CP-SAT runs lacked explicit final fronts but yielded eligible incumbents.

@page

@fig 9 Reference sensitivity. The same vectors were rescored at three expanded references. Areas above one reflect the larger reference box.

Two priority orders cannot certify a complete frontier. No independently verified reference set was available. The ordering of aggregate areas remained CP-SAT, NSGA-II and greedy for all four reference choices. This is a post hoc sensitivity analysis over expansions of the original box. It leaves open whether tighter bounds or different engineering preferences would change the interpretation. NSGA-II completed its configured 20 generations under the shared cap. Its median method time was 254.9 ms compared with 959.6 ms for CP-SAT. The experiment compares these settings and cannot establish the outcome of equal tuning or a longer evolutionary search.

### 6.3 Routing-aware optimization

@table 7

@fig 10 Channel length across routing policies. Each bar averages six family medians from the same physical inputs.

@fig 11 Family-level differences in channel length and the exploratory 95% bootstrap interval for the mean difference. The vertical dashed line marks equal median performance.

@page

### Computational cost and paired evidence

Feedback reduced the aggregate from 1,104.9 to 985.8 mm, a 10.8% change relative to proxy SA. The paired difference was −119.1 mm [−215.3, −38.8]. Five case medians decreased and one tied. All three policies returned explicit finals matching best eligible values.

@table 8

@fig 12 Wall time distributions for all main arms. Boxes span the interquartile range, with median lines, whiskers extending to the last observations within 1.5 IQR and points outside those limits. The horizontal axis is logarithmic.

Median method time rose from 58.2 to 166.9 ms (2.87 times). Median refiner-side path calls increased from 15 to 196.5, excluding separate audit recomputation.



@page

### Statistical interpretation

@table 9

The omnibus Friedman statistics for A, B and C were 49.984, 7.636 and 11.565, respectively. Their permutation p-values were 0.0001, 0.0175 and 0.0004. Kendall's W was 0.926, 0.636 and 0.964. The corresponding Holm-adjusted omnibus values were 0.0003, 0.0175 and 0.0008. These estimates describe rank patterns across the tested method sets. They cannot identify a particular pair as statistically superior. The smallest attainable permutation p-value under the reported procedure was 0.0001.

All 24 proxy and feedback prefix pairs had identical starting-layout hashes. The paired-start analysis gave −120.1 mm, close to the primary contrast. This analysis uses a different aggregation order. Later search streams remain independent. The common starting position prevents an initial arrangement advantage, but it does not align subsequent move proposals.

### Perturbation checks

All 54 stress trials had feasible candidates. Under slot removal, cold CP-SAT had the lowest or tied lowest median among the three tested placement arms in each affected family. Following edge removal, feedback SA retained a lower channel-length median than proxy SA in each of the three congested families. These are new optimizations on related cases. The perturbations test sensitivity to particular changes and cannot establish reliability under arbitrary disruptions.

## 7. Threats to validity and limitations

### Internal validity

The shared cutoff limits maximum computation. Constructive methods finish quickly, native solvers may stop at proof or timeout, and search algorithms have finite proposal or generation limits. The observed comparisons apply to those complete strategies. Wall-limited search can vary with host load. The analysis includes feasible incumbents when explicit finals are unavailable. An application that requires a fully validated and acknowledged output by the deadline would need a separate delivery measure.

Search and evaluation share a path helper, creating a risk of common errors. Independent itinerary checking remains necessary.

@page

### Statistical and construct validity

Only one synthetic family represents each size–regime combination. Four repeats provide sparse estimates of within-family variation. Fixed regimes also couple device count, channel topology, obstacles and connection count. The design cannot identify the effect of any one complexity factor. Bootstrap intervals are exploratory, and favorable point estimates do not establish engineering relevance.

The wire proxy measures terminal separation. The routed endpoint measures graph distances between outlets. Neither measures the actual conductor installation. An unlimited-capacity graph may accept many nets along the same bottleneck. The evaluated model omits physical leads, conductor dimensions, segregation rules, bend radii and shared finite duct capacity. The recorded turn count measures changes in graph axis.

### External validity

Synthetic anchor sampling favors feasible layouts. The model uses fixed orientations, rectangular footprints and predetermined mounting slots. Actual panels may require additional mounting patterns, envelopes, access paths or functional restrictions. The six main families share a single generator recipe. They cannot establish transfer across industrial panel types, manufacturers or installation workflows. The study evaluates no thermal behavior, maintainability or manufacturing acceptance. An industrial feasibility study would need to verify that the slot set covers the intended design choices. A fixed grid can exclude valid physical placements and change which methods appear effective. The applicable engineering rules must be traceable to the specific device variants and installation context.

## 8. Conclusion and future work

Cold CP-SAT gave the lowest mean terminal proxy on the tested placement cases. Greedy construction offered a substantially faster baseline. GA-assisted CP-SAT achieved the lowest observed hybrid aggregate, with uncertain improvement relative to the cold solver. In the multi-objective track, two lexicographic orders achieved the largest observed normalized HV. The limited evolutionary configuration and incomplete reference front constrain interpretation.

The routing comparison provides a focused hypothesis for engineering validation. Using shortest-path information in SA reduced the modeled channel-length aggregate by 10.8% while increasing median method time by approximately 109 ms. Both refinements achieved complete graph routing in every main trial. The study therefore identifies a length–latency trade-off but provides no evidence of improved physical routing feasibility.

The next study should collect independently reviewed PDMs with documented mounting, clearance, terminal and conductor requirements. A shared router should account for leads, simultaneous duct occupancy and admissible wire classes. An independent checker should validate the actual itinerary. Cold CP-SAT and greedy placement can be compared on a compatible subset of the families used for routing validation. Sample sizes and repeat counts should follow disjoint calibration and the required precision for delivery and quality outcomes. Blinded electrical panel designers should assess accessibility, grouping, wiring practicality, maintainability and manufacturability. These activities remain planned.

@page

## Appendix A. Evidence accounting and reproducibility

@table 10

The 33 versioned track instances correspond to 15 distinct PDM payloads from nine generator families. The main comparisons use six of those families. Across the eight campaigns, 5,175 candidate records correspond to 3,474 distinct decision-payload hashes. Every trial had a feasible candidate by the cutoff. The main report replays recomputed 4,245 candidate audits and matched all three original report bundles byte for byte. Verification for this paper reevaluated all eight campaigns from stored decisions.

Separate controls compared random search with differential evolution on boxed BBOB and Bottom-Left with CP-SAT on integer strip packing. Their archives contained 36 and 12 trials, with 238 and 33 candidate audits respectively. The archived replay of replicate zero reproduced the recorded outcomes for 12 numerical and four spatial trials. These controls are outside the application totals. The paper's evidence extract supplies trial IDs, settings and figure data for review. Exact replay of archived analysis does not guarantee identical wall-limited solver behavior on another machine.

### Verification procedure

The verification script reconciles the frozen plan and snapshot identifiers with the SQLite configuration and attempt tables. It checks integrity and foreign keys, compares decision and objective rows, and recalculates each profile's hard outcomes from the content-addressed payload. A second aggregation selects the best eligible scalar candidate or the nondominated vectors. For HV it integrates vertical slices of the dominated region and compares the result to the archived indicator. The statistical profiles regenerate the pairwise and omnibus summaries.

The BBOB control used a budget of 61 objective calls per trial on three functions at dimensions two and five, with a separate ten-second wall limit. The spatial control used a three-second wall budget on two strip instances. Replays matched configuration, feasibility and objective quality. The numerical replay also matched counted traces and decision hashes. These tests concern the archived execution paths.

### Data availability

The accompanying evidence map identifies the campaign, experiment, attempt and solution records used by each quantitative claim. The manuscript package includes the verified trial extract, table data, plotted values, bibliography and editable source. The complete audit can be repeated with the local research archive and locked environment. Neither script launches optimization trials.

@page

## References

@references
