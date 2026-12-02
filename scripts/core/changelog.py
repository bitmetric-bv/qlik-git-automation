"""changelog.py – deterministische changelog uit de regels van PR/MR's (plan v4, B.2 en B.6).

De regels komen uit de sectie ``## Changelog`` van de PR/MR-beschrijving (in de merge-commit), met
terugval op de titel. Conventional-Commit prefixes bepalen de kop in de changelog (het versienummer telt altijd +1, zie semver.py); het pending-blok
in ``CHANGELOG.md`` wordt telkens volledig opnieuw berekend, dus een herhaalde run is idempotent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import semver
from .gitutil import Commit

CHANGELOG_HEADER = (
    "# Changelog\n\n"
    "Alle wijzigingen aan dit project worden hier bijgehouden.\n\n"
)

_CC_RE = re.compile(r"^(?P<type>\w+)(?:\([^)]*\))?(?P<bang>!)?:\s*(?P<desc>.+)$")


def filter_meaningful_commits(
    commits: list[Commit],
    skip_patterns: list[str],
    extra_markers: list[str] | None = None,
    bot_name: str | None = None,
) -> list[Commit]:
    """Laat housekeeping-commits weg uit changelog/mutaties.

    Sluit commits uit waarvan het onderwerp een ``skip_patterns``- of
    ``extra_markers``-tekst bevat (bijv. Gitoqlok-housekeeping of de
    ``[skip release]``-marker), of die door de release-bot zijn gemaakt.
    """
    markers = list(extra_markers or [])
    result: list[Commit] = []
    for c in commits:
        if bot_name and c.author == bot_name:
            continue
        if any(m and m in c.subject for m in markers):
            continue
        if any(p and p in c.subject for p in skip_patterns):
            continue
        result.append(c)
    return result


# ══════════════════════════════════════════════
# Plan v4 (B.2, B.6): regels uit de PR/MR-beschrijving, bump per type, pending-blok
# ══════════════════════════════════════════════

@dataclass(frozen=True)
class Line:
    type: str            # feat, fix, perf, revert, een technisch type, of "overig"
    text: str
    breaking: bool = False


TECH_TYPES = frozenset({"refactor", "docs", "style", "test", "build", "ci", "chore"})
_USER_TYPES = ("feat", "fix", "perf", "revert")
HEAD_BREAKING = "⚠ Niet-compatibel"
HEAD_TECH = "Technisch"
_HEADINGS = {
    "breaking": HEAD_BREAKING,
    "feat": "Toegevoegd",
    "fix": "Opgelost",
    "perf": "Gewijzigd",
    "revert": "Teruggedraaid",
    "overig": "Overig",
}
_ORDER = ["breaking", "feat", "fix", "perf", "revert", "overig"]
TECH_ONLY_LINE = "Technisch onderhoud, geen functionele wijzigingen"

_SUFFIX_RE = re.compile(r"\s+\(#\d+\)$")                 # GitHub plakt " (#N)" achter de merge-titel
_MERGE_RE = re.compile(r"^Merge (pull request|branch)\b", re.IGNORECASE)
_SECTION_RE = re.compile(r"^##\s+Changelog\s*$", re.IGNORECASE | re.MULTILINE)
_NEXT_H2_RE = re.compile(r"^##\s", re.MULTILINE)
_BREAKING_RE = re.compile(r"^BREAKING[ -]CHANGE:\s*(?P<desc>.+)$")


def _section_bullets(body: str) -> list[str]:
    """De opsommingsregels onder ``## Changelog`` in een commit-body."""
    m = _SECTION_RE.search(body or "")
    if not m:
        return []
    rest = body[m.end():]
    nxt = _NEXT_H2_RE.search(rest)
    if nxt:
        rest = rest[:nxt.start()]
    out = []
    for line in rest.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")) and s[2:].strip():
            out.append(s[2:].strip())
    return out


def _effective_subject(c: Commit) -> str:
    """Het onderwerp zonder GitHub-suffix; bij een standaard merge-bericht de PR/MR-titel uit de body."""
    subject = c.subject
    if _MERGE_RE.match(subject):
        for line in c.body.splitlines():
            s = line.strip()
            if s and not s.startswith(("See merge request", "## ")):
                subject = s
                break
        else:
            return ""                                      # geen informatie in een kaal merge-bericht
    return _SUFFIX_RE.sub("", subject).strip()


def parse_line(text: str) -> Line:
    text = text.strip()
    m = _BREAKING_RE.match(text)
    if m:
        return Line("feat", m.group("desc").strip(), True)
    m = _CC_RE.match(text)
    if not m:
        return Line("overig", text)
    ctype = m.group("type").lower()
    if ctype not in _USER_TYPES and ctype not in TECH_TYPES:
        return Line("overig", text)                        # onbekend prefix: behoud de volledige tekst
    return Line(ctype, m.group("desc").strip(), bool(m.group("bang")))


def changelog_lines(c: Commit) -> list[Line]:
    """Regels onder ``## Changelog``; zonder (of met een lege) sectie het onderwerp."""
    texts = _section_bullets(c.body) or [s for s in [_effective_subject(c)] if s]
    return [parse_line(t) for t in texts]


def bump_kind(lines: list[Line]) -> str | None:
    """Zwaarste type (major bij breaking, minor bij feat, anders patch); None zonder regels. Bepaalt alleen
    de hotfix-grens, niet het versienummer."""
    if not lines:
        return None
    if any(l.breaking for l in lines):
        return "major"
    if any(l.type == "feat" for l in lines):
        return "minor"
    return "patch"


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def format_entry(version: str, date: str, authors: list[str], lines: list[Line]) -> str:
    """Markdown-entry (Nederlandse koppen). Technische regels staan onder een eigen kop en komen
    niet in het Changelog-tabblad."""
    groups: dict[str, list[str]] = {k: [] for k in _ORDER}
    tech: list[str] = []
    for l in lines:
        if l.breaking:
            groups["breaking"].append(l.text)
        elif l.type in TECH_TYPES:
            tech.append(l.text)
        else:
            groups[l.type if l.type in groups else "overig"].append(l.text)
    if tech and not any(groups.values()):
        groups["overig"].append(TECH_ONLY_LINE)

    out = [f"## [{version}] - {date}"]
    if authors:
        out += ["", f"*Door: {', '.join(_dedupe(authors))}*"]
    for key in _ORDER:
        if groups[key]:
            out += ["", f"### {_HEADINGS[key]}", *[f"- {t}" for t in _dedupe(groups[key])]]
    if tech:
        out += ["", f"### {HEAD_TECH}", *[f"- {t}" for t in _dedupe(tech)]]
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class Entry:
    version: str
    date: str
    authors: tuple[str, ...]
    user_lines: tuple[str, ...]     # gebruikersgericht: alles behalve "Technisch"
    raw: str


_ENTRY_RE = re.compile(
    r"^## \[(v\d+\.\d+\.\d+)\] - ([^\n]*)\n(.*?)(?=^## \[|\Z)", re.MULTILINE | re.DOTALL
)
_AUTHORS_RE = re.compile(r"^\*Door: (.+)\*\s*$", re.MULTILINE)


def parse_entries(changelog_md: str) -> list[Entry]:
    entries = []
    for m in _ENTRY_RE.finditer(changelog_md or ""):
        body = m.group(3)
        authors = tuple(a.strip() for a in _AUTHORS_RE.search(body).group(1).split(",")) if _AUTHORS_RE.search(body) else ()
        user_lines: list[str] = []
        heading = ""
        for line in body.splitlines():
            if line.startswith("### "):
                heading = line[4:].strip()
            elif line.startswith("- ") and heading != HEAD_TECH:
                prefix = "BREAKING: " if heading == HEAD_BREAKING else ""
                user_lines.append(prefix + line[2:].strip())
        entries.append(Entry(m.group(1), m.group(2).strip(), authors, tuple(user_lines), m.group(0).strip() + "\n"))
    return entries


def replace_pending(current: str, base_tag: str | None, entry: str | None) -> str:
    """Vervang het pending-blok: alle entries boven de nieuwste vrijgegeven versie (``base_tag``).

    Idempotent: dezelfde invoer geeft dezelfde tekst. Een verouderd pending-blok (bijvoorbeeld
    een patch die inmiddels een minor is) verdwijnt volledig. ``entry=None`` wist het pending-blok.
    """
    base = semver.parse_version(base_tag or "v0.0.0")
    first = _ENTRY_RE.search(current or "")
    header = (current[:first.start()] if first else (current or "")).rstrip()
    if not header:
        header = CHANGELOG_HEADER.rstrip()
    released = [e.raw for e in parse_entries(current) if semver.parse_version(e.version) <= base]
    blocks = ([entry.strip() + "\n"] if entry else []) + released
    return header + "\n" + ("\n" + "\n".join(blocks) if blocks else "")
