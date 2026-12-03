"""The scoring version of an analysis.

Scores are stored, looked up and listed by the analysis (fatuning) version. A post
release (``1.0.0.post1``) does not change scores, so it scores under its release
(``1.0.0``): the post segment, and any local segment, are not part of the scoring
version.
"""

from __future__ import annotations

from collections.abc import Mapping

from packaging.version import InvalidVersion, Version


def scoring_version(version: str) -> str:
    """``version`` without its post and local segments; unchanged when it has neither or
    does not parse as a version."""
    try:
        v = Version(version)
    except InvalidVersion:
        return version
    if v.post is None and v.local is None:
        return version
    out = f"{v.epoch}!" if v.epoch else ""
    out += ".".join(str(p) for p in v.release)
    if v.pre is not None:
        out += f"{v.pre[0]}{v.pre[1]}"
    if v.dev is not None:
        out += f".dev{v.dev}"
    return out


def fold_versions[T](by_version: Mapping[str, T]) -> dict[str, T]:
    """Key ``by_version`` by scoring version. Where several keys share one, the entry
    already under the scoring version is kept, else the one of the latest post release."""
    chosen: dict[str, str] = {}
    for key in by_version:
        target = scoring_version(key)
        current = chosen.get(target)
        if current is None or (current != target and (key == target or Version(key) > Version(current))):
            chosen[target] = key
    return {target: by_version[key] for target, key in chosen.items()}
