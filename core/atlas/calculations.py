"""Source-independent atlas comparisons using precisely normalized values."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext


@dataclass(frozen=True)
class Position:
    crop: str
    value: Decimal
    rank: int


@dataclass(frozen=True)
class Ranking:
    expected: int
    known: int
    positions: tuple[Position, ...]
    leaders: tuple[Position, ...]

    @property
    def complete(self) -> bool:
        return self.expected > 0 and self.known == self.expected

    @property
    def state(self) -> str:
        if not self.expected:
            return "not_applicable"
        if not self.known:
            return "missing"
        if not self.positions:
            return "zero" if self.complete else "partial"
        return "complete" if self.complete else "partial"


def rank_crops(
    expected: Iterable[str],
    values: Mapping[str, Decimal | None],
    limit: int = 5,
    labels: Mapping[str, str] | None = None,
) -> Ranking:
    """Rank known positives, preserving ties and the full expected denominator.

    Missing observations and explicit zero have different meanings.
    Crops that do not belong to the approved set cannot enter either the
    rank or its denominator. A shared fifth place may produce more than
    five results.
    """
    if limit < 1:
        raise ValueError("The ranking limit must be positive.")
    expected_crops = frozenset(expected)
    observed = {crop: values.get(crop) for crop in expected_crops}
    known = {crop: value for crop, value in observed.items() if value is not None}
    if any(not value.is_finite() or value < 0 for value in known.values()):
        raise ValueError("Ranking values must be finite and non-negative.")
    labels = labels or {}
    positive = sorted(
        ((crop, value) for crop, value in known.items() if value > 0),
        key=lambda item: (-item[1], labels.get(item[0], item[0]).casefold(), item[0]),
    )
    positions = []
    previous_value = None
    rank = 0
    for index, (crop, value) in enumerate(positive, start=1):
        if value != previous_value:
            rank = index
        if rank > limit:
            break
        positions.append(Position(crop, value, rank))
        previous_value = value
    leaders = tuple(position for position in positions if position.rank == 1)
    return Ranking(len(expected_crops), len(known), tuple(positions), leaders)


def logarithmic_breaks(values: Iterable[Decimal | None], classes: int = 5) -> tuple[Decimal, ...]:
    """Return positive upper bounds for a fixed logarithmic magnitude scale.

    Compute once across the published interval and mapped territories;
    callers retain explicit zero and missing states outside the positive
    classes.
    """
    if classes < 1:
        raise ValueError("The number of scale classes must be positive.")
    minimum = maximum = None
    for value in values:
        if value is None:
            continue
        if not value.is_finite() or value < 0:
            raise ValueError("Scale values must be finite and non-negative.")
        if value == 0:
            continue
        minimum = value if minimum is None else min(minimum, value)
        maximum = value if maximum is None else max(maximum, value)
    if minimum is None:
        return ()
    if minimum == maximum:
        return (maximum,)
    with localcontext() as context:
        context.prec = 40
        minimum_log = minimum.ln()
        interval = (maximum.ln() - minimum_log) / classes
        return tuple((minimum_log + interval * index).exp() for index in range(1, classes)) + (maximum,)


def positive_class(value: Decimal | None, bounds: tuple[Decimal, ...]) -> int | None:
    """Return a one-based positive class; zero and missing use separate
    states."""
    if value is None or value == 0:
        return None
    if not value.is_finite() or value < 0:
        raise ValueError("Scale values must be finite and non-negative.")
    for index, bound in enumerate(bounds, start=1):
        if value <= bound:
            return index
    raise ValueError("Positive value falls outside the published scale.")
