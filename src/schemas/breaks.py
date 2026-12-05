"""Breaks in a sequence, and the recordings a sequence was flown over.

A break is a stretch of flying that is not part of the sequence: it runs from where judging
stopped to the start of the next figure that is judged, and anything flown in it is ignored. Every
schedule figure still appears once in the AJSON, with a status (``MA.status``): ``flown``,
``zero`` (aborted, omitted or never flown: it scores 0) or ``pending`` (to be flown in a later
flight). See docs/plans/sequence-breaks.md in the workspace.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from .base import CustomBaseModel as BaseModel

type BreakKind = Literal["interruption", "insertion", "correction", "landing", "reflight"]
type BreakCause = Literal["pilot", "safety", "weather", "traffic", "equipment", "director"]


class SequenceBreak(BaseModel):
    after: int = Field(ge=0)
    """Number (``MA.id``) of the last figure judged before the break, 0 before the first."""
    resume: int = Field(ge=1)
    """Number of the next judged figure. The figures between the two are not judged here."""
    kind: BreakKind
    cause: BreakCause
    start: float | None = None
    """Seconds since boot in the log of ``part``, None if not known."""
    stop: float | None = None
    part: int = Field(default=0, ge=0)
    """Index into ``AJson.parts`` of the recording the break is in."""
    free: bool = False
    """The rule set's free break (IAC optional break, CIVA first weather break)."""
    penalty: float = Field(default=0.0, ge=0)
    """Points off the sequence total, resolved from the rule set's tariff when recorded."""

    @model_validator(mode="after")
    def _check_order(self):
        if self.resume <= self.after:
            raise ValueError(f"A break must resume after figure {self.after}, not at {self.resume}")
        if self.start is not None and self.stop is not None and self.stop < self.start:
            raise ValueError("A break cannot stop before it starts")
        return self


class SequencePart(BaseModel):
    """One of the recordings a sequence was flown over."""

    bin_md5: str | None = None
    acrowx_id: str | None = None
    boot_time: datetime | None = None
    source: str | None = None
    """File name of the log."""


def penalty_total(breaks: Iterable[SequenceBreak]) -> float:
    """The points the breaks of a sequence take off its total:
    ``score = sum(k * figure) + presentation * presentation_k - penalty``."""
    return float(sum(b.penalty for b in breaks))
