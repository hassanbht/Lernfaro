"""Collection-level Reading progress, derived from per-material positions.

A reading position is stored per material, because a locator only means
something inside one document: page 7 of one PDF is not page 7 of another. The
learning hub lists collections, so a collection needs a single figure — but the
materials inside one are not interchangeable. Two thirds of a ten-page paper
and two thirds of a three-hundred-page book are not the same amount of reading,
so averaging the percentages would let a short document speak for a long one.

What can be added across materials is units. The figure here is therefore
``units read / units the collection holds``, weighting every material by its own
length. Nothing is stored: it is a projection of the same position records the
library shows per row, so the hub and the library cannot report different
numbers for the same material.

Two states are deliberately *not* a percentage:

* nothing in the collection has been opened — an unread book is not a book read
  0% of the way through, and a ring at zero would say it was;
* no material has a known length yet (all queued/processing, or extracted
  content missing) — there is nothing truthful to divide by.

Both answer ``percent: None``. The counts travel with it so a caller can still
say how many materials the collection holds and how many have been opened.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True, slots=True)
class MaterialReadingFact:
    """One material's contribution, as the reader's own records describe it.

    ``unit_count`` is 0 whenever the length is not known — still processing, a
    failed ingest, or a manifest that is gone. Such a material cannot be read
    yet, so it contributes neither to the units read nor to the units held: it
    would otherwise dilute a collection of finished documents towards zero.
    """

    material_id: str
    unit_count: int = 0
    furthest_percentage: float | None = None
    furthest_locator: int | None = None
    updated_at: float | None = None

    @property
    def measurable(self) -> bool:
        return self.unit_count > 0

    @property
    def opened(self) -> bool:
        return self.furthest_percentage is not None


def units_read(fact: MaterialReadingFact) -> int:
    """Whole units behind the furthest position, clamped to the material.

    A stored percentage comes from the client's own viewport, so it can round
    past the last page or be reported by an older build as a fraction outside
    the range. Clamping keeps one bad row from pushing a collection over 100%.
    """

    if not fact.measurable or fact.furthest_percentage is None:
        return 0
    share = min(1.0, max(0.0, float(fact.furthest_percentage)))
    return min(fact.unit_count, int(round(share * fact.unit_count)))


def workspace_reading_progress(facts: Iterable[MaterialReadingFact]) -> dict[str, Any]:
    """The collection's own progress, plus the counts that qualify it."""

    rows = list(facts)
    measurable = [row for row in rows if row.measurable]
    opened = [row for row in measurable if row.opened]
    unit_count = sum(row.unit_count for row in measurable)
    read = sum(units_read(row) for row in opened)
    percent = None
    if opened and unit_count > 0:
        percent = round(min(1.0, read / unit_count), 4)
    return {
        "percent": percent,
        "units_read": read,
        "unit_count": unit_count,
        "materials_opened": len(opened),
        # Materials whose length is known, whether or not they were opened.
        "materials_ready": len(measurable),
        "last_read_at": (
            max(float(row.updated_at or 0.0) for row in opened) or None if opened else None
        ),
    }


__all__ = ["MaterialReadingFact", "units_read", "workspace_reading_progress"]
