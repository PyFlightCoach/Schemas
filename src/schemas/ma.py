from __future__ import annotations

from typing import Literal

import pandas as pd
from packaging.version import Version
from pydantic import Field, field_validator, model_validator

from schemas.fcj import ManResult, ScoreProperties
from schemas.flightdata import LabelGroups, LegacyState, NewState
from schemas.positioning import Heading
from schemas.sinfo import ScheduleInfo
from schemas.version import fold_versions

from .base import CustomBaseModel as BaseModel

type FAVersion = Literal["All", "Latest"] | str
type FigureStatus = Literal["flown", "zero", "pending"]
type ZeroReason = Literal["aborted", "omitted", "not_continued"]


class MA(BaseModel):
    name: str
    id: int
    schedule: ScheduleInfo
    schedule_direction: Heading | None = None
    flown: NewState | LegacyState

    history: dict[str, ManResult] | None = None

    option: int | None = None
    mdef: dict | list[dict] | None = None
    manoeuvre: dict | list[dict] | None = None
    template: NewState | LegacyState | None = None
    templates: dict[str, NewState | LegacyState] | None = None
    corrected: dict | None = None
    corrected_template: NewState | LegacyState | None = None
    scores: dict | None = None
    turbulence: dict | None = None
    """The analysis server's gust structure sums for this figure (FlightData
    ``TurbulenceSums.to_dict``). The flight's turbulence is worked out from the sum of its
    figures' sums, so they are kept with the figure."""

    status: FigureStatus = "flown"
    """``flown``: judged from its own samples. ``zero``: aborted, omitted or never flown, it
    scores 0 and is not analysed (``flown`` may keep the abandoned attempt, for viewing only).
    ``pending``: to be flown in a continuation flight, it has no score yet."""
    zero_reason: ZeroReason | None = None
    part: int = Field(default=0, ge=0)
    """Index into ``AJson.parts`` of the recording this figure's samples come from."""

    @model_validator(mode="after")
    def _check_zero_reason(self):
        if self.zero_reason is not None and self.status != "zero":
            raise ValueError(f"zero_reason given for a {self.status} figure")
        return self

    @field_validator("history", mode="before")
    @classmethod
    def _fold_post_release_versions(cls, v):
        """History is keyed by scoring version: a result stored under a post release
        (``1.0.0.post1``) loads under its release (``1.0.0``)."""
        return fold_versions(v) if isinstance(v, dict) else v

    @field_validator("schedule_direction", mode="before")
    @classmethod
    def _check_schedule_direction(cls, v):
        """The schedule direction is the heading of the first upwind or downwind
        manoeuvre, stored by name ("LTOR" or "RTOL"). Empty and "Infer" mean the
        direction is inferred per manoeuvre, so they load as None."""
        if v is None or v in ("", "Infer"):
            return None
        if isinstance(v, Heading):
            v = v.name
        if v not in ("LTOR", "RTOL"):
            raise ValueError(f"Invalid schedule_direction: {v!r}")
        return Heading[v]

    @property
    def k(self) -> float:
        if isinstance(self.mdef, dict):
            return self.mdef["info"]["k"]
        elif isinstance(self.mdef, list) and len(self.mdef) > 0:
            return self.mdef[0]["info"]["k"]
        else:
            raise ValueError("No k factor available")

    @property
    def latest_version(self):
        versions = list(self.history.keys())

        def check_version(v):
            try:
                Version(v)
                return True
            except Exception as e:
                return False

        versions = [v for v in versions if check_version(v)]

        return max(versions, key=Version) if len(versions) else None

    def __str__(self):

        scores = {
            k: v.get_score(ScoreProperties(difficulty=3, truncate=False)).total
            for k, v in self.history.items()
        }
        scores = ",".join([f"{k}: {v:.2f}" for k, v in scores.items()])
        return f"MA({self.name}, {'Full' if self.mdef else 'Basic'}, {scores})"

    def __repr__(self):
        return str(self)

    def basic(self, mdef: dict | list[dict] | None = None) -> MA:
        return MA(
            name=self.name,
            id=self.id,
            schedule=self.schedule,
            schedule_direction=self.schedule_direction,
            flown=self.flown,
            history=self.history,
            option=self.option,
            mdef=mdef,
            turbulence=self.turbulence,
            status=self.status,
            zero_reason=self.zero_reason,
            part=self.part,
        )

    def k_factored_score(
        self, props: ScoreProperties = None, version: FAVersion = "All"
    ) -> pd.Series | float:
        if version in self.history:
            return self.history[version].get_score(props).total * self.k
        elif version == "Latest":
            return (
                self.history[self.latest_version].get_score(props).total
                * self.k
            )
        else:
            return (
                pd.Series(
                    {k: v.get_score(props).total for k, v in self.history.items()}
                )
                * self.k
            )

    def splits_from_version(self, version: str) -> LegacyState | NewState | None:
        assert version in self.history or version.lower() == "latest", (
            f"Version {version} not found in history"
        )

        if version.lower() == "latest":
            version = self.latest_version

        els = self.history[version].els

        if isinstance(self.flown, LegacyState) or self.flown.data is not None:
            df = self.flown.df()

            for el in els:
                df.loc[
                    (df.t >= el.start) & (df.t <= el.stop),
                    "element",
                ] = el.name

            data = LegacyState.parse_df(df)
        else:
            data = None

        if isinstance(self.flown, NewState):
            labels = LabelGroups.model_validate(
                {"element": self.history[version].label_group()}
            )

            return self.flown.model_copy(
                update={
                    "labels": labels,
                    "data": data,
                }
            )

        return data

    @property
    def score(self):
        return self.history[self.latest_version].get_score()

    def simplify_history(self):
        """Tidy up the analysis version naming"""
        vnames = [v.removeprefix("v") for v in self.history]
        vnames_old = vnames[::-1]
        vnids = [
            len(vnames) - vnames_old.index(vn) - 1
            for vn in list(pd.Series(vnames).unique())
        ]
        return self.model_copy(
            update={
                "history": {vnames[i]: list(self.history.values())[i] for i in vnids}
            }
        )

    def rename_version(self, old_v: str, new_v: str):
        if self.history and old_v in self.history:
            new_history = self.history.copy()
            del new_history[old_v]
            new_history[new_v] = self.history[old_v]
            return self.model_copy(update={"history": new_history})
        else:
            return self

    #        vids = [vnames.rindex(vn) for vn in set(vnames)]

    def summarise_dgs(
        self, group: Literal["intra", "inter", "positioning", "all"] = "all"
    ):
        dfs = []
        if group == "intra" or group == "all":
            dfs.append(self.summarise_intra_dgs())
        if group == "inter" or group == "all":
            dfs.append(self.summarise_inter_dgs())
        if group == "positioning" or group == "all":
            dfs.append(self.summarise_positioning_dgs())
        return pd.concat(dfs, axis=0, ignore_index=True)

    def summarise_intra_dgs(self) -> pd.DataFrame:

        if self.scores is None:
            raise ValueError("No scores available to summarise")

        odfs = []
        if self.scores is None:
            raise ValueError("No scores available to summarise")
        if len(self.scores["intra"]["data"]) == 0:
            return pd.DataFrame()
        intra_df = summarise_results(
            self.scores["intra"]["data"],
        ).assign(
            kind="intra",
            manoeuvre=self.name,
            k=self.k,
        )

        return intra_df

    def summarise_inter_dgs(self) -> pd.DataFrame:

        if self.scores is None:
            raise ValueError("No scores available to summarise")
        if len(self.scores["inter"]["data"]) == 0:
            return pd.DataFrame()
        inter_df: pd.DataFrame = summarise_results(self.scores["inter"]["data"])
        inter_df = inter_df.assign(
            kind="inter",
            manoeuvre=self.name,
            k=self.k,
        )
        return inter_df

    def summarise_positioning_dgs(self) -> pd.DataFrame:

        if self.scores is None:
            raise ValueError("No scores available to summarise")
        if len(self.scores["positioning"]["data"]) == 0:
            return pd.DataFrame()
        positioning_df: pd.DataFrame = summarise_results(
            self.scores["positioning"]["data"]
        )
        return positioning_df.assign(
            kind="positioning",
            manoeuvre=self.name,
            k=self.k,
        )


def summarise_results(results: dict) -> pd.DataFrame:

    odfs = []
    for name, result in results.items():
        # dgs.get(name)['collectors'].keys())
        odfs.append(pd.DataFrame(summarise_result(result)).assign(downgrade=name))
    return pd.concat(odfs, axis=0, ignore_index=True)


def summarise_result(result: dict) -> pd.DataFrame:
    odata = []
    for i, v in enumerate(result["dgs"]):
        odata.append(
            {
                "kind": "positioning",
                "unit": result["measurement"]["unit"],
                "criteria": result["criteria"]["name"],
                "criteria_kind": result["criteria"]["kind"],
                "factor": result["criteria"]["lookup"]["factor"],
                "exponent": result["criteria"]["lookup"]["exponent"],
                "error": result["errors"][i],
                "dg": v,
            }
        )
    return pd.DataFrame(odata)
