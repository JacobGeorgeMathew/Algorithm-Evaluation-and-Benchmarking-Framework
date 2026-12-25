# PanelFlow engineering validation readiness

**Decision for the next study** — Ready for a company data visit and scope review. The current framework can import a reviewed project within its restricted finite-slot model. It cannot yet evaluate capacity-constrained physical wiring or establish an acknowledged layout handoff by the deadline. The study needs an approved data release, a scope-specific mapping and the qualification checks below before calibration and held-out testing.

The previous campaign provides synthetic baselines. Six independent main families underlie the 486 attempts across pilot, main and stress campaigns. The 15.1% placement proxy and 10.8% channel-only effects are planning evidence. The engineering study needs its own independent families and reviewed inputs. The current repository provides synthetic fixtures and a versioned benchmark interchange. No manufacturer-approved study release or verified mapping from a production PanelFlow export was identified. [Evidence audit](RESEARCH_EVIDENCE_AUDIT.md) · [Phase 6 scope](PHASE_6_PANEL_BENCHMARKS.md)

## Current support and boundary

Inspection covered the [PDM and relationship validators](src/algorithm_benchmark/tracks/panel/pdm.py), [formulation and independent evaluator](src/algorithm_benchmark/tracks/panel/formulation.py), [placement adapters](src/algorithm_benchmark/tracks/panel/algorithms.py), [search](src/algorithm_benchmark/tracks/panel/search.py), [pipeline registration](src/algorithm_benchmark/tracks/panel/journal.py) and [CLI](src/algorithm_benchmark/tracks/panel/commands.py). The models reject extra fields. A field being accepted by the schema does not guarantee a corresponding constraint or verified engineering interpretation.

| Area | Required or optional input today | Executable interpretation and limitation |
|---|---|---|
| Identity and source | Required schema, ID, revision, mm unit, bottom-left frame, provenance and rule profile reference. Provenance requires kind, source ID, revision, evidence and redistribution. Tier, scenario and generator seed are optional for project data | PDM/profile references, classifications and hashes are checked. Source authority and permission need human verification. Synthetic metadata has additional requirements |
| Enclosure | Required width and height, positive integer mm | One rectangular 2D mounting plane. No depth, door, stepped surfaces or layer model |
| Components | Required ID, width, height, orientation, mounting and terminal array. Optional group and zone lists. DIN requires allowed rails. Plate requires an empty rail list | Rectangular body, fixed 0° only. No alternative orientations, device-specific support patterns, accessories, thermal model or service envelopes |
| Mounts and positions | Required rail and slot arrays. Rail ID, x start/end and y. Slot ID and x,y with optional rail ID and conditional outlet | Horizontal rail fit and allowed IDs checked. A non-rail slot denotes plate. Slot coordinates are possible anchors. Input has no locked component position, plate hole pattern or general component-specific slot whitelist. Output resolves one anchor per part |
| Zones | Required array, possibly empty. Each zone is an identified rectangle | Whole body must fit in any listed required zone. Preferred zones yield soft misses. Group distance is a diagnostic. No independent electrical segregation or group adjacency requirement |
| Obstacles and clearance | Required keep-out array with rectangle and routing flag. Two mandatory profile gaps with sources and revisions. Project rules require named reviewer | All keep-outs constrain placement. Pair and keep-out gaps use maximum signed axis separation. No directional, product-pair, electrical or tool-access rule matrix. Routing blocks only interior intersections of marked keep-outs, allowing boundary contact |
| Connectivity | Required net array with two terminal references on distinct components. Terminal coordinates are local and inside the body | Manhattan terminal distance is a proxy. No multipoint topology semantics, conductor dimensions, terminal lead geometry, external endpoints without modeled components or class-specific routing |
| Graph | Optional for placement, required for routed formulation. Graph requires node and link arrays. Every slot needs one outlet when a graph exists | Orthogonal undirected centerlines, independent shortest paths and axis-change counts. No fill, congestion, conductor interaction, routing layers or bend radius. A graph on a placement instance adds diagnostics only |
| Decisions and export | Required component-to-slot assignments. Layout export includes absolute coordinates, rail IDs, zone IDs, translated terminals, nets and source digests | The independent evaluator reconstructs geometry and scores candidates. Graph routes are recomputed measurements, not submitted itineraries. No physical wire schedule in the exported layout |

The [collection form](PDM_DATA_COLLECTION_TEMPLATE.md) gives required fields, types, bounds, examples and approval slots. V1 limits include 100 components, 500 slots, 500 nets, 100 keep-outs, 2,000 graph nodes and 5,000 links. Empty rails, zones or keep-outs can be valid. An absent terminal array is invalid, even if a device has no terminals. Validate the actual usable geometry and rules before translating. The [existing example](examples/panel/small_open.pdm.json) and [profile](examples/panel/synthetic_rules.json) serve only as format references.

## Missing capabilities and acceptance tests

These are proposed changes requiring approval. Preserve the archived models and results. Add new versions only for approved needs. An incompatible mandatory rule blocks the case until supported or until the claim is explicitly narrowed to a defensible scope.

| Priority | Missing capability | Required evidence before use |
|---|---|---|
| Both tracks | Verified manufacturer/PanelFlow mapping, reviewed rule ledger, family lineage and scope eligibility | Reconcile dimensions, orientation, device identity, endpoints, units and references to source drawings. Record every omitted field. Verify successful import and round-trip, plus rejection of missing or conflicting applicable evidence |
| Both tracks | Explicit timely delivery with optional validated fallback | Log candidate, validation and consumer acknowledgment times. Test interrupted checkpoints, late acknowledgment, invalid candidates and timeout fallback. Separate retrospective availability from delivery |
| Both tracks | Study-specific definitions, release checks and analysis | Freeze two placement arms and three routing arms, per-case profile hashes and a new seed root. Verify matching PDMs and clocks. Store family IDs, four-level complexity and split outside the legacy three-tier field. Regenerate paired family estimates and delivery intervals from the ledger |
| Placement where required | Fixed devices, slot-specific eligibility, alternative orientation, mounting patterns, directional envelopes, pair restrictions and segregation | Encode only applicable approved rules. Apply them equally in domain generation, greedy, CP-SAT, Bottom-Left, SA and the independent evaluator. Check boundary cases and small exhaustive fixtures. Reject unsupported mandatory cases |
| Routing C1 | Shared resource mapping, capacity units, baseline occupancy, conductor demand and joint routing | Validate opposite directions, parallel wires, equality, overload and detours. Record bounded routing failures separately from proved infeasibility |
| Routing C2 | Terminal-specific leads, entrances, length accounting and legal transitions | Verify both ends, slot-dependent geometry and independent length calculations against approved examples |
| Routing C3 | Conductor class, dimensions, segregation, bend/entry and obstruction checks | Test an approved passing and failing case per rule and interactions under simultaneous load. Retain individual violation evidence |
| Routing C1–C3 | Explicit route-bearing CSM, shared router, independent itinerary verifier and reproducible export | Store and replay exact path and load records, independently check routes without recomputing replacement paths. Test missing wires, invalid joins, duplicate records and tampering. Disable unsafe pair-only caching |
| Routing controls | Placement-only prefix audit, strict one-call route-once and proxy finalization, charged feedback and comparable final selection | Test identical prefix hashes, count actual calls and stage work, verify deadline and failure handling. Log any retained fallback separately |
| Review and publication | Masked review packets, rule evidence and permission-aware outputs | Verify packet parity, stripping of method metadata, independent scoring and adjudication. Check redacted release against source. Keep restricted inputs separate from publicly replayable artifacts |

The built-in [panel campaign builder](src/algorithm_benchmark/tracks/panel/study.py) accepts one rule profile per campaign and includes a third hybrid in scalar mode. The [report exporter](src/algorithm_benchmark/reporting.py) requires approved redistribution because it includes frozen inputs. Restricted material must stay in authorized storage. Do not set approval to bypass this check. If cases require different profiles, use separately frozen, compatible campaign blocks or an approved per-instance mapping. Preserve family IDs and avoid pooling incomparable scopes.

## Company visit checklist

Use the [template](PDM_DATA_COLLECTION_TEMPLATE.md) for each candidate. Capture document revisions and locators while the engineer can resolve mismatches. Prioritize one complete, traceable development example over a large collection of drawings with missing rules.

### Before collecting files

- [ ] Identify the design owner, electrical and mechanical reviewers, manufacturing or service contact and authorized data custodian.
- [ ] Agree on permitted collection, storage, anonymization, derived figures, publications and redistribution. Ask separately about source files, rule excerpts, anonymized PDMs and aggregate results. Record restrictions and approval route.
- [ ] Agree on product categories, installation context, applicable specification sources and the engineering questions the study can address.
- [ ] Request a project list with parent designs, template or platform reuse, revisions and design variants. Identify independent families across different panel types and complexity levels. Reserve disjoint development, calibration and test families.

### For each candidate design

- [ ] Collect enclosure and mounting-plate drawings, dimensioned layout and actual usable coordinate frame, depth, offsets, doors, cutouts and obstructions.
- [ ] Collect a revisioned bill of materials, exact variants, component drawings, accessories, mounting hardware, actual orientations, installed and allowable positions, fixed elements and installation constraints.
- [ ] Obtain rail profile and span data, usable intervals, end stops, support and plate fixing details. Ask how permitted slot locations are determined and whether anchors can be shared.
- [ ] Request function and zone definitions, required and preferred memberships, segregation, clearance and accessibility rules. Trace each to documentary authority and reviewer.
- [ ] Reconcile schematics, terminal schedules and wire lists. Capture local terminal offsets, exit directions, external endpoints, multi-terminal connections, parallel wires and physical conductor identities.
- [ ] Obtain duct drawings and usable sections, approved capacity and occupancy calculation, existing loads, reserved space, branches, shared links, allowed routing classes and obstacles.
- [ ] Obtain conductor dimensions including insulation, termination and lead requirements, applicable bend and path restrictions, segregation and approved exceptions. Ask for one worked duct-load and route-length calculation with units.
- [ ] Capture service tasks, access tools and envelopes, replacement and assembly sequences, manufacturing requirements, applicable thermal or other restrictions, and evidence of actual build deviations.
- [ ] Request a reference placement, path schedule and independently checked lengths if available. Record whether lengths were measured, estimated or calculated. Keep reference decisions outside optimizer inputs.

### Before leaving

- [ ] Walk one device from bill of materials to mounting location, terminals, conductor and duct route. Check the drawing transform and reconcile all identifiers.
- [ ] Review each applicable hard rule with its owner. Record unresolved inputs, exceptions, example pass/fail cases, and responsibility for follow-up. Distinguish unavailable from inapplicable.
- [ ] Confirm whether the proposed panel family is a new design or a derivative. Record evidence and any permitted use of variants.
- [ ] Agree on practical delivery latency, allowable failure difference and a worthwhile length or proxy improvement for calibration. Obtain reviewer availability and independent adjudication support.
- [ ] Confirm the approved transfer channel, receiving custodian, source manifest, permissions, review date and release sign-off. Keep confidential data out of the repository unless separately authorized.

## Execution gates

1. **Collection and mapping.** Resolve missing data and permissions. Use two independent engineering checks on the mapping and rule applicability. Freeze the [family and complexity registry](PDM_INDEPENDENCE_AND_COMPLEXITY.md).
2. **Qualification.** Review the missing capabilities against actual source requirements. Obtain approval for narrowly scoped extensions. Validate exact and independently checked fixtures and timely delivery before using reviewed cases for calibration.
3. **Calibration.** Use separate families to measure variation, tune within documented allowances and power the delivery and quality endpoints. The proposed 24 routing and 18 placement families are provisional. Apply the [routing protocol](ROUTING_VALIDATION_PROTOCOL.md) and [placement protocol](PLACEMENT_VALIDATION_PROTOCOL.md), including the eight historical CP-SAT timeout cases.
4. **Study authorization.** Freeze source and rule digests, cases, seeds, limits, analysis and [blind review protocol](EXPERT_REVIEW_PROTOCOL.md). Obtain explicit approval before main execution. Use fresh campaign IDs and storage, preserving all historical artifacts.

The current preparation is limited to the six documents. No source or configuration changes, engineering approvals, new optimization trials or main campaign execution are part of this release.
