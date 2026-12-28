"""flow.py – de CI-stappen bovenop ``stamp`` en een ``Platform`` (plan v4, B.2).

``stamp_branch``  stempelen, PR/MR bijwerken, de check zetten en de hold bijwerken.
``stamp_feature`` versie en branchnaam in de app-omschrijving van een feature-branch.
``hold``          zet of haalt de merge-blokkade bij open release-/hotfix-PR's op basis van I5.

Beide zijn toestandsgebaseerd en idempotent: ze lezen de actuele git-toestand en passen alleen aan
wat afwijkt, zodat ze veilig opnieuw kunnen draaien.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import gitutil as g
from . import stamp
from .platform import Platform, PullRequest
from .release import MAX_ATTEMPTS, _fetch, _git
from .semver import HotfixScopeError


@dataclass
class StampReport:
    profile: str
    version: str | None = None
    committed: str | None = None                 # sha van de stempelcommit, of None
    head: str = ""
    problems: list[str] = field(default_factory=list)
    pr: PullRequest | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


def _head(cwd: str) -> str:
    return _git(cwd, "rev-parse", "HEAD").stdout.strip()


def stamp_branch(config: dict, platform: Platform, cwd: str, profile: stamp.Profile) -> StampReport:
    """Stempel ``profile.branch`` en publiceer het resultaat. Een probleem is geen uitzondering maar een
    rode check; een uitzondering is een echte fout (geweigerde pushes, API-fouten)."""
    main, branch = config["main_branch"], profile.branch
    report = StampReport(profile.name)
    res = None
    pr_text = None

    for _ in range(MAX_ATTEMPTS):
        _fetch(cwd)
        _git(cwd, "checkout", "-q", "-B", branch, f"origin/{branch}")
        pr = platform.find_open_pr(branch, main)
        pr_text = (pr.title, pr.body) if (pr and profile.lines_source == "open-pr") else None

        if not g.is_ancestor(f"origin/{main}", "HEAD", cwd):
            break                                # I5: niet stempelen op een verouderde basis
        try:
            res = stamp.compute(profile, config, cwd, pr_text=pr_text)
        except HotfixScopeError as exc:
            report.problems = [str(exc)]
            break
        if res.status == "no-pr" or not res.changed:
            break
        report.committed = stamp.commit_stamp(res, cwd)
        if platform.push(f"HEAD:{branch}"):
            break
        report.committed = None                  # geweigerd (race): opnieuw vanaf de actuele stand
    else:
        raise RuntimeError(f"push naar {branch} {MAX_ATTEMPTS} keer geweigerd")

    report.head = _head(cwd)
    report.version = res.version if res else None

    pr_out = pr
    if profile.name == "dev" and res is not None and (res.version or pr):
        pr_out = platform.upsert_pr(branch, main, res.pr_title, res.pr_body) or pr
    report.pr = pr_out

    if not report.problems:
        try:
            report.problems = stamp.check(profile, config, cwd, pr_text=pr_text, main_ref=f"origin/{main}")
        except HotfixScopeError as exc:
            report.problems = [str(exc)]
    platform.set_check(report.head, report.ok, "; ".join(report.problems) or "stempel is actueel")

    if pr_out:
        behind = not g.is_ancestor(f"origin/{main}", f"origin/{branch}", cwd) or not g.is_ancestor(f"origin/{main}", "HEAD", cwd)
        platform.set_hold(pr_out, behind)
    return report


def stamp_feature(config: dict, platform: Platform, cwd: str, branch: str) -> str | None:
    """Zet versie en branchnaam in de app-omschrijving op ``branch``. Geeft de sha van de commit, of None.

    Niet bij een open PR/MR naar dev: een push door de CI start geen pipeline, en zonder pipeline op de head is
    een MR op GitLab niet te mergen. Daarom wordt dat in elke poging opnieuw gevraagd, vlak voor de push."""
    for _ in range(MAX_ATTEMPTS):
        _fetch(cwd)
        if _git(cwd, "ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{branch}", check=False).returncode == 2:
            return None                          # de branch is intussen verwijderd
        _git(cwd, "checkout", "-q", "-B", branch, f"origin/{branch}")
        res = stamp.compute_feature(branch, config, cwd)
        if res.problems:
            raise RuntimeError("; ".join(res.problems))
        sha = stamp.commit_stamp(res, cwd)
        if sha is None or platform.find_open_pr(branch, config["dev_branch"]):
            return None
        if platform.push(f"HEAD:{branch}"):
            return sha
    raise RuntimeError(f"push naar {branch} {MAX_ATTEMPTS} keer geweigerd")


def check_branch(config: dict, platform: Platform, cwd: str, profile: stamp.Profile, ref: str = "HEAD") -> list[str]:
    """Read-only controle voor een MR-pipeline (GitLab ``qlik_mergecheck``): is de stempel actueel en bevat
    de head de actuele main (I5)? Schrijft niets en heeft alleen leesrechten nodig (de job-token volstaat).
    Een lege lijst betekent in orde."""
    main = config["main_branch"]
    _fetch(cwd)
    pr = platform.find_open_pr(profile.branch, main) if profile.lines_source == "open-pr" else None
    try:
        return stamp.check(profile, config, cwd, ref=ref, pr_text=(pr.title, pr.body) if pr else None,
                           main_ref=f"origin/{main}")
    except HotfixScopeError as exc:
        return [str(exc)]


def hold(config: dict, platform: Platform, cwd: str) -> list[str]:
    """Hold bij elke open PR/MR naar main (vanaf dev of hotfix/*) waarvan de head main niet bevat (I5);
    vrijgave zodra die weer bevat is. Draait buiten de writer-lock: snel, idempotent, alleen titel."""
    main, dev = config["main_branch"], config["dev_branch"]
    _fetch(cwd)
    acted = []
    for pr in platform.list_open_prs(main):
        if not (pr.head == dev or pr.head.startswith("hotfix/")):
            continue
        behind = not g.is_ancestor(f"origin/{main}", f"origin/{pr.head}", cwd)
        if platform.set_hold(pr, behind):
            acted.append(f"{pr.number}: {'hold' if behind else 'vrijgegeven'}")
    return acted
