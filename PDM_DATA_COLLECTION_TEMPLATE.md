# Reviewed panel data collection template

Copy this form once per panel revision into an approved working location. Use one row per entity or relationship. The tables are a collection format. The existing strict JSON importer accepts only the fields mapped to [panel-pdm/1.0](src/algorithm_benchmark/tracks/panel/pdm.py) and its separate rule profile. Keep supplementary records linked by stable IDs and revision. See the [support and visit checklist](ENGINEERING_VALIDATION_READINESS.md).

**Status codes** — P means required for placement, R means additionally required for routed validation, C means required if applicable to the design or study claim, O means optional. A required list may be explicitly empty only after confirming absence. **★** requires expert confirmation against the cited source. Every example below is invented for illustrating a form field. Numeric examples describe geometry only. No example establishes a product specification, capacity, limit or safety rule. Replace bracketed text with sourced values or record the deficiency.

For each row capture `case_id | revision | record_id | source_key | locator | reviewer | date | status | note`. Status is pending, verified, disputed, unavailable or inapplicable. Inapplicable needs a reason. Record original values and units, conversion and tolerance alongside the normalized values. A pending, missing or disputed applicable hard requirement blocks the affected track. Never use zero, an empty list, unrestricted permission or a synthetic default for missing data.

## 1. Case and source register

| Status | Field or record | Unit and validation | Example |
|---|---|---|---|
| P | Case ID, revision, family ID, parent revision, type, origin, intended application | Stable IDs, distinguish design revision from file revision. Document lineage and classification | `P17 / r3 / F04 / r2 / machine control / company-derived` |
| P ★ | Owner and authorized use | Separate permission for internal research, redistribution of inputs, derived layouts, figures, aggregates and paper. Include scope, expiration, restrictions and approver | `PERM-04 / internal only / public release pending` |
| P | Source manifest, one row per document | Source key, issuer, document ID, edition/revision, date, location, checksum, access class and applicable records | `S01 / enclosure drawing / r3 / sheet 2 / [SHA-256]` |
| P ★ | Project basis and rule applicability | Intended installation, product variants, operating conditions and jurisdiction, applicable documents and exclusions with reviewer | `B01 / [approved design brief] / [scope decision]` |
| P | Import identity | `schema_version=panel-pdm/1.0`, `id`, `revision`, `unit=mm`, `frame=bottom_left_xy`, `rule_profile_ref` with ID/version | `P17 / r3 / RP17@3` |
| P | PDM provenance | `kind=project`, source ID and revision, nonempty evidence and redistribution status. Use approved only with corresponding owner permission | `project / S01 / r3 / restricted / [evidence locator]` |
| O | Study labels | Record measured complexity separately. Existing optional PDM tier accepts small, medium or large only. Scenario and generator seed are optional for project inputs | `scenario=retrofit` |

Use pseudonymous IDs, with a restricted crosswalk to original part and drawing references. For v1 use 1–200 characters starting with an alphanumeric character, then alphanumerics or `._:-`. Reserve room for derived instance suffixes. Hash the approved release after redaction and confirm dimensional and connectivity equivalence.

## 2. Enclosure, placement and mounting

The origin is the bottom left of the **usable mounting plane** viewed from the declared side. Positive x runs right and positive y runs up. Record the drawing-to-plane transform, datum, viewing side and orientation convention. In v1 the enclosure occupies [0,W] × [0,H]. Rectangles use their lower-left anchor. Lengths are positive integer mm and coordinates are nonnegative integer mm, each at most 100,000. Keep fractional source dimensions and approved conversion evidence. If mapping changes a fit or eligibility decision, stop and require an extended model.

| Status | Collection record | Unit and validation | Example |
|---|---|---|---|
| P ★ | Enclosure and usable plate | External W,H,D and usable W,H, depth, plate origin, offsets, edges, cutouts and unavailable regions. Identify actual modeled rectangle | `E01 / usable 600 × 800 mm / [depth, datum and exclusions]` |
| P ★ | Component inventory | One ID per physical device, part and variant, footprint W,H, depth, installed accessories, mounting interface, orientation and allowed rotations. Confirm included envelopes | `K01 / [part rev] / 30 × 50 mm / 0° / din` |
| P ★ | Mounting compatibility | `din` or `plate`, permitted rail IDs or plate locations. Record mounting clips, hole patterns, drill restrictions, required hardware and occupied width | `K01 / din / R01 / [clip drawing]` |
| C ★ | Rail and plate details | Rail ID, profile, horizontal start/end and y in mm, physical length, usable intervals, interruptions, end stops, load restrictions and plate fixing geometry. End greater than start | `R01 / x=40…540 / y=100 mm / [profile and limits]` |
| P ★ | Eligible anchors | Slot ID, x,y in mm, rail ID or plate indicator, allowable components, orientation, source of position grid. Confirm legally usable locations and exclusivity | `S01-A / (60,100) / R01 / K01` |
| P ★ | Position and mobility | Record released or observed x,y, orientation and rail/plate ID where available. Mark fixed, movable or unknown. Capture permitted motion, reasons and mounting datum | `K01 / (60,100) mm / 0° / R01 / movable` |
| P ★ | Zone register | ID, x,y,W,H in mm, function, required/forbidden/preferred meaning, membership, containment rule and exceptions. Confirm explicit absence if empty | `Z01 / (0,0) / 300 × 400 mm / [function]` |
| P ★ | Zone and group assignments | Device ID, required zone alternatives, preferred zones, group ID and any prohibited adjacency. Distinguish “any” from “all” | `K01 / required Z01 / group G1` |
| P ★ | Keep-outs and obstructions | ID, x,y,W,H in mm, affected layer, placement and routing applicability, boundary treatment, depth and reason | `KO1 / (20,300) / 40 × 80 mm / blocks_routing=true` |
| C ★ | Access and service envelope | Door swing, wiring access, tool approach, removal path, servicing mode, adjacent-device restrictions, hardware and installation order. Link drawings and tasks | `K01 / [tool outline] / [removal sequence]` |
| C ★ | Other mandatory site or product constraints | Capture thermal, mechanical, environmental and other restrictions with applicability, evidence and verification method | `K01 / [operating condition] / [source rule]` |

For v1, `components`, `slots`, `rails`, `zones`, `keepouts` and `nets` are required arrays. Record 2–100 components, 1–500 slots, at most 100 keep-outs and 1–500 nets. Each component requires `id,width,height,orientation_deg,mounting,terminals`. Only 0° is accepted. DIN requires a nonempty `allowed_rails` list and plate requires it empty. `required_zones`, `preferred_zones` and `functional_group` may default to empty or null. Every keep-out needs `blocks_routing`. A non-rail slot denotes plate. Fixed positions and per-device slot restrictions need separate compatibility review. A reference position is not a constraint unless explicitly required. Record reference layouts separately from inputs.

## 3. Connectivity and routing

| Status | Collection record | Unit and validation | Example |
|---|---|---|---|
| P ★ | Terminal register | Device ID, terminal ID unique on device, local x,y in mm from footprint origin, terminal function, connector and drawing reference. Verify in footprint including boundary | `K01:T1 / (8,12) mm / [connector]` |
| P ★ | Connectivity | Net ID, ordered endpoint IDs, circuit/function, external interface, topology, parallel conductors and intended physical connections. Reconcile every endpoint to schematic | `N01 / K01:T1 → X01:3` |
| R ★ | Conductor schedule | One row per physical conductor or approved modeled bundle, net and endpoint IDs, class, type, dimensions including insulation, multiplicity and occupancy basis. Keep nominal cross-section distinct from occupied area | `W01 / N01 / [class] / [outer diameter mm] / [occupancy rule]` |
| R ★ | Terminal exit and lead options | Terminal, candidate slot, allowed exit direction, entry/outlet, usable space and ordered lead geometry in mm. Include approved termination allowances, bend rule and obstacles at both ends | `K01:T1 / S01-A / [exit and polyline] / J01` |
| R ★ | Duct geometry and graph | Duct, segment, node IDs, endpoint coordinates, centerline, cross-section, branches, covers, direction, layer, transitions, obstructions and permitted entry points. Identify shared physical resources | `D01 / E01 / J01(60,160) → J02(200,160) mm` |
| R ★ | Capacity ledger | Resource ID, applicable occupancy unit and aggregation method, usable capacity, reserved/pre-existing load, permitted classes, evidence for every section and junction. Reconcile shared resources across links/directions | `D01:E01 / [unit] / [approved capacity] / [existing load] / RC01` |
| R ★ | Route restrictions | Allowed/prohibited segments and classes, segregation, sharing, bend/entry, crossing, supported lengths and installation requirements. Record exceptions explicitly | `W01 / [permitted path classes] / RS01` |
| C ★ | Reference installation | Released placement and wire itinerary, actual measured or calculated length by conductor, method, tolerance, deviations and as-built revision. Label estimated versus measured | `W01 / [ordered segments] / [length and method]` |

V1 requires exactly two endpoints on distinct components per net. Each endpoint has `component_id,terminal_id`. A terminal array is mandatory even when empty. Do not split a bus, multipoint circuit or parallel set without an approved physical connection mapping. The optional `routing` object requires 1–2,000 uniquely positioned nodes and up to 5,000 unique undirected orthogonal links. Each link needs ID and both node IDs. With a graph, **every** slot needs a valid outlet. Without one, no outlet may be named. A slot outlet is not a physical lead or a per-terminal connection. Collect both independently.

## 4. Rule and approval ledger

Repeat for **every** applicable constraint, including restrictions encoded by geometry, eligibility or connectivity. A source ID alone is insufficient.

| Field | Entry to complete |
|---|---|
| Identity and effect ★ | `[rule ID and revision] / [hard or preference] / [applicable objects, classes and conditions] / [exceptions]` |
| Operational definition ★ | `[predicate and comparison operator] / [source value and unit] / [converted value and unit] / [tolerance, equality, direction, aggregation]` |
| Authority ★ | `[issuer] / [document ID and revision] / [clause, drawing view or table] / [applicability decision] / [reviewer, role and date]` |
| Verification ★ | `[pass example] / [fail example] / [expected outcomes] / [independent checker] / [disposition and unresolved conflicts]` |
| Implementation | `[field mapping or extension needed] / [evaluator version] / [affected track] / [release hash]` |

Include component-to-component and obstacle gaps, directional or type-specific envelopes, zoning, mounting, segregation, conductor and capacity rules. The current `RuleProfile` requires ID, version, classification `reviewed_project`, and both `component_clearance` and `keepout_clearance`. Each needs a nonnegative integer `mm` and a source with kind `reviewed_project`, reference, revision and named `reviewed_by`. Record the two rules independently. The PDM reference must match exactly. The current global axis-gap model is usable only when the reviewer confirms equivalence. Never substitute its synthetic example values.

## 5. Release record

Complete `[family and split] [PDM and profile hashes] [source manifest hash] [approved mapping version] [independent reviewers] [eligible tracks] [blocked requirements] [permitted outputs] [release date]`. Attach an independently checked reference witness where available, a dimensional reconciliation, an endpoint count, and a list of fields that cannot be encoded. Keep reference decisions hidden from the optimizers. The [family classification](PDM_INDEPENDENCE_AND_COMPLEXITY.md) and [expert protocol](EXPERT_REVIEW_PROTOCOL.md) govern the study.
