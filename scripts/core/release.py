"""release.py – de release-state-machine en de sync main -> dev (plan v4, B.1/B.2).

Convergentiemodel: elke stap heeft een doelvoorwaarde en een actie. Is de voorwaarde al waar, dan
wordt de stap overgeslagen; daardoor is een herstart na een crash op elk punt veilig, en kan een
bestaande tag of release nooit worden overschreven of dubbel worden aangemaakt.

    guard   M is een goedgekeurde release-merge (I2, I5) en CHANGELOG + tabblad kloppen (I3)
    tag     tag V bestaat en wijst naar M
    release een platform-release voor V bestaat
    sync    main zit in dev (I1)
    stamp   dev is opnieuw gestempeld (pending-blok, tabblad)  -- onafhankelijk van sync
    verify  I1, I4 en een groene stempelcheck op dev

Platformneutraal: alles loopt via git en een kleine ``Platform`` (push, release_exists,
create_release). Een mislukte stap maakt de job rood; niets wordt stil geslikt.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from typing import Protocol

from . import app_description as ad
from . import changelog as cl
from . import gitutil as g
from . import notes as notes_mod
from . import qlik_block as qb
from . import semver
from . import stamp

SYNC_MESSAGE = "chore(sync): main -> dev"
MAX_ATTEMPTS = 3
STEPS = ("guard", "tag", "release", "sync", "stamp", "verify")
# Een volledig script bevat meer dan het tabblad; dat is nooit automatisch op te lossen.
NEVER_GENERATED = {"loadScript.qvs"}


class ReleaseError(RuntimeError):
    def __init__(self, step: str, message: str):
        super().__init__(f"[{step}] {message}")
        self.step = step


class InjectedFailure(RuntimeError):
    """Alleen voor tests (env QLIK_FAIL_AFTER): simuleert een crash direct na een stap."""


class Platform(Protocol):
    """Het deel van ``core.platform.Platform`` dat de state-machine gebruikt."""
    def push(self, refspec: str) -> bool: ...            # zonder force; False bij een geweigerde push
    def push_tag(self, tag: str, sha: str, message: str, notes: str) -> bool: ...
    def release_exists(self, tag: str) -> bool: ...
    def create_release(self, tag: str, name: str, body: str, sha: str) -> str: ...
    def list_open_prs(self, base: str) -> list: ...
    def upsert_pr(self, head: str, base: str, title: str, body: str): ...
    def set_hold(self, pr, hold: bool) -> bool: ...


def _git(cwd: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", f"user.name={stamp.BOT_NAME}", "-c", f"user.email={stamp.BOT_EMAIL}",
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=check,
    )


def _fetch(cwd: str) -> None:
    _git(cwd, "fetch", "-q", "origin", "--tags", "--force")


# ── sync main -> dev ────────────────────────────────────────────────────────

@dataclass
class SyncOutcome:
    status: str                                   # "already" | "ff" | "merged" | "conflict"
    conflicts: list[str] = field(default_factory=list)


def _generated_files(config: dict, cwd: str) -> set[str]:
    tabs = {p for p in stamp.find_tab_files(config, cwd) if os.path.basename(p) not in NEVER_GENERATED}
    return {stamp.CHANGELOG_PATH, *tabs}


def _only_description_conflicts(cwd: str) -> bool:
    """Verschilt ``properties.json`` in dit mergeconflict alleen in de omschrijving, die van de stempel is?"""
    ours, theirs = g.show(":2", ad.PATH, cwd), g.show(":3", ad.PATH, cwd)
    return ad.only_description_differs(ours or "", theirs or "")


def sync_main_into_dev(config: dict, cwd: str, platform: Platform) -> SyncOutcome:
    """Zorg dat ``main`` in ``dev`` zit: eerst fast-forward, anders een merge.

    Een conflict uitsluitend in gegenereerde bestanden (``CHANGELOG.md`` en de tabbladbestanden) of alleen in de
    app-omschrijving wordt
    opgelost door de kant van ``main`` te nemen; ``stamp_dev`` rekent het pending-blok daarna opnieuw uit.
    Elk ander conflict breekt af en wordt gemeld; ``open_sync_pr`` zet dan een sync-PR/MR klaar voor een mens.
    """
    main, dev = config["main_branch"], config["dev_branch"]
    for _ in range(MAX_ATTEMPTS):
        _fetch(cwd)
        if g.is_ancestor(f"origin/{main}", f"origin/{dev}", cwd):
            return SyncOutcome("already")
        _git(cwd, "checkout", "-q", "-B", dev, f"origin/{dev}")
        generated = _generated_files(config, cwd)

        if _git(cwd, "merge", "--ff-only", f"origin/{main}", check=False).returncode == 0:
            status = "ff"
        else:
            merge = _git(cwd, "merge", "--no-ff", "--no-commit", f"origin/{main}", check=False)
            if merge.returncode != 0:
                # -z: zonder quoting, want de tabbladnaam bevat vaak een spatie en een emoji
                conflicts = [c for c in _git(cwd, "diff", "--name-only", "-z", "--diff-filter=U").stdout.split("\0") if c]
                if ad.PATH in conflicts and _only_description_conflicts(cwd):
                    generated.add(ad.PATH)
                if not conflicts or not all(c in generated for c in conflicts):
                    _git(cwd, "merge", "--abort", check=False)
                    return SyncOutcome("conflict", sorted(conflicts))
                for path in conflicts:
                    _git(cwd, "checkout", "--theirs", "--", path)
                    _git(cwd, "add", "--", path)
            _git(cwd, "commit", "-q", "-m", SYNC_MESSAGE)
            status = "merged"

        if platform.push(f"HEAD:{dev}"):
            return SyncOutcome(status)           # geweigerd (race met een andere push): opnieuw vanaf het begin
    raise ReleaseError("sync", f"push naar {dev} {MAX_ATTEMPTS} keer geweigerd")


SYNC_BRANCH = "sync/{tag}"


def open_sync_pr(config: dict, cwd: str, platform: Platform, tag: str, conflicts: list[str]) -> str:
    """Zet een sync-PR/MR ``sync/<tag> -> dev`` klaar voor een mens (ADR-0008); geeft het nummer terug.

    De branch begint op de tip van ``main`` (die zit dus al volledig in de PR); het conflict met ``dev`` lost
    een mens op in de UI van het platform. Bestaat de branch al, dan blijft hij onaangeroerd: een mens kan er
    al commits op hebben gezet, en een herstart mag die nooit terugdraaien.
    """
    main, dev = config["main_branch"], config["dev_branch"]
    branch = SYNC_BRANCH.format(tag=tag)
    if _git(cwd, "ls-remote", "--exit-code", "--heads", "origin", branch, check=False).returncode != 0:
        if not platform.push(f"origin/{main}:refs/heads/{branch}"):
            raise ReleaseError("sync", f"aanmaken van de branch {branch} geweigerd")
    files = ", ".join(f"`{c}`" for c in conflicts)
    body = "\n".join([
        f"De release {tag} is klaar (tag en release staan), maar `{main}` is niet zonder conflict in `{dev}` te voegen.",
        f"Conflict in: {files}.",
        "",
        f"1. Los de conflicten op in de UI van het platform of lokaal door `{dev}` in `{branch}` te mergen.",
        f"   `CHANGELOG.md` en het Changelog-tabblad: kies de inhoud uit `{main}`; de stempel op `{dev}` rekent het",
        "   pending-blok daarna opnieuw uit.",
        f"2. Merge deze PR/MR in `{dev}` met een merge-commit. De stempel op `{dev}` draait daarna vanzelf.",
        f"3. Is het al op een andere manier opgelost (`{main}` zit in `{dev}`), sluit deze PR/MR dan.",
        "",
        "De release-job is rood tot dit klaar is; opnieuw starten kan, hij slaat de al afgeronde stappen over.",
    ])
    pr = platform.upsert_pr(branch, dev, f"Sync {main} → {dev} na {tag}: los de conflicten op", body)
    return pr.number if pr else ""


# ── stempel van dev ─────────────────────────────────────────────────────────

def stamp_dev(config: dict, cwd: str, platform: Platform):
    """Stempel ``dev`` opnieuw én publiceer het resultaat (PR/MR, check, hold): dezelfde stap als een gewone
    stempel. Dat laatste is nodig omdat een push met ``GITHUB_TOKEN`` geen workflow start: zonder dit zou
    de open release-PR na een release eeuwig op een ontbrekende check wachten.

    Stempelen zonder dat ``main`` in ``dev`` zit is verboden (de basis-tag zou fout zijn): dat geeft een
    probleem (I5) en dus een ReleaseError."""
    from . import flow                          # hier om een importcyclus te vermijden (flow importeert release)
    report = flow.stamp_branch(config, platform, cwd, stamp.dev_profile(config))
    if not report.ok:
        raise ReleaseError("stamp", "; ".join(report.problems))
    return report


# ── de state-machine ────────────────────────────────────────────────────────

def _show(cwd: str, sha: str, path: str) -> str:
    r = _git(cwd, "show", f"{sha}:{path}", check=False)
    return r.stdout.replace("\r\n", "\n") if r.returncode == 0 else ""


def run(config: dict, cwd: str, merge_sha: str, platform: Platform, fail_after: str | None = None) -> list[str]:
    """Voer de release voor merge-commit ``merge_sha`` uit (de SHA uit de gebeurtenis, niet main HEAD).

    Geeft de afgeronde stappen terug. Faalt met ``ReleaseError`` en laat het resultaat zo staan dat een
    herstart verdergaat. ``fail_after`` (of env QLIK_FAIL_AFTER) simuleert een crash na een stap.
    """
    fail_after = fail_after or os.environ.get("QLIK_FAIL_AFTER")
    done: list[str] = []

    def finished(step: str) -> None:
        done.append(step)
        if fail_after == step:
            raise InjectedFailure(step)

    main, dev = config["main_branch"], config["dev_branch"]
    g.require_full_history(cwd)
    _fetch(cwd)
    merge_sha = _git(cwd, "rev-parse", merge_sha).stdout.strip()
    _git(cwd, "checkout", "-q", "--detach", merge_sha)

    # Een proces-commit direct op main (onboarding, sync, Gitoqlok-housekeeping) heeft geen release-inhoud:
    # stil overslaan in plaats van de guard rood te laten falen. Een andere directe commit (met inhoud) of een
    # squash faalt wel op de guard hieronder, want dat is precies wat die moet vangen.
    subject = _git(cwd, "log", "-1", "--format=%s", merge_sha).stdout.strip()
    parents = _git(cwd, "rev-list", "--parents", "-n", "1", merge_sha).stdout.split()[1:]
    process_markers = list(stamp.BOT_PREFIXES) + list(config.get("skip_release_when", []))
    if len(parents) <= 1 and any(m and m in subject for m in process_markers):
        return []

    # guard: I2, I5 en I3
    problem = g.release_merge_problem(merge_sha, cwd)
    if problem:
        raise ReleaseError("guard", problem)
    entries = cl.parse_entries(_show(cwd, merge_sha, stamp.CHANGELOG_PATH))
    if not entries:
        raise ReleaseError("guard", "CHANGELOG.md bevat geen versie-entry in de release-merge")
    version = entries[0].version
    previous = g.latest_merged_tag(f"{merge_sha}^1", cwd)
    if previous and semver.parse_version(version) <= semver.parse_version(previous):
        raise ReleaseError("guard", f"{version} is niet hoger dan de vorige release {previous}")
    block = qb.render_block(entries)
    marker = config["load_script"]["tab_marker"]
    for path in stamp.find_tab_files(config, cwd):
        current = _show(cwd, merge_sha, path)
        if qb.update_qlik_changelog(current, block, marker) != current:
            raise ReleaseError("guard", f"tabblad {path} is niet gelijk aan de render van CHANGELOG.md (I3)")
    finished("guard")

    notes = notes_mod.build_release_notes(version, entries[0].raw) + f"\n\nGitoqlok-commit: `{merge_sha[:7]}`"

    # tag: nooit overschrijven
    existing = _git(cwd, "rev-parse", "-q", "--verify", f"refs/tags/{version}^{{commit}}", check=False)
    if existing.returncode == 0:
        if existing.stdout.strip() != merge_sha:
            raise ReleaseError(
                "tag", f"{version} wijst naar {existing.stdout.strip()[:7]} en niet naar {merge_sha[:7]}: "
                       "een bestaande tag wordt nooit overschreven"
            )
    elif not platform.push_tag(version, merge_sha, f"Release {version}", notes):
        raise ReleaseError("tag", f"aanmaken van tag {version} geweigerd")
    finished("tag")

    # release-object (GitLab heeft het via push_tag al aangemaakt)
    if not platform.release_exists(version):
        platform.create_release(version, f"Release {version}", notes, merge_sha)
    finished("release")

    # sync en stempel zijn twee onafhankelijke acties
    outcome = sync_main_into_dev(config, cwd, platform)
    if outcome.status == "conflict":
        number = open_sync_pr(config, cwd, platform, version, outcome.conflicts)
        raise ReleaseError(
            "sync", f"conflict bij {main} -> {dev} in: " + ", ".join(outcome.conflicts)
            + (f". Sync-PR/MR {number} (sync/{version} -> {dev}) staat klaar om op te lossen" if number else ""))
    finished("sync")

    stamp_dev(config, cwd, platform)
    finished("stamp")

    # verify: I1, I4 en een groene stempelcheck op dev
    _fetch(cwd)
    if not g.is_ancestor(f"origin/{main}", f"origin/{dev}", cwd):
        raise ReleaseError("verify", f"I1 onwaar: {main} zit niet in {dev}")
    latest = g.latest_merged_tag(f"origin/{main}", cwd)
    if latest and not g.is_ancestor(latest, f"origin/{dev}", cwd):
        raise ReleaseError("verify", f"I4 onwaar: {latest} zit niet in {dev}")
    _git(cwd, "checkout", "-q", "-B", dev, f"origin/{dev}")
    problems = stamp.check(stamp.dev_profile(config), config, cwd)
    if problems:
        raise ReleaseError("verify", "stempelcheck op dev niet groen: " + "; ".join(problems))
    from . import flow                          # hier om een importcyclus te vermijden (flow importeert release)
    flow.hold(config, platform, cwd)            # S6: vrijgave van de release-PR/MR nu I5 weer waar is
    finished("verify")
    return done
