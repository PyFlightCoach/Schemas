import pytest

from schemas.ajson import AJson
from schemas.fcj import ManResult, Score, ScoreProperties, ScoreValues
from schemas.flightdata import NewState
from schemas.ma import MA
from schemas.sinfo import ScheduleInfo
from schemas.version import fold_versions, scoring_version


def _man(name: str, k: float, totals: dict[str, float]) -> MA:
    history = {
        version: ManResult.model_validate({"els": [], "results": [
            Score.model_validate({
                "score": ScoreValues(intra=total, inter=0.0, positioning=0.0, total=total),
                "properties": ScoreProperties(difficulty=3, truncate=False),
            })
        ]})
        for version, total in totals.items()
    }
    return MA.model_validate({
        "name": name,
        "id": 1,
        "schedule": ScheduleInfo(category="f3a", name="p25"),
        "flown": NewState.model_validate({"t": [0.0]}),
        "history": history,
        "mdef": {"info": {"k": k}},
    })


@pytest.mark.parametrize(
    "version, expected",
    [
        ("1.0.0", "1.0.0"),
        ("1.0.0.post1", "1.0.0"),
        ("1.0.0.post12", "1.0.0"),
        ("1.0.0+local.2", "1.0.0"),
        ("1.0.0.post2+abc", "1.0.0"),
        ("1.1.0rc1.post1", "1.1.0rc1"),
        ("1.0.0dev0", "1.0.0dev0"),
        ("1.0.0.post1.dev3", "1.0.0.dev3"),
        ("v1.0.0", "v1.0.0"),
        ("not a version", "not a version"),
    ],
)
def test_scoring_version_drops_post_and_local_segments(version, expected):
    assert scoring_version(version) == expected


def test_fold_keeps_the_release_entry_over_post_releases():
    assert fold_versions({"1.0.0.post2": "b", "1.0.0": "a", "1.0.0.post1": "c"}) == {"1.0.0": "a"}


def test_fold_takes_the_latest_post_release_when_the_release_is_absent():
    assert fold_versions({"0.9.0": "x", "1.0.0.post2": "b", "1.0.0.post10": "c", "1.0.0.post1": "a"}) == {
        "0.9.0": "x",
        "1.0.0": "c",
    }


def test_manoeuvre_history_loads_post_release_results_under_the_release():
    ajs = AJson.model_validate({"isComp": False, "mans": [_man("M", 2, {"0.9.0": 6, "1.0.0.post1": 8})]})
    assert sorted(ajs.mans[0].history) == ["0.9.0", "1.0.0"]
    assert ajs.all_valid_versions().count("1.0.0") == 1
    assert ajs.mans[0].history["1.0.0"].results[0].score.total == 8
    roundtrip = AJson.model_validate_json(ajs.model_dump_json())
    assert sorted(roundtrip.mans[0].history) == ["0.9.0", "1.0.0"]
