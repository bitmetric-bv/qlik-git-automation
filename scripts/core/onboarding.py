"""onboarding.py – platformneutrale onboarding en driftcontrole (plan v4, B.7 en B.8 fase 3).

Eén codepad voor "toepassen" en "controleren": elke correctie is in ``apply``-modus een actie en in
``check``-modus een afwijking. Daardoor kan een driftrapport nooit afwijken van wat de onboarding zou doen.

De kern doet wat voor beide platforms gelijk is: beheerde bestanden met een manifest, de baseline-tag, de
``dev``-branch en de rapportage. Instellingen, protection, tokens en issues zijn platformspecifiek en leven in
``onboard_github.py`` en ``onboard_gitlab.py``.

Beheerde bestanden (centraal) worden alleen overschreven als ze ongewijzigd zijn t.o.v. het manifest; een lokale
aanpassing wordt gemeld en nooit stil overschreven. Bestanden van de repo zelf (``qlik-release.yml``, ``CLAUDE.md``)
worden alleen aangemaakt. Updates gaan naar ``dev`` (niet naar de beschermde hoofdbranch); alleen de eerste seeding
schrijft naar de hoofdbranch, vóór de protection wordt gezet.
"""

from __future__ import annotations

import hashlib
import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

MANIFEST_PATH = ".qlik-process.json"
SETTINGS_PATH = ".claude/settings.json"
ISSUE_TITLE = "Qlik-proces: afwijkingen"
TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "templates")

# Bestanden van het oude proces die het nieuwe proces vervangt. Alleen verwijderd/overschreven als de inhoud
# van onszelf is (herkenbaar aan een van deze markeringen).
LEGACY_MARKERS = (
    "qlik-git-automation/.github/workflows/",
    "PR-template voor Gitoqlok-beheerde",
    "MR-template voor Gitoqlok-beheerde",
    "Qlik Git Automation — release + changelog via gedeelde template",
    "BEHEERD BESTAND — niet in deze repo aanpassen",
)
GITHUB_LEGACY_WORKFLOWS = (
    ".github/workflows/pr-changelog.yml",
    ".github/workflows/release-pr.yml",
    ".github/workflows/release.yml",
)

CLAUDE_MD_STUB = """\
# {name}

@.claude/qlik-conventions.md

## Deze app

<!-- App-specifiek: doel, upstream/downstream repo's, dev- en prd-app (space + app-ID). -->
"""

# Beheerde sleutels in .claude/settings.json (de rest van het bestand is van de repo).
MANAGED_SETTINGS = {
    "extraKnownMarketplaces": {
        "bitmetric-plugins": {"source": {"source": "github", "repo": "bitmetric-bv/bitmetric-claude-marketplace"}},
    },
    "enabledPlugins": {"qlik-git-workflow@bitmetric-plugins": True},
    "permissions": {
        "deny": [
            "Bash(gh pr merge *)", "Bash(glab mr merge *)",
            "Bash(git push --force*)", "Bash(git push -f*)",
            "Bash(git tag *)", "Bash(gh release create*)", "Bash(glab release create*)",
            "Bash(gh api -X PUT*)", "Bash(gh api -X PATCH*)", "Bash(gh api -X DELETE*)",
            "Bash(glab api -X PUT*)", "Bash(glab api -X PATCH*)", "Bash(glab api -X DELETE*)",
        ],
        "ask": ["Bash(git push*)"],
    },
}


class PlanLimit(Exception):
    """Een instelling is op dit abonnement of deze tier niet af te dwingen (geen fout van de onboarding)."""


@dataclass
class Repo:
    id: str                       # GitHub: "org/repo"; GitLab: numeriek project-id
    name: str                     # leesbaar pad
    default_branch: str
    description: str = ""
    private: bool = True
    extra: dict = field(default_factory=dict)


@dataclass
class Finding:
    level: str                    # "afwijking" | "waarschuwing" | "info"
    message: str


@dataclass
class RepoReport:
    repo: str
    actions: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def action(self, msg: str) -> None:
        self.actions.append(msg)

    def finding(self, level: str, msg: str) -> None:
        self.findings.append(Finding(level, msg))

    @property
    def clean(self) -> bool:
        return not [f for f in self.findings if f.level != "info"]


def reconcile(report: RepoReport, apply: bool, message: str, fix) -> None:
    """Eén codepad voor toepassen en controleren (zie de moduledocstring)."""
    if not apply:
        report.finding("afwijking", message)
        return
    try:
        fix()
        report.action(f"gecorrigeerd: {message}")
    except PlanLimit as exc:
        report.finding("waarschuwing", f"{message}: niet af te dwingen ({exc})")
    except Exception as exc:                                                    # noqa: BLE001
        report.finding("afwijking", f"{message}: kon niet worden gecorrigeerd ({exc})")


@dataclass
class OnboardConfig:
    automation_org: str = "bitmetric-bv"
    automation_project: str = "bitmetric-bv/qlik-git-automation"
    automation_ref: str = "main"
    dev_branch: str = "dev"
    baseline_tag: str = "v0.0.0"
    templates_dir: str = TEMPLATES
    force: tuple[str, ...] = ()


class OnboardPlatform(ABC):
    name: str

    @abstractmethod
    def list_repos(self) -> list[Repo]:
        """Alleen repo's/projecten met de marker ``%gitoqlok_repo%`` in de beschrijving."""

    @abstractmethod
    def get_file(self, repo: Repo, path: str, ref: str) -> str | None: ...

    @abstractmethod
    def put_file(self, repo: Repo, path: str, content: str, branch: str, message: str) -> None: ...

    @abstractmethod
    def delete_file(self, repo: Repo, path: str, branch: str, message: str) -> None: ...

    @abstractmethod
    def branch_exists(self, repo: Repo, branch: str) -> bool: ...

    @abstractmethod
    def create_branch(self, repo: Repo, branch: str, source: str) -> None: ...

    @abstractmethod
    def merge_into(self, repo: Repo, base: str, head: str, message: str) -> str:
        """Merge ``head`` in ``base``. Geeft "uptodate", "merged" of "conflict"."""

    @abstractmethod
    def contains(self, repo: Repo, base: str, head: str) -> bool:
        """Is ``head`` een voorouder van (of gelijk aan) ``base``?"""

    @abstractmethod
    def has_version_tag(self, repo: Repo) -> bool: ...

    @abstractmethod
    def create_tag(self, repo: Repo, tag: str, branch: str) -> None: ...

    @abstractmethod
    def reconcile_settings(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        """Merge-instellingen, branch protection en tagbescherming."""

    @abstractmethod
    def reconcile_bot(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        """De identiteit voor MR/PR-acties (GitLab: project access token + variabele)."""

    @abstractmethod
    def upsert_issue(self, repo: Repo, title: str, body: str | None) -> None:
        """Maak of werk één issue bij; ``body=None`` sluit het."""


# ── beheerde bestanden ──────────────────────────────────────────────────────

def sha256(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _render(text: str, cfg: OnboardConfig, repo: Repo) -> str:
    return (text.replace("__AUTO_ORG__", cfg.automation_org)
                .replace("__AUTO_PROJECT__", cfg.automation_project)
                .replace("__AUTO_REF__", cfg.automation_ref)
                .replace("__DEV_BRANCH__", cfg.dev_branch)
                .replace("__MAIN_BRANCH__", repo.default_branch))


def _read_template(cfg: OnboardConfig, *parts: str) -> str:
    with open(os.path.join(cfg.templates_dir, *parts), encoding="utf-8") as f:
        return f.read()


def managed_files(platform: str, cfg: OnboardConfig, repo: Repo) -> dict[str, str]:
    """Centraal beheerde bestanden voor dit platform (pad -> inhoud)."""
    files = {".claude/qlik-conventions.md": _read_template(cfg, "qlik-conventions.md")}
    if platform == "github":
        callers = os.path.join(cfg.templates_dir, "callers", "github")
        for name in sorted(os.listdir(callers)):
            files[f".github/workflows/{name}"] = _read_template(cfg, "callers", "github", name)
        files[".github/pull_request_template.md"] = _read_template(cfg, "pull_request_template.md")
    else:
        files[".gitlab-ci.yml"] = _read_template(cfg, "callers", "gitlab", ".gitlab-ci.yml")
        files[".gitlab/merge_request_templates/Default.md"] = _read_template(cfg, "merge_request_template.md")
    return {path: _render(content, cfg, repo) for path, content in files.items()}


def create_only_files(cfg: OnboardConfig, repo: Repo) -> dict[str, str]:
    """Bestanden van de repo zelf: alleen aanmaken, nooit overschrijven."""
    return {
        "qlik-release.yml": _render(_read_template(cfg, "qlik-release.yml"), cfg, repo),
        "CLAUDE.md": CLAUDE_MD_STUB.format(name=repo.name.split("/")[-1]),
    }


def merge_settings(current: str | None, managed: dict | None = None) -> tuple[str, list[str]]:
    """Voeg de beheerde sleutels samen met ``.claude/settings.json`` van de repo.

    Ontbrekende beheerde sleutels worden toegevoegd; permissielijsten worden aangevuld. Een sleutel die de repo zelf
    anders heeft ingesteld blijft staan en wordt gemeld. Geeft (nieuwe tekst, conflicten)."""
    managed = managed or MANAGED_SETTINGS
    try:
        doc = json.loads(current) if current and current.strip() else {}
    except json.JSONDecodeError:
        return current or "", [f"{SETTINGS_PATH} is geen geldige JSON: niet aangepast"]
    conflicts: list[str] = []
    for top in ("extraKnownMarketplaces", "enabledPlugins"):
        target = doc.setdefault(top, {})
        for key, value in managed[top].items():
            if key not in target:
                target[key] = value
            elif target[key] != value:
                conflicts.append(f"{SETTINGS_PATH}: {top}.{key} wijkt af van de beheerde waarde (niet overschreven)")
    perms = doc.setdefault("permissions", {})
    for kind in ("deny", "ask"):
        existing = perms.setdefault(kind, [])
        for pattern in managed["permissions"][kind]:
            if pattern not in existing:
                existing.append(pattern)
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n", conflicts


# ── één repo onboarden ──────────────────────────────────────────────────────

def _is_ours(content: str) -> bool:
    return any(m in content for m in LEGACY_MARKERS)


def onboard_repo(platform: OnboardPlatform, repo: Repo, cfg: OnboardConfig, apply: bool = True) -> RepoReport:
    report = RepoReport(repo.name)
    default, dev = repo.default_branch, cfg.dev_branch
    msg_prefix = "chore(qlik-process):"

    dev_exists = platform.branch_exists(repo, dev)
    manifest_text = platform.get_file(repo, MANIFEST_PATH, dev) if dev_exists else None
    if manifest_text is None:
        manifest_text = platform.get_file(repo, MANIFEST_PATH, default)
    seeded = manifest_text is not None
    manifest = json.loads(manifest_text) if seeded else {"files": {}}
    target = dev if (seeded and dev_exists) else default
    wrote = False
    new_hashes: dict[str, str] = dict(manifest.get("files", {}))

    def change(path: str, verb: str, do) -> None:
        """Een wijziging: in apply-modus uitvoeren en als actie melden, in check-modus als afwijking."""
        nonlocal wrote
        if apply:
            do()
            wrote = True
            report.action(f"{verb}: {path} (op {target})")
        else:
            report.finding("afwijking", f"{path}: moet worden {verb}")

    def write(path: str, content: str, verb: str) -> None:
        change(path, verb, lambda: platform.put_file(
            repo, path, content, target, f"{msg_prefix} {path} {verb} via qlik-git-automation ({cfg.automation_ref})"))

    for path, desired in managed_files(platform.name, cfg, repo).items():
        current = platform.get_file(repo, path, target)
        h_des = sha256(desired)
        h_man = manifest.get("files", {}).get(path)
        if current is not None and sha256(current) == h_des:
            new_hashes[path] = h_des
        elif current is None:
            write(path, desired, "aangemaakt")
            new_hashes[path] = h_des
        elif path in cfg.force or (h_man is not None and sha256(current) == h_man) or (h_man is None and _is_ours(current)):
            write(path, desired, "bijgewerkt")
            new_hashes[path] = h_des
        elif h_man is None:
            report.finding("afwijking", f"{path} bestaat al maar is niet door de onboarding aangemaakt: voeg de inhoud handmatig toe of draai met --force {path}")
        else:
            report.finding("afwijking", f"{path} is lokaal gewijzigd en niet overschreven: herstel door het te verwijderen of draai met --force {path}")

    for path, desired in create_only_files(cfg, repo).items():
        if platform.get_file(repo, path, target) is None:
            write(path, desired, "aangemaakt")

    current = platform.get_file(repo, SETTINGS_PATH, target)
    merged, conflicts = merge_settings(current)
    for c in conflicts:
        report.finding("afwijking", c)
    if current is None or _semantic(merged) != _semantic(current):
        write(SETTINGS_PATH, merged, "aangemaakt" if current is None else "bijgewerkt")

    if platform.name == "github":                       # het oude proces: dubbele workflows voorkomen
        for path in GITHUB_LEGACY_WORKFLOWS:
            legacy = platform.get_file(repo, path, target)
            if legacy is None:
                continue
            if _is_ours(legacy):
                change(path, "verwijderd", lambda p=path: platform.delete_file(repo, p, target, f"{msg_prefix} {p} verwijderd (oud proces)"))
            else:
                report.finding("afwijking", f"{path} hoort bij het oude proces maar is aangepast: verwijder het handmatig")

    manifest_new = json.dumps({"automation_ref": cfg.automation_ref, "files": dict(sorted(new_hashes.items()))}, indent=2) + "\n"
    if manifest_text is None or json.loads(manifest_text) != json.loads(manifest_new):
        write(MANIFEST_PATH, manifest_new, "bijgewerkt" if seeded else "aangemaakt")

    # Is er naar de hoofdbranch geschreven (eerste seeding), dan moet dev dat meekrijgen: zonder cherry-picks.
    if target == default:
        if not dev_exists:
            change(f"branch {dev}", "aangemaakt", lambda: platform.create_branch(repo, dev, default))
        elif wrote:
            outcome = platform.merge_into(repo, dev, default, f"{msg_prefix} {default} -> {dev} (onboarding)")
            if outcome == "conflict":
                report.finding("afwijking", f"{default} kon niet in {dev} worden gemerged: los het conflict handmatig op")
            elif outcome == "merged":
                report.action(f"{default} gemerged in {dev}")

    if not platform.has_version_tag(repo):
        change(f"baseline-tag {cfg.baseline_tag}", "aangemaakt", lambda: platform.create_tag(repo, cfg.baseline_tag, default))

    platform.reconcile_settings(repo, report, apply)
    platform.reconcile_bot(repo, report, apply)

    if platform.branch_exists(repo, dev) and not platform.contains(repo, dev, default):
        report.finding("afwijking", f"I1: {default} zit niet in {dev}: een sync is nodig (de eerstvolgende release doet dat, of merge {default} in {dev})")
    return report


def _semantic(text: str):
    """JSON-inhoud los van de opmaak, zodat een andere inspringing geen wijziging is."""
    try:
        return json.loads(text) if text.strip() else {}
    except json.JSONDecodeError:
        return text


def render_report(reports: list[RepoReport]) -> str:
    lines = []
    for r in reports:
        if any(f.level == "afwijking" for f in r.findings):
            status = "AFWIJKINGEN"
        else:
            status = "OK" if r.clean else "OK (met waarschuwingen)"
        lines.append(f"## {r.repo}: {status}")
        lines += [f"- ✔ {a}" for a in r.actions]
        lines += [f"- {'✘' if f.level == 'afwijking' else '⚠' if f.level == 'waarschuwing' else 'ℹ'} {f.message}" for f in r.findings]
        lines.append("")
    return "\n".join(lines)


def issue_body(report: RepoReport) -> str | None:
    items = [f for f in report.findings if f.level != "info"]
    if not items:
        return None
    body = ["Automatisch gemeld door de dagelijkse scan van qlik-git-automation. Dit issue wordt bijgewerkt of gesloten.", ""]
    body += [f"- {'**Afwijking**' if f.level == 'afwijking' else 'Waarschuwing'}: {f.message}" for f in items]
    return "\n".join(body)


def run_scan(platform: OnboardPlatform, cfg: OnboardConfig, apply: bool = True, only: str | None = None) -> list[RepoReport]:
    reports = []
    for repo in platform.list_repos():
        if only and only not in (repo.name, repo.id):
            continue
        try:
            report = onboard_repo(platform, repo, cfg, apply)
        except Exception as exc:                                                # noqa: BLE001  één repo mag de scan niet breken
            report = RepoReport(repo.name)
            report.finding("afwijking", f"onboarding mislukt: {exc}")
        if apply:
            try:
                platform.upsert_issue(repo, ISSUE_TITLE, issue_body(report))
            except Exception as exc:                                            # noqa: BLE001  issues kunnen zijn uitgezet
                report.finding("info", f"issue niet bijgewerkt: {exc}")
        reports.append(report)
    return reports
