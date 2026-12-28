"""app_description.py – de app-omschrijving in ``objects/properties.json`` (ADR-0010).

Gitoqlok bewaart de app-properties in dat bestand en zet ze bij een *Update* terug in de app. Alleen de
waarde van ``description`` op het hoogste niveau is van de CI; de rest van het bestand blijft zoals het was.
"""

from __future__ import annotations

import json
import re

from . import gitutil as g

PATH = "objects/properties.json"
_FIELD = re.compile(r'"description"\s*:\s*("(?:[^"\\]|\\.)*")')


def _parse(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RuntimeError(f"{PATH} is geen geldige JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{PATH} is geen JSON-object")
    return data


def set_description(text: str, value: str) -> str:
    """``text`` met ``value`` als omschrijving. Niet opnieuw geserialiseerd: dat zou de opmaak van Gitoqlok
    wijzigen en onnodige conflicten geven."""
    data = _parse(text)
    if data.get("description") == value:
        return text
    want = {**data, "description": value}
    new = json.dumps(value, ensure_ascii=False)
    for m in _FIELD.finditer(text):
        candidate = text[:m.start(1)] + new + text[m.end(1):]
        if json.loads(candidate) == want:         # een geneste description valt hier af
            return candidate
    return json.dumps(want, ensure_ascii=False, indent=2)


def only_description_differs(a: str, b: str) -> bool:
    try:
        return {**_parse(a), "description": ""} == {**_parse(b), "description": ""}
    except RuntimeError:
        return False


def last_known(cwd: str, ref: str = "HEAD") -> str | None:
    """De inhoud van vlak voor de verwijdering op de first-parent-lijn van ``ref``, of None.

    Een Gitoqlok-commit met app-objecten verwijdert het bestand op een branch; na een merge is het dan ook
    op ``dev`` weg."""
    sha = g._run(["log", "-1", "--first-parent", "-m", "--diff-filter=D", "--format=%H", ref, "--", PATH], cwd).strip()
    return g.show(f"{sha}^1", PATH, cwd) if sha else None
