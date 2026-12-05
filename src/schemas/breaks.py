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
    disqualifies: bool = False
    """The break disqualifies the sequence: its total is 0 (CIVA glider)."""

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


class BreakRules(BaseModel):
    """What a rule set says about breaks, from the ``[breaks]`` table of its ``builder.toml``
    (Tuning). Every field is given there, so that nothing is left to a default.

    The uploader proposes the cause and penalty of a break from these, and the contest director
    can change them. A penalty is for a break caused by the pilot's own flying: causes in
    ``excused_causes`` carry none.
    """

    allowed: bool
    """False: the rules have no break procedure. The break is still recorded."""
    disqualifies: bool
    """A break caused by the pilot disqualifies the sequence (total 0)."""
    interrupted_figure: Literal["zero_and_refly", "rescore", "zero"]
    """``zero_and_refly``: scores 0 and is flown again unjudged. ``rescore``: judging may resume
    with it. ``zero``: scores 0 and judging resumes with the next figure."""
    resume_before: int = Field(ge=0)
    """How many figures before the interrupted one judging may resume with."""
    resume_after: int = Field(ge=0)
    """How many figures after the interrupted one judging may resume with."""
    restart_as_sequence_start: bool
    """The figure after a break is judged as the first of a sequence, and the one before it as
    the last."""
    excused_causes: list[BreakCause]
    free_breaks: int = Field(ge=0)
    """Interruptions with a cause in ``free_causes`` that carry no penalty."""
    free_causes: list[BreakCause]
    time_limit: float | None = None
    """Flying time for the sequence, minutes."""
    penalties: dict[BreakKind, dict[str, float]]
    """Points off the sequence total by break kind and class (lower case, ``default`` for any
    class). A kind that is not listed has no penalty."""


def penalty_total(breaks: Iterable[SequenceBreak]) -> float:
    """The points the breaks of a sequence take off its total:
    ``score = sum(k * figure) + presentation * presentation_k - penalty``."""
    return float(sum(b.penalty for b in breaks))
