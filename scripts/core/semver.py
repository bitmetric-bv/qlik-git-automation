"""semver.py – versiebepaling volgens SemVer (plan v4, B.6; vervangt ADR-0003).

De bump volgt het zwaarste wijzigingstype in de release: breaking -> MAJOR, feat -> MINOR,
al het andere -> PATCH. Een hotfix is begrensd op PATCH.
"""

from __future__ import annotations

import re

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
KINDS = ("patch", "minor", "major")          # oplopend in zwaarte


class HotfixScopeError(ValueError):
    """Een hotfix bevat een wijziging die meer dan PATCH vraagt (feat of breaking)."""


def parse_version(version: str) -> tuple[int, int, int]:
    match = VERSION_RE.match(version.strip())
    if not match:
        raise ValueError(f"Ongeldig versieformaat: '{version}'. Verwacht: vX.Y.Z")
    return tuple(int(g) for g in match.groups())  # type: ignore[return-value]


def bump_version(version: str, kind: str = "patch") -> str:
    """Verhoog ``version`` met ``kind`` (patch, minor of major)."""
    major, minor, patch = parse_version(version)
    if kind == "major":
        return f"v{major + 1}.0.0"
    if kind == "minor":
        return f"v{major}.{minor + 1}.0"
    if kind == "patch":
        return f"v{major}.{minor}.{patch + 1}"
    raise ValueError(f"Onbekend bump-type: '{kind}'")


def max_kind(kinds) -> str | None:
    """Zwaarste van een reeks bump-types, of None bij een lege reeks."""
    kinds = [k for k in kinds if k]
    return max(kinds, key=KINDS.index) if kinds else None


def next_version(base_tag: str | None, kind: str, cap: str | None = None) -> str:
    """Volgende versie vanaf ``base_tag`` (None telt als de baseline v0.0.0).

    ``cap="patch"`` (hotfix): een zwaarder type geeft HotfixScopeError in plaats van een bump.
    """
    if cap and KINDS.index(kind) > KINDS.index(cap):
        raise HotfixScopeError(
            f"Een hotfix mag alleen {cap}-wijzigingen bevatten, maar bevat een {kind}-wijziging."
        )
    return bump_version(base_tag or "v0.0.0", kind)
