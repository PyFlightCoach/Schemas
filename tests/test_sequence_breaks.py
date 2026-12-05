"""Breaks, figures that score zero and sequences over more than one recording."""

import numpy as np
import pytest
from pydantic import ValidationError

from schemas import MA, AJson, ScheduleInfo, SequenceBreak, SequencePart
from schemas.fcj import ManResult, Score, ScoreProperties, ScoreValues
from schemas.flightdata import NewState
from schemas.handover import apply_line_handover
from schemas.breaks import restart_positions

VERSION = "1.0.0"


def make_ma(id: int, total: float = 8.0, handover: float = 0.5, **kwargs) -> MA:
    values = ScoreValues(
        intra=10 - total, inter=0, positioning=0, total=total,
        intra_own=10 - total, handover=handover, presentation=0.5,
    )
    history = {VERSION: ManResult(els=[], results=[Score(score=values, properties=ScoreProperties())])}
    status = kwargs.get("status", "flown")
    return MA(
        name=f"m{id}",
        id=id,
        schedule=ScheduleInfo(category="imac", name="known"),
        flown=NewState(t=[]),
        **({"history": history, "mdef": {"info": {"k": 10}}} if status == "flown" else {}) | kwargs,
    )


def make_break(after: int, resume: int, penalty: float = 0.0, **kwargs) -> SequenceBreak:
    return SequenceBreak(
        after=after, resume=resume, penalty=penalty,
        **{"kind": "interruption", "cause": "pilot"} | kwargs,
    )


def intras(mans):
    return [m.history[VERSION].get_score().intra if m.history else None for m in mans]


def test_handover_stops_at_a_break():
    mans = [make_ma(1), make_ma(2), make_ma(3)]

    joined = apply_line_handover(mans, VERSION)
    broken = apply_line_handover(mans, VERSION, [make_break(1, 2)])

    assert intras(joined) == [2.0, 2.5, 2.5]
    assert intras(broken) == [2.0, 2.0, 2.5]


def test_zero_figure_passes_nothing_on_even_with_a_stale_history():
    stale = make_ma(2).model_copy(update={"status": "zero", "zero_reason": "aborted"})
    mans = [make_ma(1), stale, make_ma(3)]

    out = apply_line_handover(mans, VERSION)

    assert out[1] is stale
    assert intras(out)[2] == 2.0


def test_zero_figures_score_zero_and_pending_figures_nothing():
    ajson = AJson(
        isComp=True,
        mans=[make_ma(1), make_ma(2, status="zero", zero_reason="omitted"), make_ma(3, status="pending")],
    )

    scores = ajson.get_scores(VERSION)

    assert scores.iloc[:2].tolist() == [8.0, 0.0]
    assert np.isnan(scores.iloc[2])
    assert ajson.total_score(version=VERSION)[VERSION] == 80.0
    assert ajson.check_version(VERSION)
    assert ajson.all_versions() == [VERSION]
    assert ajson.get_scores("0.0.1", missing="nan").iloc[1] == 0.0


def test_presentation_counts_only_flown_figures():
    stale = make_ma(2).model_copy(update={"status": "zero"})

    (score,) = AJson(isComp=True, mans=[make_ma(1), stale]).presentation_scores(VERSION)

    assert score.contributions == {1: 0.5}


def test_penalties_add_up():
    ajson = AJson(isComp=True, mans=[], breaks=[make_break(1, 2, 100), make_break(3, 5, 50)])

    assert ajson.penalties() == 150.0
    assert not ajson.disqualified and not ajson.incomplete
    assert AJson(isComp=True, mans=[make_ma(1, status="pending")]).incomplete
    assert AJson(isComp=True, mans=[], breaks=[make_break(1, 2, disqualifies=True)]).disqualified
    assert AJson(isComp=True, mans=[]).penalties() == 0.0


def test_defaults_are_not_serialised():
    dumped = AJson(isComp=True, mans=[make_ma(1)]).model_dump()

    assert not {"breaks", "parts"} & dumped.keys()
    assert not {"status", "zero_reason", "part"} & dumped["mans"][0].keys()


def test_round_trip_and_basic_keep_the_break_fields():
    ajson = AJson(
        isComp=True,
        mans=[make_ma(1), make_ma(2, status="zero", zero_reason="aborted", part=1)],
        breaks=[make_break(1, 3, 100, start=10.0, stop=20.0)],
        parts=[SequencePart(bin_md5="a"), SequencePart(bin_md5="b")],
    )

    for copy in (AJson.model_validate_json(ajson.model_dump_json()), ajson.basic()):
        assert copy.breaks == ajson.breaks
        assert copy.parts == ajson.parts
        assert (copy.mans[1].status, copy.mans[1].zero_reason, copy.mans[1].part) == ("zero", "aborted", 1)


@pytest.mark.parametrize(
    "kwargs",
    [dict(after=2, resume=2), dict(after=1, resume=2, start=5.0, stop=1.0), dict(after=1, resume=2, penalty=-1)],
)
def test_bad_breaks_are_refused(kwargs):
    with pytest.raises(ValidationError):
        make_break(**kwargs)


def test_zero_reason_needs_a_zero_figure():
    with pytest.raises(ValidationError):
        make_ma(1, zero_reason="omitted")


@pytest.mark.parametrize("cause", ["weather", "traffic", "equipment", "director"])
def test_former_safety_causes_read_as_safety(cause):
    assert make_break(1, 2, cause=cause).cause == "safety"


def test_a_break_is_by_the_pilot_or_for_safety():
    assert make_break(1, 2, cause="safety").cause == "safety"
    with pytest.raises(ValidationError):
        make_break(1, 2, cause="other")



def test_restart_positions():
    assert restart_positions(5, []) == {}
    assert restart_positions(5, [make_break(2, 3)]) == {2: "last", 3: "first"}
    assert restart_positions(5, [make_break(0, 1)]) == {}
    assert restart_positions(5, [make_break(1, 3, kind="landing")]) == {1: "only", 3: "first"}
    assert restart_positions(5, [make_break(2, 3, kind="correction")]) == {}
    assert restart_positions(5, [make_break(4, 6)]) == {4: "last"}
