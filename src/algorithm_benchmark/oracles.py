"""Dispatch-side accounting for objective queries."""

from .ports import ObjectiveOracle


class EvaluationLimit(Exception):
    """Raised before an objective query can exceed its registered budget."""


class CountedOracle:
    def __init__(self, provider: ObjectiveOracle, limit: int):
        self._provider = provider
        self.limit = limit
        self.evaluations = 0

    @property
    def remaining(self) -> int:
        return self.limit - self.evaluations

    @property
    def provider_evaluations(self) -> int | None:
        return getattr(self._provider, "evaluations", None)

    def evaluate(self, decisions: object) -> tuple[int | float, ...]:
        if not self.remaining:
            raise EvaluationLimit
        # An authorized submission consumes a permit even if the provider fails.
        self.evaluations += 1
        return self._provider.evaluate(decisions)
