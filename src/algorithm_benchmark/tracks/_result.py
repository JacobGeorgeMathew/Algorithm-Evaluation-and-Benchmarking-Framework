"""Small shared conversion from one delivered decision to the existing CSM."""

from ..models.common import InlinePayload, Json, ResourcePrefix
from ..models.problem import CPM
from ..models.solution import CandidateBatch, Solution, SolutionSet
from ..ports import RunContext


def delivered(
    cpm: CPM, context: RunContext, decision: Json, position: ResourcePrefix,
    diagnostics: dict[str, Json], *, partial: bool = False, checkpoint: ResourcePrefix | None = None,
    suffix: str = "result",
) -> CandidateBatch:
    solution = Solution(
        solution_id=f"{context.run_id}-solution-{suffix}", run_id=context.run_id,
        class_ref=cpm.problem_class.ref, definition_ref=cpm.problem_definition.ref, instance_ref=cpm.instance.ref,
        decision_schema_ref=cpm.problem_definition.decision_schema_ref, decisions=InlinePayload(value=decision),
        available_at=position, reported_diagnostics=diagnostics,
    )
    group = SolutionSet(
        set_id=f"{context.run_id}-set-{suffix}", run_id=context.run_id,
        role="incumbent" if partial else "final", solution_ids=(solution.solution_id,), checkpoint=checkpoint or position,
    )
    return CandidateBatch(candidates=(solution,), sets=(group,))
