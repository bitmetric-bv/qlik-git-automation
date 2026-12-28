"""semver.py – versiebepaling met rolling-digit carry (ADR-0003, hersteld).

Elke release verhoogt het laatste segment met 1; elk segment rolt over bij 9:
    v0.0.1 -> v0.0.2,  v0.0.9 -> v0.1.0,  v0.1.9 -> v0.2.0,  v0.9.9 -> v1.0.0
Het wijzigingstype (feat, fix, breaking) bepaalt de kop in de changelog, niet het versienummer.
Alleen de hotfix-grens blijft: een hotfix mag geen feat of breaking bevatten.
"""

from __future__ import annotations

import re

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
BASELINE = "v0.0.0"                          # telt als vorige versie zolang er geen tag is
KINDS = ("patch", "minor", "major")          # oplopend in zwaarte


class HotfixScopeError(ValueError):
    """Een hotfix bevat een wijziging die meer dan PATCH vraagt (feat of breaking)."""


def parse_version(version: str) -> tuple[int, int, int]:
    match = VERSION_RE.match(version.strip())
    if not match:
        raise ValueError(f"Ongeldig versieformaat: '{version}'. Verwacht: vX.Y.Z")
    return tuple(int(g) for g in match.groups())  # type: ignore[return-value]


def bump_version(version: str) -> str:
    """Verhoog met één stap; elk segment rolt over bij 9."""
    major, minor, patch = parse_version(version)
    patch += 1
    if patch > 9:
        patch, minor = 0, minor + 1
    if minor > 9:
        minor, major = 0, major + 1
    return f"v{major}.{minor}.{patch}"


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
    return bump_version(base_tag or BASELINE)
