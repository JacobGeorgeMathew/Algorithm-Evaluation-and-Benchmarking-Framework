"""Dispatch-side accounting for objective queries."""

from collections.abc import Callable

from .ports import ObjectiveOracle


class EvaluationLimit(Exception):
    """Raised before an objective query can exceed its registered budget."""


class CountedOracle:
    def __init__(self, provider: ObjectiveOracle, limit: int, on_submission: Callable[[int], None] | None = None):
        self._provider = provider
        self.limit = limit
        self.evaluations = 0
        self._on_submission = on_submission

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
        if self._on_submission is not None:
            self._on_submission(self.evaluations)
        return self._provider.evaluate(decisions)
