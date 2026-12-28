"""stamp.py – de generieke stempelengine (plan v4, B.1/B.2).

Eén pure functie ``compute`` voor zowel ``dev`` als ``hotfix/*``: uit de git-toestand (basis-tag,
first-parent-range) en, voor een hotfix, de tekst van de open PR/MR volgt het pending-blok in
``CHANGELOG.md`` en het Changelog-tabblad. Dezelfde invoer geeft dezelfde uitvoer: geen
invoerwijziging betekent geen commit (idempotent).

Deze module schrijft niets zelf naar een platform. ``apply``/``commit_stamp`` werken alleen op de
werkmap; pushen, PR's en checks zijn adaptermethoden.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field

from . import app_description as ad
from . import changelog as cl
from . import gitutil as g
from . import qlik_block as qb
from . import semver

BOT_NAME = "qlik-release-bot"
BOT_EMAIL = "qlik-release-bot@users.noreply.github.com"
# Onderwerp-prefixen van commits die CI zelf maakt; ze tellen nooit als release-inhoud.
BOT_PREFIXES = ("chore(release):", "chore(sync):", "chore(qlik-process):")
SKIP_MARKER = "[skip release]"                      # alleen nog herkend voor bestaande geschiedenis
CHANGELOG_PATH = "CHANGELOG.md"
FALLBACK_BLOCK_PATH = "qlik_changelog_block.txt"


@dataclass(frozen=True)
class Profile:
    name: str                    # "dev" of "hotfix"
    branch: str
    pr_base: str
    bump_cap: str | None         # None, of "patch" voor een hotfix
    lines_source: str            # "merge-bodies" (dev) of "open-pr" (hotfix)


def dev_profile(config: dict) -> Profile:
    return Profile("dev", config["dev_branch"], config["main_branch"], None, "merge-bodies")


def hotfix_profile(branch: str, config: dict) -> Profile:
    return Profile("hotfix", branch, config["main_branch"], "patch", "open-pr")


@dataclass
class StampResult:
    profile: str
    status: str                                  # "ok" | "no-pr" (hotfix zonder open PR/MR)
    base_tag: str | None = None
    version: str | None = None                   # None: er is niets pending
    entry: str | None = None
    files: dict[str, str] = field(default_factory=dict)   # alleen bestanden die veranderen
    problems: list[str] = field(default_factory=list)     # maakt de check rood; de rest van de stempel gaat door
    pr_title: str = ""
    pr_body: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.files)


def _read(path: str) -> str:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8", newline="") as f:
            return f.read()
    return ""


def _read_lf(path: str) -> tuple[str, str]:
    """(tekst met \\n, regeleinde van het bestand). Git op Windows (autocrlf) en Qlik-exports kunnen
    CRLF hebben; vergelijken gebeurt op LF en terugschrijven in het oorspronkelijke regeleinde."""
    raw = _read(path)
    eol = "\r\n" if "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), eol


def find_tab_files(config: dict, root: str = ".") -> list[str]:
    """Alle Qlik-scriptbestanden met de Changelog-tab (relatief aan ``root``).

    Meerdere bestanden zijn mogelijk (sectiebestanden en een volledige ``loadScript.qvs``); alle
    worden bijgewerkt zolang niet vaststaat welk bestand Gitoqlok bij een "Update" leest.
    """
    # Alleen door git gevolgde bestanden: de workflow checkt de scripts uit in een submap (``automation/``),
    # en bouwartefacten of genegeerde bestanden horen er nooit bij. Een glob over het bestandssysteem
    # vond in de CI-rooktest een geneste checkout en liet de stempelcommit en de guard falen.
    tracked = g._run(["ls-files", "-z"], root).split("\0")
    tracked = [p for p in tracked if p]
    ls = config.get("load_script", {})
    found: list[str] = []
    explicit = ls.get("path")
    if explicit and explicit in tracked:
        found.append(explicit)
    patterns = [_glob_re(p) for p in ls.get("glob", [])]
    found += [p for p in tracked if any(rx.match(p) for rx in patterns)]
    marker = re.escape(ls.get("tab_marker", "Changelog"))
    tab_re = re.compile(rf"///\s*\$tab\s+.*{marker}", re.IGNORECASE)
    found += [p for p in tracked if p.lower().endswith(".qvs") and tab_re.search(_read(os.path.join(root, p)))]
    return sorted(dict.fromkeys(found))


def _glob_re(pattern: str) -> re.Pattern:
    """Een glob als regex op een pad met ``/``: ``**/`` is nul of meer mappen, ``*`` blijft binnen een map."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(f"^{out}$", re.IGNORECASE)


def compute(
    profile: Profile,
    config: dict,
    cwd: str = ".",
    ref: str = "HEAD",
    pr_text: tuple[str, str] | None = None,
) -> StampResult:
    """Bereken wat er in de werkmap moet veranderen. Raises ``HotfixScopeError`` bij een hotfix
    met een feat/breaking-regel en ``RuntimeError`` bij een ondiepe clone."""
    g.require_full_history(cwd)
    base = g.latest_merged_tag(ref, cwd)
    commits = cl.filter_meaningful_commits(
        g.first_parent_range(ref, base, cwd),
        list(config.get("skip_release_when", [])) + list(BOT_PREFIXES),
        extra_markers=[SKIP_MARKER],
        bot_name=BOT_NAME,
    )

    if profile.lines_source == "open-pr":
        if pr_text is None:
            return StampResult(profile.name, "no-pr", base_tag=base)
        lines = cl.changelog_lines(g.Commit("", pr_text[0], "", pr_text[1]))
        contributing = commits
    else:
        pairs = [(c, cl.changelog_lines(c)) for c in commits]
        lines = [l for _, ls in pairs for l in ls]
        contributing = [c for c, ls in pairs if ls]

    kind = cl.bump_kind(lines)
    version = semver.next_version(base, kind, cap=profile.bump_cap) if kind else None
    entry = None
    if version:
        authors = list(dict.fromkeys(c.author for c in contributing if c.author))
        dates = [c.date for c in contributing if c.date]
        entry = cl.format_entry(version, max(dates) if dates else g.head_date(ref, cwd), authors, lines)

    res = StampResult(profile.name, "ok", base_tag=base, version=version, entry=entry)
    _plan_files(res, config, cwd)
    _plan_description(res, version or base or semver.BASELINE, cwd, ad.last_known(cwd, ref))
    _pr_text(res, base)
    return res


def compute_feature(branch: str, config: dict, cwd: str = ".") -> StampResult:
    """Alleen de app-omschrijving: de laatste release in de branch plus de branchnaam (ADR-0010)."""
    g.require_full_history(cwd)
    base = g.latest_merged_tag("HEAD", cwd)
    res = StampResult("feature", "ok", base_tag=base)
    on_dev = g.show(f"origin/{config['dev_branch']}", ad.PATH, cwd)
    _plan_description(res, f"{base or semver.BASELINE} | {branch}", cwd, on_dev)
    return res


def _plan_files(res: StampResult, config: dict, cwd: str) -> None:
    current, eol = _read_lf(os.path.join(cwd, CHANGELOG_PATH))
    if not current and not res.entry:
        return                                   # niets te schrijven en niets bestaands om te herstellen
    new_changelog = cl.replace_pending(current, res.base_tag, res.entry)
    if new_changelog != current:
        res.files[CHANGELOG_PATH] = new_changelog.replace("\n", eol)

    entries = cl.parse_entries(new_changelog)
    if not entries:
        return
    block = qb.render_block(entries)
    marker = config["load_script"]["tab_marker"]
    tabs = find_tab_files(config, cwd)
    if not tabs:
        cur, eol = _read_lf(os.path.join(cwd, FALLBACK_BLOCK_PATH))
        if cur != block:
            res.files[FALLBACK_BLOCK_PATH] = block.replace("\n", eol)
        return
    for path in tabs:
        cur, eol = _read_lf(os.path.join(cwd, path))
        new = qb.update_qlik_changelog(cur, block, marker)
        if new != cur:
            res.files[path] = new.replace("\n", eol)


def _plan_description(res: StampResult, value: str, cwd: str, fallback: str | None) -> None:
    """Zet ``value`` als app-omschrijving; ``fallback`` is de inhoud als het bestand in de werkmap ontbreekt."""
    current, eol = _read_lf(os.path.join(cwd, ad.PATH))
    source = current or fallback
    if source is None:
        return                                   # deze app heeft nooit properties in Git gehad
    try:
        new = ad.set_description(source, value)
    except RuntimeError as exc:
        res.problems.append(str(exc))
        return
    if new != current:
        res.files[ad.PATH] = new.replace("\n", eol)


def _pr_text(res: StampResult, base: str | None) -> None:
    if res.version and res.entry:
        res.pr_title = f"Release {res.version}"
        res.pr_body = (
            "> Automatisch voorbereid door qlik-git-automation. Niet handmatig bewerken: "
            f"wordt bij de volgende stempel overschreven.\n\n{res.entry.strip()}"
        )
    else:
        res.pr_title = "Release (geen wijzigingen)"
        res.pr_body = (
            f"> Automatisch voorbereid. Nog geen inhoudelijke wijzigingen sinds `{base or 'begin repo'}`."
        )


def check(
    profile: Profile,
    config: dict,
    cwd: str = ".",
    ref: str = "HEAD",
    pr_text: tuple[str, str] | None = None,
    main_ref: str | None = None,
) -> list[str]:
    """Problemen die een groene stempelcheck verhinderen; een lege lijst betekent in orde.

    Met ``main_ref`` wordt ook I5 gecontroleerd: de head bevat de actuele main.
    """
    res = compute(profile, config, cwd, ref, pr_text)
    problems = list(res.problems)
    if res.status == "no-pr":
        problems.append("geen open PR/MR naar main: maak er een om te kunnen stempelen")
    problems += [f"{path} wijkt af van de verwachte stempel" for path in sorted(res.files)]
    if main_ref and not g.is_ancestor(main_ref, ref, cwd):
        problems.append(f"I5: {ref} bevat {main_ref} niet (verouderde PR/MR; merge main in de branch)")
    return problems


def apply(res: StampResult, cwd: str = ".") -> None:
    for path, content in res.files.items():
        full = os.path.join(cwd, path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as f:
            f.write(content)


def commit_stamp(res: StampResult, cwd: str = ".") -> str | None:
    """Schrijf de bestanden en commit ze als bot. Geeft de nieuwe sha, of None bij geen wijziging."""
    if not res.changed:
        return None
    apply(res, cwd)
    subprocess.run(["git", "add", "--", *res.files], cwd=cwd, check=True)
    # Beschrijft wat de commit deed, niet een toestand: op main worden deze onderwerpen achteraf gelezen,
    # als die versie allang uit is. Alleen het prefix wordt teruggelezen (BOT_PREFIXES), de rest niet.
    message = ("chore(release): app-omschrijving bijgewerkt" if set(res.files) == {ad.PATH}
               else f"chore(release): changelog voorbereid voor {res.version}" if res.version
               else "chore(release): pending-blok verwijderd")
    subprocess.run(
        ["git", "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}",
         "-c", "commit.gpgsign=false", "commit", "-q", "-m", message],
        cwd=cwd, check=True,
    )
    return g._run(["rev-parse", "HEAD"], cwd).strip()
