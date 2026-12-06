"""MA keeps a figure's turbulence structure sums through validation, dumps and basic()."""

import json

from schemas import MA

SUMS = {
    "separations": [15.0, 20.0, 30.0, 40.0, 50.0],
    "lateral_sum": [1.0, 2.0, 3.0, 4.0, 5.0],
    "lateral_count": [100.0, 90.0, 80.0, 70.0, 60.0],
    "normal_sum": [1.5, 2.5, 3.5, 4.5, 5.5],
    "normal_count": [100.0, 90.0, 80.0, 70.0, 60.0],
    "steady_duration": 12.5,
}
MAN = {"name": "m", "id": 1, "schedule": {"category": "f3a", "name": "p25"}, "flown": {"t": [0.0, 0.1]}}


def test_turbulence_survives_a_round_trip_and_basic():
    man = MA.model_validate({**MAN, "turbulence": SUMS})
    again = MA.model_validate(json.loads(man.model_dump_json()))
    assert again.turbulence == SUMS
    assert man.basic().turbulence == SUMS


def test_figures_without_turbulence_dump_without_the_key():
    man = MA.model_validate(MAN)
    assert man.turbulence is None
    assert "turbulence" not in json.loads(man.model_dump_json())
