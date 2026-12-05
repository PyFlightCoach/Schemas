from __future__ import annotations

from datetime import datetime
from typing import Literal

import numpy as np
import pandas as pd
from packaging.version import InvalidVersion, Version

from schemas import fcj
from schemas.breaks import SequenceBreak, SequencePart, penalty_total
from schemas.presentation import KFactor, PresentationScore, presentation_scores
from schemas.ma import MA, FAVersion
from schemas.sinfo import ScheduleInfo
from schemas.utils.files import validate_json

from .base import CustomBaseModel as BaseModel


class AJson(BaseModel):
    origin: fcj.Origin | None = None
    isComp: bool
    sourceBin: str | None = None
    sourceFCJ: str | None = None
    bootTime: datetime | None = None
    mans: list[MA]
    breaks: list[SequenceBreak] = []
    """Stretches of flying that are not part of the sequence (see schemas.breaks)."""
    parts: list[SequencePart] = []
    """The recordings, for a sequence flown over more than one. Empty: just the one above."""

    def basic(self, mdefs: list[dict] | None = None):
        if mdefs is None:
            mdefs = [None] * len(self.mans)
        return AJson(
            origin=self.origin,
            isComp=self.isComp,
            sourceBin=self.sourceBin,
            sourceFCJ=self.sourceFCJ,
            bootTime=self.bootTime,
            mans=[m.basic(mdef) for m, mdef in zip(self.mans, mdefs)],
            breaks=self.breaks,
            parts=self.parts,
        )

    @property
    def man_names(self):
        return [m.name for m in self.mans]

    def get_man(self, id: str | int):
        """if id is an int the numbering starts from zero"""
        if isinstance(id, str):
            id = self.man_names.index(id)
        return self.mans[id]

    def __getitem__(self, id: str | int):
        return self.get_man(id)

    def __iter__(self):
        yield from self.mans

    @property
    def k_factors(self):
        # A figure that is not flown scores 0 (or nothing yet), so its K does not matter to a
        # total when the AJSON has no definition for it.
        return [0.0 if m.status != "flown" and not m.mdef else m.k for m in self]

    def schedule(self, allow_multiple=False):
        schedules = [man.schedule for man in self.mans]
        if all(s == schedules[0] for s in schedules[1:]):
            return schedules[0].fcj_to_pfc()
        else:
            if allow_multiple:
                schedules = {str(sinfo) for sinfo in schedules}
                return [ScheduleInfo.from_str(s) for s in schedules]
            else:
                return ScheduleInfo.mixed()

    def all_versions(self):
        versions = set()
        for man in self.mans:
            versions |= set((man.history or {}).keys())
        return list(versions)

    def latest_version(self):
        versions = self.all_valid_versions()
        if not versions:
            return None
        return max(versions, key=Version)

    def all_valid_versions(self):
        valid_versions = []
        for version in self.all_versions():
            try:
                Version(version)
                valid_versions.append(version)
            except InvalidVersion:
                pass
        return valid_versions

    def get_scores(
        self,
        version: FAVersion = "All",
        props: fcj.ScoreProperties = None,
        group: Literal["intra", "inter", "positioning", "total"] = "total",
        missing: Literal["raise", "zero", "nan"] = "raise",
    ) -> pd.Series:
        """The scores of `version` by figure name. A ``zero`` figure scores 0 in every version
        and a ``pending`` one is NaN (left out of sums), whatever `missing` says."""
        props = fcj.ScoreProperties() if props is None else props
        scores = {}
        for man in self.mans:
            if man.status != "flown":
                scores[man.name] = 0.0 if man.status == "zero" else np.nan
            elif man.history and version in man.history:
                score = man.history[version].get_score(props)
                if score:
                    scores[man.name] = score.__dict__[group]
            else:
                if missing == "raise":
                    raise ValueError(f"Version {version} not found in manoeuvre")
                elif missing == "zero":
                    scores[man.name] = 0
                elif missing == "nan":
                    scores[man.name] = np.nan

        return pd.Series(scores, name=version)

    def create_score_df(
        self,
        props: fcj.ScoreProperties = None,
        group="total",
        version: FAVersion | list[str] = "All",
        missing: Literal["raise", "zero", "nan"] = "raise",
    ):
        if props is None:
            props = fcj.ScoreProperties(difficulty=3, truncate=False)
        if version == "All":
            versions = self.all_valid_versions()
        elif version == "Latest":
            versions = [self.latest_version()]
        else:
            versions = version if pd.api.types.is_list_like(version) else [version]

        return pd.concat(
            [self.get_scores(ver, props, group, missing) for ver in versions], axis=1
        )

    def total_score(
        self,
        props: fcj.ScoreProperties = None,
        group: str = "total",
        version: FAVersion = "All",
        missing="raise",
    ) -> pd.Series:
        return (
            self.create_score_df(props, group, version, missing)
            .multiply(self.k_factors, axis=0)
            .sum(axis=0)
        )

    def presentation_scores(
        self, version: str, k: KFactor = None
    ) -> list[PresentationScore]:
        """The sequence-level presentation scores of `version`, empty for versions and rule sets
        without one (see schemas.presentation)."""
        return presentation_scores(self.mans, version, k)

    def penalties(self) -> float:
        """The points the sequence's breaks take off its total."""
        return penalty_total(self.breaks)

    @property
    def disqualified(self) -> bool:
        return any(b.disqualifies for b in self.breaks)

    @property
    def incomplete(self) -> bool:
        """True while a figure is still to be flown in a continuation flight."""
        return any(m.status == "pending" for m in self.mans)

    def check_version(self, version: str):
        version = version.removeprefix("v")
        return all(
            man.history is not None and version in man.history
            for man in self.mans
            if man.status == "flown"
        )

    def rename_version(self, old_v: str, new_v: str):
        return self.model_copy(
            update={"mans": [m.rename_version(old_v, new_v) for m in self.mans]}
        )

    @staticmethod
    def parse_json(json: dict | str):
        return AJson.model_validate(validate_json(json))

    @property
    def is_full(self):
        return all(ma.scores is not None for ma in self.mans if ma.status == "flown")

    def summarise_dgs(
        self, group: Literal["intra", "inter", "positioning", "all"] = "all"
    ) -> pd.DataFrame:

        return pd.concat(
            [ma.summarise_dgs(group) for ma in self.mans if ma.status == "flown"],
            axis=0,
            ignore_index=True,
        )
