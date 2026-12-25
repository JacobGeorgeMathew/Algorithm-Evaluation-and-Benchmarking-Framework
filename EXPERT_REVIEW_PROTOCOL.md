# Blind engineering review protocol

The review assesses practical layout suitability within a declared scope. Automated checks establish compliance with encoded predicates. Designers assess access, installation, wiring and servicing using approved project evidence. Neither assessment authorizes manufacture or certifies the installation.

## Roles and preparation

- Appoint a coordinator who does not score layouts. Keep the method key, study outcomes, reference designs and access-controlled crosswalk with that coordinator. Use two experienced panel designers per packet, independent of implementation and each other. Recruit a third for adjudication. Record experience with the panel type, installation and service tasks, training, conflicts and familiarity with the source design. Reassign a reviewer with a material conflict.
- Calibrate on separate development cases showing a blocked task, a major redesign, a minor revision and an acceptable outcome. Practice distinguishing hard restrictions from preferences and absent evidence. Resolve ambiguous anchors and freeze the instructions, rubric revision and applicable tasks. Record training and agreement separately from held-out evaluation.
- Preassign one replicate index per family using a recorded random selection shared across arms before seeing results. Review the actual timely delivered layout under the frozen policy. Record non-delivery with the planned arm and family in a separate ledger. Do not substitute a successful retry, best-of-seeds layout or another family. If reviewing additional indices, preselect them by the same rule and cluster inference by family.
- Include all compared arms in eligible families. For placement-only outputs, provide the same approved downstream routing assessment for each arm if wiring practicality is in scope. Label it as a separate review input and record its computation independently. If no route exists, reviewers can evaluate accessible terminal locations but cannot assess actual installed wiring. Use unknown or an authorized scope exclusion for the missing task.

## Standardized packet and masking

Generate one neutral packet per selected layout. Assign opaque packet IDs independent of method and rank. Give both reviewers the same dimensioned views, scale, legend and stable anonymous component labels. Include relevant enclosure, rail and plate drawings, device envelopes, installation and service tasks, functional requirements, terminal schedules, applicable rule sources and approved exceptions. For routing include conductor itineraries, lead geometry, cross-sections, section loads and capacity evidence. Retain auditable links from view labels to source IDs.

Strip algorithm and pipeline names, run IDs, seeds, file metadata, times, rankings, objective summaries, proof status, optimization logs and evaluator verdicts. Use identical rendering and presentation. Keep source identifiers essential for engineering review in a neutral form. Check packet completeness and metadata before dispatch. Randomize packet order independently per reviewer using recorded seeds, interleave families and avoid consecutive variants. Do not present side-by-side rankings. Record recognition or source familiarity before unblinding. Keep the key sealed until ratings and adjudication are locked.

## Reviewer instructions

Read the approved scope and evidence. Work through each task independently using the same installation conditions and prescribed tools for all layouts in a family. Trace the circuits and service tasks designated before review. Inspect every identified mandatory restriction. Document the location, affected component or conductor, applicable rule and practical consequence. Do not infer clearance or device requirements from appearance. Do not discuss ratings with the other reviewer. Record uncertainty and suspected hard violations, including gaps in the automated model.

Use the following **ordinal** scale separately for each dimension. Score the most consequential supported issue. A known mandatory blocker is a 0 even if other evidence is missing. Flag missing evidence separately.

| Code | Meaning |
|---|---|
| 0 — Blocked | A mandatory requirement fails or the task cannot be completed in the reviewed design |
| 1 — Major rework | The task requires relocating equipment, revising mounting, rerouting or changing the build plan substantially |
| 2 — Minor rework | A localized correction is needed without changing the main placement, wiring topology or build approach |
| 3 — Suitable | The documented task is feasible under the reviewed scope without a required change |
| U — Unknown | Required evidence is absent, conflicting or insufficient to establish a rating |
| NA — Outside scope | The approved task is inapplicable. State the exclusion and its authorization |

### Rubric and evidence prompts

| Dimension | Required observations | Example distinction |
|---|---|---|
| Mounting feasibility | Verify interface, rail profile and usable span, plate fixing, support, accessories, tolerances and physical installation order | An incompatible interface blocks installation. A required change of mounting location is major rework when the task remains possible |
| Component accessibility | Inspect terminal approach, handles, fasteners, tool envelopes, door motion and approved service access | Record the obstructing geometry and required task. A missing tool envelope warrants U when necessary |
| Functional grouping | Trace device roles and required segregation. Identify deviations from approved grouping preferences and their effect on work | A hard segregation failure is a blocker. A grouping preference alone cannot create a hard violation |
| Wiring practicality | Trace both ends and the entire selected route. Check lead access, entry, bend constraints, occupancy, segregation, fastening and labeling | A blocked path or violated hard limit is a 0. A documented local labeling correction may be a 2 |
| Maintainability | Perform a drawing-based replacement or inspection walkthrough under the prescribed service state. Identify necessary disconnections and neighboring removals | Record affected devices and steps. Distinguish normal approved removal from additional work |
| Manufacturability | Review drilling or fastening access, assembly order, tooling, duct covers, route installation and repeatable preparation steps | A required change to assembly sequencing can be major rework. A missing process drawing may leave the task unknown |

## Review form

Complete one header and six dimension rows. Attach a marked view or precise source locator for each observation.

| Header field | Entry |
|---|---|
| Packet and revision | Packet ID, packet hash, rubric version, scope and task IDs |
| Reviewer and session | Anonymous reviewer ID, date, session, minutes, conflict or recognition declaration |
| Evidence inventory | Views and document revisions received, missing evidence |
| Review completion | Complete or incomplete, signed record identifier |

| Dimension | Score | Rule or task ID | Object, view and location | Observation and practical consequence | Required change | Blocker or uncertainty |
|---|---|---|---|---|---|---|
| Mounting | | | | | | |
| Accessibility | | | | | | |
| Grouping | | | | | | |
| Wiring | | | | | | |
| Maintainability | | | | | | |
| Manufacturability | | | | | | |

## Disagreement and analysis

Lock the original forms before comparison. Refer every blocker dispute, mandatory unknown, applicability disagreement, score gap of two or more, or conflict with automated validation to a third independent blinded reviewer. Obtain an independent rating before showing competing rationales. Resolve against the cited evidence with a recorded disposition and source revision. Preserve initial scores, third assessment and adjudication separately. Leave unresolved cases unknown. An apparent validator defect triggers a documented investigation across all affected arms. Do not selectively repair one output or silently change frozen rules.

Report dimension-specific distributions, paired family differences in blocked and rework rates, reviewed and non-delivered denominators, U and NA counts, exact agreement and ordinal agreement using weighted kappa for a fixed reviewer pair or ordinal Krippendorff alpha for a rotating panel. State the weighting, exclusions and uncertainty, using family resampling where adequate. Report undefined agreement when ratings lack variation. Show pre-adjudication agreement and adjudicated findings separately. Do not aggregate ordinal scores into a compensating total. A confirmed mandatory blocker or unresolved mandatory question precludes an acceptance claim. Publish only authorized anonymized summaries. [Dataset release guidance](PDM_BENCHMARK_DATASET_SPEC.md)
