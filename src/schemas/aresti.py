from typing import Any, Literal

from pydantic import Field, model_validator

from schemas.maninfo import ManInfo, SequencePosition, sequence_position
from schemas.positioning import Height

from .base import CustomBaseModel as BaseModel


class PE(BaseModel):
    kind: Literal["line", "roll", "loop", "snap", "spin", "stallturn", "tailslide"]
    args: list[Any]
    kwargs: dict[str, Any]
    centred: bool = False
    # One end of the figure's centre pair: the figure is centred at the midpoint of the
    # middles of the two elements marked with it. A figure has none or exactly two.
    centre_pair: bool = False
    # Where along the element the centred or centre_pair mark applies: 0 is its start, 1 its
    # end, by path length when the element builds several (a rolling loop's pieces). An
    # element that rotates is located by its roll or track angle at this point.
    centre_fraction: float = Field(default=0.5, ge=0, le=1)

    @staticmethod
    def build(
        kind: str, args: list, kwargs: dict, centred: bool = False, centre_pair: bool = False,
        centre_fraction: float = 0.5,
    ):
        return PE(
            kind=kind, args=args, kwargs=kwargs, centred=centred, centre_pair=centre_pair,
            centre_fraction=centre_fraction,
        )

    def __str__(self):
        pe = f"{self.kind}({','.join(self.args)}, {','.join([f'{k}={v}' for k, v in self.kwargs.items()])})"
        fraction = "" if self.centre_fraction == 0.5 else f", {self.centre_fraction}"
        if self.centred:
            pe = f"centred({pe}{fraction})"
        if self.centre_pair:
            pe = f"centre_pair({pe}{fraction})"
        return pe


def line(*args, **kwargs):
    return PE.build("line", args, kwargs)


def roll(*args, **kwargs):
    return PE.build("roll", args, kwargs)


def loop(*args, **kwargs):
    return PE.build("loop", args, kwargs)


def snap(*args, **kwargs):
    return PE.build("snap", args, kwargs)


def spin(*args, **kwargs):
    return PE.build("spin", args, kwargs)


def stallturn(*args, **kwargs):
    return PE.build("stallturn", args, kwargs)


def tailslide(*args, **kwargs):
    return PE.build("tailslide", args, kwargs)


def centred(_pe: PE, fraction: float = 0.5) -> PE:
    """Mark the element as centred, at fraction along it (see PE.centre_fraction)."""
    return PE(**(dict(_pe) | dict(centred=True, centre_fraction=fraction)))


def centre_pair(_pe: PE, fraction: float = 0.5) -> PE:
    """Mark the element as one end of the figure's centre pair (see PE.centre_pair), at
    fraction along it (see PE.centre_fraction)."""
    return PE(**(dict(_pe) | dict(centre_pair=True, centre_fraction=fraction)))


class NewComparison(BaseModel):
    """A comparison parameter that the rules do not define, added to one figure.

    It is judged like the existing comparison parameter named by ``like``, whose criteria,
    unit and visibility it copies, with ``value`` as its default.
    """

    value: float
    like: str


class HeightPair(BaseModel):
    """One (entry, exit) height pair a figure can be flown with, and the sizes that achieve it."""

    entry: Height
    exit: Height
    awkward: bool = False  # feasible but silly: the client warns when it is chosen
    cost: float = 0.0  # soft cost above the figure's cheapest pair
    values: dict[str, float] = {}  # layout variable keys ("ndmps.loop_radius", "pe.3.length") -> value
    combination: dict[str, int] = {}  # ndmps Combination name -> option index, where not the first
    out_of_box: float = 0.0  # worst wall breach in the rule's wall unit (degrees for F3A); 0 inside the box


class HeightsSource(BaseModel):
    """What a figure's ``heights`` were derived from (figure boundary heights, provenance).

    Both strings are opaque and produced by ``flightanalysis.layout.heights``. A stored set is
    used only while both still match: ``figure`` is a fingerprint of the figure's shape that
    ignores its sizes (applying a pair's ``values`` or its ``combination`` keeps it), and
    ``deriver`` names the derivation and the layout settings it ran with.
    """

    figure: str
    deriver: str


class Figure(BaseModel):
    info: ManInfo
    elements: list[PE | int]
    # A value for a rule parameter, a combination's options (list), or a new comparison parameter.
    ndmps: dict[str, float | int | list | NewComparison]
    relax_back: bool = False
    builder_options: dict[str, str] = {}
    # Feasible (entry, exit) pairs, cheapest first; None: not derived.
    heights: list[HeightPair] | None = None
    # What ``heights`` were derived from; None: unknown, and the stored pairs are not used.
    heights_source: HeightsSource | None = None
    # What this figure is called among the figures of an Option, e.g. "pulled" or "pushed";
    # None outside an Option, or when unnamed. It does not change the figure that is built.
    option_name: str | None = None

    @model_validator(mode="after")
    def _centre_pair_count(self) -> "Figure":
        count = sum(1 for el in self.elements if isinstance(el, PE) and el.centre_pair)
        if count not in (0, 2):
            raise ValueError(f"a figure needs none or exactly two centre_pair elements, not {count}")
        return self

    def at_position(self, position: SequencePosition | None) -> "Figure":
        """A copy of the figure placed at ``position`` in its sequence."""
        return self.model_copy(
            update={"info": self.info.model_copy(update={"sequence_position": position})}
        )


def figure(
    info: ManInfo,
    elements: list[PE],
    relax_back: bool = False,
    options: dict = {},
    **kwargs,
) -> Figure:
    return Figure(
        info=info,
        elements=elements,
        ndmps=kwargs,
        relax_back=relax_back,
        builder_options=options,
    )


class Option(BaseModel):
    figures: list[Figure]

    @property
    def info(self):
        return self.figures[0].info

    @property
    def builder_options(self):
        return self.figures[0].builder_options

    def at_position(self, position: SequencePosition | None) -> "Option":
        """A copy of the option with every figure placed at ``position`` in its sequence."""
        return Option(figures=[f.at_position(position) for f in self.figures])


def option(figures: list[Figure]) -> Option:
    return Option(figures=figures)


def parse_figure(data: dict) -> Figure | Option:
    """Validate a stored Aresti payload, which is an Option when it holds ``figures``.

    The database stores a manoeuvre with combination options as ``{"figures": [...]}``
    rather than as a single figure.
    """
    return Option.model_validate(data) if "figures" in data else Figure.model_validate(data)


class Sequence(BaseModel):
    name: str
    rules: str
    figures: list[Figure | Option]
    options: dict[str, str] = {}

    def __getitem__(self, name_or_id: str | int):
        if isinstance(name_or_id, int):
            return self.figures[name_or_id]
        else:
            for fig in self.figures:
                if fig.info.short_name == name_or_id:
                    return fig
        raise KeyError(f"Figure {name_or_id} not found in sequence {self.name}")

    def positioned(self) -> "Sequence":
        """A copy with each figure's ``info.sequence_position`` set from its place in
        the sequence (the sequence is authoritative over any stored position)."""
        n = len(self.figures)
        return self.model_copy(
            update={
                "figures": [
                    f.at_position(sequence_position(i, n))
                    for i, f in enumerate(self.figures)
                ]
            }
        )

    @property
    def k_factors(self) -> dict[str, float]:
        return {fig.info.short_name: fig.info.k for fig in self.figures}

    @property
    def builder_options(self) -> dict[str, str]:
        return self.figures[0].builder_options


def sequence(name: str, rules: str, figures: list[Figure | Option], options:  dict[str, str] = {}) -> Sequence:
    return Sequence(name=name, rules=rules, figures=figures, options=options)